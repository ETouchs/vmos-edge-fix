#!/usr/bin/env python3
"""哔哩哔哩转正答题脚本的唯一入口。"""

from __future__ import annotations

import argparse
import json
import logging
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# 同时支持 `python -m bilibili.quiz.main` 和直接执行此文件。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.helper import BilibiliApp  # noqa: E402
from bilibili.quiz.helper import (  # noqa: E402
    CAPTCHA_TRIGGER_TEXT,
    MAX_CAPTCHA_ATTEMPTS,
    ModelAnswer,
    QuizAnswerModel,
    QuizConfig,
    detect_early_submit,
    detect_quiz_page,
    detect_wrong_answer_options,
    extract_quiz,
    handle_captcha,
    load_config,
    next_retry_option_index,
    quiz_payload,
    random_click_point,
    wait_random_interval,
)
from common_helper import create_ocr_engine, png_size, run_ocr  # noqa: E402
from vmos_helper import (  # noqa: E402
    ControlApiClient,
    build_control_base_url,
)


DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")


@dataclass(frozen=True)
class RuntimeDevice:
    """Electron 为单个场景进程传入的 VMOS 设备连接参数。"""

    device_id: str
    device_host: str
    request_timeout: float


def parse_arguments(argv: list[str] | None = None) -> tuple[Path, RuntimeDevice]:
    """解析场景标准参数，返回配置路径与当前进程绑定的设备信息。"""
    parser = argparse.ArgumentParser(description="哔哩哔哩转正答题场景")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="用户业务配置文件路径",
    )
    parser.add_argument("--device-id", required=True, help="VMOS 云机 ID")
    parser.add_argument("--device-host", required=True, help="VMOS 主机 IPv4、IPv6 或域名")
    parser.add_argument(
        "--request-timeout",
        required=True,
        type=float,
        help="单次 VMOS HTTP 请求超时秒数",
    )
    args = parser.parse_args(argv)
    device_id = args.device_id.strip()
    device_host = args.device_host.strip()
    if not device_id:
        parser.error("--device-id 不能为空")
    if not device_host:
        parser.error("--device-host 不能为空")
    if args.request_timeout <= 0:
        parser.error("--request-timeout 必须大于 0")
    return args.config.resolve(), RuntimeDevice(
        device_id=device_id,
        device_host=device_host,
        request_timeout=args.request_timeout,
    )


def navigate_to_quiz(
    app: BilibiliApp,
    device: ControlApiClient,
    config: QuizConfig,
    ocr_engine: object,
) -> None:
    """启动 B 站，确认当前页面后按需进入转正答题页面。

    启动后先截图识别页面状态。已在答题流程时保留当前页面；确认不在答题流程时，
    再显式启动 ``MainActivityV2``，随后按配置决定是否点击 App 内导航入口。
    """
    app.start()
    time.sleep(config.navigation.delay)

    logging.info("B 站启动完成，开始判断当前是否已处于答题页面")
    try:
        image = device.screenshot_png()
        lines = run_ocr(image, config.ocr.min_score, engine=ocr_engine)
    except Exception as exc:
        # 页面状态无法确认时禁止继续盲目点击，否则可能把正在答题但暂时截图失败的
        # 页面切走。抛出带阶段信息的异常，由入口统一结束任务。
        logging.error(
            "启动后答题页面判断失败；为避免重复导航，本次不点击“我的”和"
            "“挑战转正答题”：stage=startup_page_detection error=%s",
            exc,
        )
        raise RuntimeError(
            f"无法确认启动后的 B 站页面状态，已停止自动导航：{exc}"
        ) from exc
    page_marker = detect_quiz_page(lines)
    logging.debug(
        "启动后页面判断完成：ocr_lines=%d texts=%s",
        len(lines),
        [line.text for line in lines],
    )
    if page_marker is not None:
        logging.info(
            "触发答题页面幂等条件：marker=%s；"
            "因此保留当前页面，并跳过 MainActivityV2 及 App 内导航",
            page_marker,
        )
        return

    logging.info(
        "启动后未识别到答题页面特征；触发主页面回退条件，"
        "开始启动 MainActivityV2"
    )
    app.start_main_activity()
    time.sleep(config.navigation.delay)

    if config.navigation.skip:
        logging.warning(
            "当前不在答题页面，已启动 MainActivityV2，"
            "但 navigation.skip=true；因此跳过“我的”和“挑战转正答题”点击"
        )
        return

    logging.info(
        "MainActivityV2 启动并等待页面稳定完成，开始执行页面导航："
        "我的 -> 挑战转正答题"
    )
    app.click_text("我的", config.navigation.node_wait_timeout)
    time.sleep(config.navigation.delay)

    app.click_text("挑战转正答题", config.navigation.node_wait_timeout)
    time.sleep(config.navigation.delay)


def run(config: QuizConfig, runtime_device: RuntimeDevice) -> int:
    """运行答题主循环，返回适合作为进程退出码的整数。"""
    if config.execution.random_seed is not None:
        random.seed(config.execution.random_seed)

    logging.info(
        "启动答题任务：dry_run=%s once=%s skip_navigation=%s "
        "interval_range=%.1f-%.1f min_ocr_score=%.3f "
        "min_model_confidence=%.3f max_questions=%d "
        "retry_interval_range=%.1f-%.1f",
        config.execution.dry_run,
        config.execution.once,
        config.navigation.skip,
        config.ocr.interval_range[0],
        config.ocr.interval_range[1],
        config.ocr.min_score,
        config.model.min_confidence,
        config.execution.max_questions,
        config.execution.retry_interval_range[0],
        config.execution.retry_interval_range[1],
    )

    # dry_run 模式不初始化模型客户端，确保只执行截图和 OCR。
    model = None
    if not config.execution.dry_run:
        model = QuizAnswerModel(
            config.model.api_key,
            config.model.base_url,
            config.model.name,
            config.model.timeout,
        )

    # 严格使用官方“云机外 HTTP 调用”规范，地址拼装由 vmos_helper 统一负责。
    device_base_url = build_control_base_url(
        runtime_device.device_host,
        runtime_device.device_id,
    )
    device = ControlApiClient(device_base_url, runtime_device.request_timeout)
    app = BilibiliApp(device)
    logging.info("VMOS 设备客户端已初始化：base_url=%s", device_base_url)
    ocr_engine = create_ocr_engine()
    logging.info("OCR 引擎已初始化")
    navigate_to_quiz(app, device, config, ocr_engine)

    answered_count = 0
    last_clicked_question: str | None = None
    last_clicked_option_index: int | None = None
    attempted_option_indices: set[int] = set()
    captcha_active = False
    captcha_attempt_count = 0
    captcha_last_trigger: str = ""
    while True:
        # 首轮立即识别；后续等待均由上一轮的成功、失败或跳过分支显式触发，
        # 循环入口不统一休眠，便于从日志判断真实等待原因。
        logging.info("开始获取设备截图并识别当前页面")
        try:
            image = device.screenshot_png()
            width, height = png_size(image)
            lines = run_ocr(image, config.ocr.min_score, engine=ocr_engine)
            logging.debug(
                "本轮截图识别完成：width=%d height=%d ocr_lines=%d",
                width,
                height,
                len(lines),
            )
            screen_text = "\n".join(line.text for line in lines)
            # 验证码处理：支持刷新重试和目标字变化检测。
            if CAPTCHA_TRIGGER_TEXT in screen_text:
                # 提取当前验证码触发行的完整文本，用于检测目标字是否变化。
                current_trigger = ""
                for line in lines:
                    if CAPTCHA_TRIGGER_TEXT in line.text:
                        current_trigger = line.text
                        break

                # 如果已处理过但目标字发生了变化（刷新后新验证码），
                # 重置状态以重新分析。
                if captcha_active and current_trigger != captcha_last_trigger:
                    logging.info(
                        "验证码目标字已变化，重置状态重新分析："
                        "旧=%s 新=%s",
                        captcha_last_trigger,
                        current_trigger,
                    )
                    captcha_active = False

                if not captcha_active:
                    if captcha_attempt_count >= MAX_CAPTCHA_ATTEMPTS:
                        logging.error(
                            "验证码重试次数已达上限 %d，不再自动处理；"
                            "请手动完成验证码",
                            captcha_attempt_count,
                        )
                        captcha_active = True
                    else:
                        captcha_ok = handle_captcha(
                            CAPTCHA_TRIGGER_TEXT,
                            screen_text,
                            lines,
                            width,
                            height,
                            device,
                            config.click.jitter,
                        )
                        captcha_attempt_count += 1
                        captcha_last_trigger = current_trigger
                        if captcha_ok:
                            captcha_active = True
                        logging.info(
                            "验证码处理结果：success=%s attempt=%d/%d",
                            captcha_ok,
                            captcha_attempt_count,
                            MAX_CAPTCHA_ATTEMPTS,
                        )
                else:
                    logging.info("验证码页面仍然存在，本轮不重复调用处理脚本")
                if config.execution.once:
                    logging.info(
                        "任务结束：reason=once 检测到验证码 answered_count=%d",
                        answered_count,
                    )
                    return 0
                wait_random_interval(
                    config.execution.retry_interval_range,
                    "检测到验证码页面，等待后重新识别",
                    answered_count,
                )
                continue
            captcha_active = False
            captcha_attempt_count = 0
            captcha_last_trigger = ""

            # “提前交卷”是页面级动作，优先级高于题目解析和模型决策。只在 OCR
            # 明确命中屏幕底部按钮时点击，避免继续回答本页题目。
            early_submit_line = detect_early_submit(lines, height)
            if early_submit_line is not None:
                if config.execution.dry_run:
                    logging.info(
                        "触发提前交卷条件，但 dry_run=true；因此跳过点击："
                        "text=%s box=%s",
                        early_submit_line.text,
                        early_submit_line.box,
                    )
                    if config.execution.once:
                        logging.info(
                            "任务结束：reason=once dry_run提前交卷 "
                            "answered_count=%d",
                            answered_count,
                        )
                        return 0
                    wait_random_interval(
                        config.execution.retry_interval_range,
                        "dry_run 已跳过提前交卷点击，等待后重新识别",
                        answered_count,
                    )
                    continue

                x, y = random_click_point(
                    early_submit_line,
                    config.click.jitter,
                    width,
                    height,
                )
                logging.info(
                    "触发提前交卷条件，直接点击页面底部入口："
                    "text=%s box=%s click=(%d,%d)",
                    early_submit_line.text,
                    early_submit_line.box,
                    x,
                    y,
                )
                try:
                    device.click(x, y)
                except RuntimeError as exc:
                    logging.error(
                        "提前交卷点击失败：stage=early_submit "
                        "text=%s click=(%d,%d) error=%s",
                        early_submit_line.text,
                        x,
                        y,
                        exc,
                    )
                    if config.execution.once:
                        return 1
                    wait_random_interval(
                        config.execution.retry_interval_range,
                        "提前交卷点击失败，等待后重新识别",
                        answered_count,
                    )
                    continue

                if config.execution.once:
                    logging.info(
                        "任务结束：reason=once 已点击提前交卷 answered_count=%d",
                        answered_count,
                    )
                    return 0
                wait_random_interval(
                    config.execution.retry_interval_range,
                    "提前交卷点击成功，等待提交结果页面",
                    answered_count,
                )
                continue

            question_lines, options = extract_quiz(
                lines,
                height,
                config.ocr.option_count,
            )
            if len(options) < 2:
                raise RuntimeError(f"答案选项不足 2 个，实际识别到 {len(options)} 个")
            full_quiz = quiz_payload(question_lines, options)
            logging.info(
                "OCR 识别结果：%s",
                json.dumps(full_quiz, ensure_ascii=False),
            )
        except Exception as exc:
            logging.warning("本轮未识别出有效题目和答案：%s", exc)
            if config.execution.once:
                logging.error(
                    "任务结束：reason=once 本轮识别失败 answered_count=%d",
                    answered_count,
                )
                return 1
            wait_random_interval(
                config.execution.retry_interval_range,
                "题目识别失败，等待后重新截图",
                answered_count,
            )
            continue

        question = full_quiz["question"]
        same_as_last_clicked = question == last_clicked_question
        wrong_feedback_indices = detect_wrong_answer_options(options)
        direct_retry_index: int | None = None

        if not same_as_last_clicked:
            # 题目变化意味着进入了新题；旧题的错误选项索引不能沿用。
            attempted_option_indices.clear()
            last_clicked_option_index = None

        if wrong_feedback_indices:
            # OCR 可直接定位当前变成“别气馁”的选项；同时保留本进程中已经尝试过的
            # 索引，应对反馈文案刷新后无法再从当前截图看到更早错误项的情况。
            attempted_option_indices.update(wrong_feedback_indices)
            if same_as_last_clicked and last_clicked_option_index is not None:
                attempted_option_indices.add(last_clicked_option_index)
            logging.warning(
                "触发答错反馈条件：question=%s feedback_indices=%s "
                "last_clicked_index=%s excluded_indices=%s；"
                "因此不等待翻题且不再调用模型，直接点击下一个未尝试选项",
                question,
                sorted(wrong_feedback_indices),
                last_clicked_option_index,
                sorted(attempted_option_indices),
            )
            direct_retry_index = next_retry_option_index(
                len(options),
                attempted_option_indices,
                last_clicked_option_index,
            )
        elif same_as_last_clicked:
            # 同一题且没有“别气馁”反馈，才表示页面可能仍在提交或翻题过程中。
            logging.info("页面仍是上一题，跳过重复调用和点击：%s", question)
            if config.execution.once:
                logging.info(
                    "任务结束：reason=once 页面未翻题 answered_count=%d",
                    answered_count,
                )
                return 0
            wait_random_interval(
                config.execution.retry_interval_range,
                "页面仍是上一题，等待后重新识别",
                answered_count,
            )
            continue

        quiz = quiz_payload(
            question_lines,
            options,
            attempted_option_indices,
        )
        if not quiz["options"] or (
            wrong_feedback_indices and direct_retry_index is None
        ):
            logging.error(
                "当前题目的所有选项都已被答错反馈排除，无法继续选择："
                "question=%s excluded_indices=%s option_count=%d",
                question,
                sorted(attempted_option_indices),
                len(options),
            )
            if config.execution.once:
                return 1
            wait_random_interval(
                config.execution.retry_interval_range,
                "所有选项均已排除，等待页面状态变化",
                answered_count,
            )
            continue
        if attempted_option_indices:
            logging.info(
                "构造答错直接重试候选：question=%s excluded_indices=%s "
                "remaining_options=%s",
                question,
                sorted(attempted_option_indices),
                json.dumps(quiz["options"], ensure_ascii=False),
            )

        if config.execution.dry_run:
            logging.info(
                "触发 dry-run 条件：已识别题目，但跳过模型调用和答案点击"
            )
            if config.execution.once:
                logging.info(
                    "任务结束：reason=once dry_run answered_count=%d",
                    answered_count,
                )
                return 0
            wait_random_interval(
                config.execution.retry_interval_range,
                "dry_run 已跳过模型和点击，等待后继续识别",
                answered_count,
            )
            continue

        try:
            if direct_retry_index is not None:
                answer = ModelAnswer(
                    direct_retry_index,
                    1.0,
                    "检测到“别气馁”，按顺序直接点击下一个未尝试选项",
                )
                logging.info(
                    "答错后直接选择下一个选项：question=%s "
                    "selected_index=%d excluded_indices=%s model_call=skipped",
                    question,
                    answer.answer_index,
                    sorted(attempted_option_indices),
                )
            else:
                assert model is not None
                answer = model.choose(quiz)
                logging.info(
                    "模型选择结果：%s",
                    json.dumps(answer.as_dict(), ensure_ascii=False),
                )
            # 低置信度宁可跳过，防止模型不确定时产生不可逆的错误点击。
            if answer.confidence < config.model.min_confidence:
                logging.warning(
                    "模型置信度 %.3f 低于阈值 %.3f，本题不点击",
                    answer.confidence,
                    config.model.min_confidence,
                )
                if config.execution.once:
                    logging.error(
                        "任务结束：reason=once 模型置信度不足 "
                        "answered_count=%d",
                        answered_count,
                    )
                    return 1
                wait_random_interval(
                    config.execution.retry_interval_range,
                    "模型置信度不足，等待后重新评估当前页面",
                    answered_count,
                )
                continue

            selected = options[answer.answer_index]
            x, y = random_click_point(
                selected,
                config.click.jitter,
                width,
                height,
            )
            logging.info(
                "点击选项 %d“%s”：原始屏幕坐标 (%d, %d)",
                answer.answer_index,
                selected.text,
                x,
                y,
            )
            device.click(x, y)
            last_clicked_question = question
            last_clicked_option_index = answer.answer_index
            attempted_option_indices.add(answer.answer_index)
            answered_count += 1

            # 若点击后已经满足退出条件，不再执行没有意义的额外等待。
            if config.execution.once or (
                config.execution.max_questions > 0
                and answered_count >= config.execution.max_questions
            ):
                reason = (
                    "once"
                    if config.execution.once
                    else "达到 max_questions"
                )
                logging.info(
                    "任务结束：reason=%s answered_count=%d",
                    reason,
                    answered_count,
                )
                return 0

            wait_random_interval(
                config.ocr.interval_range,
                "答案点击成功，等待后识别下一题",
                answered_count,
            )
        except RuntimeError as exc:
            logging.error("答案决策或点击失败，本题未点击：%s", exc)
            if config.execution.once:
                logging.error(
                    "任务结束：reason=once 模型或点击失败 answered_count=%d",
                    answered_count,
                )
                return 1
            wait_random_interval(
                config.execution.retry_interval_range,
                "答案决策或点击失败，等待后重新处理",
                answered_count,
            )
            continue


def main(argv: list[str] | None = None) -> int:
    """配置日志、处理顶层异常并启动任务。"""
    config_path, runtime_device = parse_arguments(argv)

    try:
        config = load_config(config_path)
    except RuntimeError as exc:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        logging.error("加载配置失败：path=%s error=%s", config_path, exc)
        return 1

    logging.basicConfig(
        level=getattr(logging, config.logging.level),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.info(
        "配置及设备参数加载成功：path=%s device_id=%s device_host=%s request_timeout=%s",
        config_path,
        runtime_device.device_id,
        runtime_device.device_host,
        runtime_device.request_timeout,
    )
    logging.debug("完整任务配置：%s", config)
    try:
        return run(config, runtime_device)
    except KeyboardInterrupt:
        logging.info("收到中断，脚本已停止")
        return 130
    except RuntimeError as exc:
        logging.error("%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

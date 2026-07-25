#!/usr/bin/env python3
"""哔哩哔哩转正答题脚本的唯一入口。"""

from __future__ import annotations

import json
import logging
import random
import sys
import time
from pathlib import Path

# 同时支持 `python -m bilibili.quiz.main` 和直接执行此文件。
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bilibili.helper import BilibiliApp  # noqa: E402
from bilibili.quiz.helper import (  # noqa: E402
    QuizAnswerModel,
    QuizConfig,
    extract_quiz,
    handle_captcha,
    load_config,
    quiz_payload,
    random_click_point,
)
from common_helper import create_ocr_engine, png_size, run_ocr  # noqa: E402
from vmos_helper import (  # noqa: E402
    ControlApiClient,
    build_control_base_url,
)


CONFIG_PATH = Path(__file__).with_name("config.yaml")
CAPTCHA_TRIGGER_TEXT = "请在下图依次点击"


def navigate_to_quiz(
    app: BilibiliApp,
    config: QuizConfig,
) -> None:
    """启动 B 站并通过无障碍文本节点进入转正答题页面。"""
    app.start()
    time.sleep(config.navigation.delay)

    app.click_text("我的", config.navigation.node_wait_timeout)
    time.sleep(config.navigation.delay)

    app.click_text("挑战转正答题", config.navigation.node_wait_timeout)
    time.sleep(config.navigation.delay)


def run(config: QuizConfig) -> int:
    """运行答题主循环，返回适合作为进程退出码的整数。"""
    if config.execution.random_seed is not None:
        random.seed(config.execution.random_seed)

    logging.info(
        "启动答题任务：dry_run=%s once=%s skip_navigation=%s "
        "interval_range=%.1f-%.1f min_ocr_score=%.3f "
        "min_model_confidence=%.3f max_questions=%d",
        config.execution.dry_run,
        config.execution.once,
        config.navigation.skip,
        config.ocr.interval_range[0],
        config.ocr.interval_range[1],
        config.ocr.min_score,
        config.model.min_confidence,
        config.execution.max_questions,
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
        config.device.device_host,
        config.device.device_id,
    )
    device = ControlApiClient(device_base_url, config.device.request_timeout)
    app = BilibiliApp(device)
    logging.info("VMOS 设备客户端已初始化：base_url=%s", device_base_url)
    ocr_engine = create_ocr_engine()
    logging.info("OCR 引擎已初始化")
    if not config.navigation.skip:
        navigate_to_quiz(app, config)

    answered_count = 0
    last_answered_question: str | None = None
    captcha_active = False
    while True:
        # 首轮立即识别；后续轮次的随机等待只发生在上一次答案点击成功之后。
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
            # 验证码停留期间只处理一次，防止每轮输出大量重复日志。
            if CAPTCHA_TRIGGER_TEXT in screen_text:
                if not captcha_active:
                    handle_captcha(
                        CAPTCHA_TRIGGER_TEXT,
                        screen_text,
                        lines,
                        width,
                        height,
                    )
                    captcha_active = True
                else:
                    logging.info("验证码页面仍然存在，本轮不重复调用处理脚本")
                if config.execution.once:
                    logging.info(
                        "任务结束：reason=once 检测到验证码 answered_count=%d",
                        answered_count,
                    )
                    return 0
                continue
            captcha_active = False
            question_lines, options = extract_quiz(
                lines,
                height,
                config.ocr.option_count,
            )
            if len(options) < 2:
                raise RuntimeError(f"答案选项不足 2 个，实际识别到 {len(options)} 个")
            quiz = quiz_payload(question_lines, options)
            logging.info("OCR 识别结果：%s", json.dumps(quiz, ensure_ascii=False))
        except Exception as exc:
            logging.warning("本轮未识别出有效题目和答案：%s", exc)
            if config.execution.once:
                logging.error(
                    "任务结束：reason=once 本轮识别失败 answered_count=%d",
                    answered_count,
                )
                return 1
            continue

        question = quiz["question"]
        # 页面未翻题时禁止再次调用模型和点击，避免同一答案被重复触发。
        if question == last_answered_question:
            logging.info("页面仍是上一题，跳过重复调用和点击：%s", question)
            if config.execution.once:
                logging.info(
                    "任务结束：reason=once 页面未翻题 answered_count=%d",
                    answered_count,
                )
                return 0
            continue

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
            continue

        assert model is not None
        try:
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
            last_answered_question = question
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

            interval_min, interval_max = config.ocr.interval_range
            wait_seconds = random.uniform(interval_min, interval_max)
            logging.info(
                "答案点击成功，触发下一题等待：range=%.1f-%.1f "
                "wait_seconds=%.3f answered_count=%d",
                interval_min,
                interval_max,
                wait_seconds,
                answered_count,
            )
            time.sleep(wait_seconds)
        except RuntimeError as exc:
            logging.error("模型选择或点击失败，本题未点击：%s", exc)
            if config.execution.once:
                logging.error(
                    "任务结束：reason=once 模型或点击失败 answered_count=%d",
                    answered_count,
                )
                return 1
            continue


def main() -> int:
    """配置日志、处理顶层异常并启动任务。"""
    try:
        config = load_config(CONFIG_PATH)
    except RuntimeError as exc:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        logging.error("加载配置失败：path=%s error=%s", CONFIG_PATH, exc)
        return 1

    logging.basicConfig(
        level=getattr(logging, config.logging.level),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.info("配置加载成功：path=%s", CONFIG_PATH)
    logging.debug("完整任务配置：%s", config)
    try:
        return run(config)
    except KeyboardInterrupt:
        logging.info("收到中断，脚本已停止")
        return 130
    except RuntimeError as exc:
        logging.error("%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

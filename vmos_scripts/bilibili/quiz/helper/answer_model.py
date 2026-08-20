"""转正答题任务专用的文本大模型封装。"""

from __future__ import annotations

import json
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any


LOGGER = logging.getLogger(__name__)
SYSTEM_PROMPT = """\
你是一个严谨的中文选择题答题器。
阅读用户 JSON 中的 question 和 options，选择唯一最正确的选项。
只输出合法 JSON 对象，且只能包含 answerIndex、confidence、reason。
answerIndex 必须引用真实选项；confidence 为 0 到 1；reason 不超过 80 个汉字。
示例：{"answerIndex":0,"confidence":0.99,"reason":"简短依据"}
"""
NICKNAME_SYSTEM_PROMPT = """\
你是一个影视推广账号昵称生成器。
用户是一名影视剧推广工作者，请生成一个贴合影视、追剧、光影或推荐主题的昵称。
昵称必须是自然、易记的中英文数字组合，其中中文部分必须为 3 个汉字，英文部分
必须为 3 个英文字母，并以用户指定的 6 位数字结尾。
只允许中文汉字、英文字母和数字；不含空格、标点、引号、平台名或“官方”字样。
用户消息会提供用于打散重复结果的创意标识和本次唯一数字尾缀。每次必须基于创意标识
更换意象和选词，创意标识不得出现在昵称中；昵称必须以数字尾缀原样结尾，也不要复用示例昵称。
只输出合法 JSON 对象，且只能包含 nickname。
格式示例：{"nickname":"光影剧Box123456"}
"""
NICKNAME_JUDGE_SYSTEM_PROMPT = """\
你负责判断昵称提交后的 OCR 文本是否表示提交失败。
重点识别中英文的昵称重复、昵称不合法、昵称包含敏感词、昵称长度不符合要求、提交失败等
错误提示，包括 nickname already exists、invalid nickname、sensitive words、submission failed 等语义。
如果 OCR 文本只有正常的昵称弹窗、成功页面或普通按钮，不要判定为错误。
只输出合法 JSON 对象，且只能包含 isError、reason、suggestion。
isError 必须是布尔值；reason 和 suggestion 必须是字符串。
没有错误时 suggestion 返回空字符串。
格式示例：{"isError":false,"reason":"未发现提交失败提示","suggestion":""}
"""
NICKNAME_ALLOWED_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]+")


def _validate_generated_nickname(nickname: str) -> str:
    """严格校验单个昵称的字符集合和中英文数字数量。"""
    chinese_count = sum("\u4e00" <= char <= "\u9fff" for char in nickname)
    english_count = sum(
        "A" <= char <= "Z" or "a" <= char <= "z" for char in nickname
    )
    digit_count = sum("0" <= char <= "9" for char in nickname)
    if (
        not NICKNAME_ALLOWED_RE.fullmatch(nickname)
        or not 3 <= chinese_count <= 5
        or not 3 <= english_count <= 5
        or digit_count < 1
    ):
        raise RuntimeError(
            "昵称必须只包含中文汉字、英文字母和数字，且中文、英文分别为 3 到 5 个字符，"
            "至少包含 1 个数字："
            f"{nickname!r}"
        )
    return nickname


def parse_generated_nickname(
    content: str,
    unique_suffix: str | None = None,
) -> str:
    """解析并校验昵称响应，可用受控数字尾缀保证不同请求不会总是同名。"""
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"昵称生成模型未返回合法 JSON：{content}") from exc
    if not isinstance(result, dict) or set(result) != {"nickname"}:
        raise RuntimeError("昵称生成模型必须只返回 nickname 字段")
    nickname = result["nickname"]
    if not isinstance(nickname, str):
        raise RuntimeError(f"昵称必须是字符串：{nickname!r}")
    nickname = _validate_generated_nickname(nickname.strip())
    if unique_suffix is not None:
        if re.fullmatch(r"[1-9][0-9]{5}", unique_suffix) is None:
            raise RuntimeError(f"昵称唯一数字尾缀非法：{unique_suffix!r}")
        # 部分模型会忽略随机标识并持续返回同一高概率昵称。本地各保留前三个
        # 中英文字符并拼入随机尾缀，使最终长度固定为 12，避免唯一性兜底反而超长。
        chinese = "".join(
            char for char in nickname if "\u4e00" <= char <= "\u9fff"
        )[:3]
        english = "".join(
            char
            for char in nickname
            if "A" <= char <= "Z" or "a" <= char <= "z"
        )[:3]
        nickname = f"{chinese}{english}{unique_suffix}"
    return _validate_generated_nickname(nickname)


@dataclass(frozen=True)
class ModelAnswer:
    """经过字段、类型和选项索引校验的模型答案。"""

    answer_index: int
    confidence: float
    reason: str

    def as_dict(self) -> dict[str, Any]:
        """转换为与模型响应一致的字典。"""
        return {
            "answerIndex": self.answer_index,
            "confidence": self.confidence,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class NicknameJudgement:
    """昵称提交后由文本模型返回的错误判断和重试建议。"""

    is_error: bool
    reason: str
    suggestion: str

    def as_dict(self) -> dict[str, Any]:
        """转换为模型约定的 JSON 字段。"""
        return {
            "isError": self.is_error,
            "reason": self.reason,
            "suggestion": self.suggestion,
        }


def parse_nickname_judgement(content: str) -> NicknameJudgement:
    """解析并校验昵称提交结果判断模型的 JSON 响应。"""
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"昵称错误判断模型未返回合法 JSON：{content}") from exc
    expected = {"isError", "reason", "suggestion"}
    if not isinstance(result, dict) or set(result) != expected:
        raise RuntimeError(
            f"昵称错误判断模型字段不符合要求：expected={sorted(expected)} "
            f"actual={sorted(result) if isinstance(result, dict) else type(result).__name__}"
        )
    if type(result["isError"]) is not bool:
        raise RuntimeError(f"昵称错误判断模型 isError 非布尔值：{result['isError']!r}")
    if not isinstance(result["reason"], str):
        raise RuntimeError("昵称错误判断模型 reason 必须是字符串")
    if not isinstance(result["suggestion"], str):
        raise RuntimeError("昵称错误判断模型 suggestion 必须是字符串")
    return NicknameJudgement(
        result["isError"],
        result["reason"].strip(),
        result["suggestion"].strip(),
    )


class QuizAnswerModel:
    """调用 OpenAI 兼容接口并严格校验答题与昵称 JSON 响应。"""

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float) -> None:
        if not api_key:
            raise RuntimeError(
                "未配置答题模型 API Key：请填写 answer_model.api_key "
                "或设置 DASHSCOPE_API_KEY"
            )
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError(
                "未安装 openai，请执行：python3 -m pip install -r requirements.txt"
            ) from exc
        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)
        self.model = model

    def choose(self, quiz: dict[str, Any]) -> ModelAnswer:
        """选择答案；模型输出字段、类型或索引不合法时拒绝结果。"""
        LOGGER.info(
            "请求答题模型：model=%s option_count=%d",
            self.model,
            len(quiz.get("options", [])),
        )
        LOGGER.debug(
            "答题模型提示词：system=%s user=%s",
            SYSTEM_PROMPT,
            json.dumps(quiz, ensure_ascii=False),
        )
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": json.dumps(quiz, ensure_ascii=False),
                    },
                ],
                response_format={"type": "json_object"},
                temperature=0,
                extra_body={"enable_thinking": False},
            )
            content = completion.choices[0].message.content
        except Exception as exc:
            raise RuntimeError(f"调用答题模型失败：{exc}") from exc
        if not content:
            raise RuntimeError("答题模型返回内容为空")
        LOGGER.debug("答题模型原始响应：%s", content)
        try:
            result = json.loads(content)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"答题模型未返回合法 JSON：{content}") from exc
        if not isinstance(result, dict):
            raise RuntimeError("答题模型 JSON 顶层必须是对象")
        expected = {"answerIndex", "confidence", "reason"}
        if set(result) != expected:
            raise RuntimeError(
                f"答题模型字段不符合要求：expected={sorted(expected)} "
                f"actual={sorted(result)}"
            )
        answer_index = result["answerIndex"]
        confidence = result["confidence"]
        reason = result["reason"]
        valid_indices = {item["index"] for item in quiz["options"]}
        if type(answer_index) is not int or answer_index not in valid_indices:
            raise RuntimeError(f"答题模型返回不存在的索引：{answer_index!r}")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= float(confidence) <= 1
        ):
            raise RuntimeError(f"答题模型置信度非法：{confidence!r}")
        if not isinstance(reason, str) or not reason.strip():
            raise RuntimeError("答题模型 reason 为空")
        answer = ModelAnswer(answer_index, float(confidence), reason.strip())
        LOGGER.info(
            "答题模型响应校验通过：answer_index=%d confidence=%.3f",
            answer.answer_index,
            answer.confidence,
        )
        return answer

    def generate_nickname(self, feedback: str = "") -> str:
        """生成带随机数字尾缀的昵称，并把失败建议作为下一次生成约束。"""
        # 不同设备任务原先发送完全相同的请求，temperature 只能增加随机性，不能
        # 防止模型高概率答案或服务端缓存导致重名。每次使用系统安全随机标识打散请求；
        # 标识只作为创意扰动，不允许出现在最终昵称中。
        creative_token = secrets.token_hex(8)
        unique_suffix = str(100000 + int(creative_token, 16) % 900000)
        feedback_prompt = (
            f"上一次提交失败，模型建议：{feedback.strip()}。请严格根据该建议更换昵称。"
            if feedback.strip()
            else ""
        )
        user_prompt = (
            "我是一个影视剧推广工作者，请生成一个中文 3 字、英文 3 字并以指定 6 位数字结尾的"
            "中英文数字组合昵称，只返回一个。"
            f"{feedback_prompt}"
            f"本次创意标识：{creative_token}。该标识仅用于改变本次选词，不得出现在昵称中。"
            f"本次唯一数字尾缀：{unique_suffix}。昵称必须以该尾缀原样结尾，不能使用其他数字。"
        )
        LOGGER.info(
            "请求昵称生成模型：model=%s creative_token=%s unique_suffix=%s",
            self.model,
            creative_token,
            unique_suffix,
        )
        LOGGER.debug(
            "昵称生成模型提示词：system=%s user=%s",
            NICKNAME_SYSTEM_PROMPT,
            user_prompt,
        )
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": NICKNAME_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0.8,
                extra_body={"enable_thinking": False},
            )
            content = completion.choices[0].message.content
        except Exception as exc:
            raise RuntimeError(f"调用昵称生成模型失败：{exc}") from exc
        if not content:
            raise RuntimeError("昵称生成模型返回内容为空")
        LOGGER.debug("昵称生成模型原始响应：%s", content)
        nickname = parse_generated_nickname(content, unique_suffix)
        LOGGER.info("昵称生成模型响应校验通过：nickname=%s", nickname)
        return nickname

    def judge_nickname_error(
        self,
        nickname: str,
        ocr_texts: list[str],
    ) -> NicknameJudgement:
        """根据提交后的 OCR 文本判断昵称是否失败，并返回下一次生成建议。"""
        payload = {
            "nickname": nickname,
            "ocrTexts": ocr_texts,
        }
        LOGGER.info(
            "请求昵称提交结果判断模型：model=%s ocr_line_count=%d",
            self.model,
            len(ocr_texts),
        )
        LOGGER.debug(
            "昵称提交结果判断模型提示词：system=%s user=%s",
            NICKNAME_JUDGE_SYSTEM_PROMPT,
            json.dumps(payload, ensure_ascii=False),
        )
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": NICKNAME_JUDGE_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ],
                response_format={"type": "json_object"},
                temperature=0,
                extra_body={"enable_thinking": False},
            )
            content = completion.choices[0].message.content
        except Exception as exc:
            raise RuntimeError(f"调用昵称错误判断模型失败：{exc}") from exc
        if not content:
            raise RuntimeError("昵称错误判断模型返回内容为空")
        LOGGER.debug("昵称错误判断模型原始响应：%s", content)
        judgement = parse_nickname_judgement(content)
        LOGGER.info(
            "昵称提交结果判断完成：is_error=%s reason=%s",
            judgement.is_error,
            judgement.reason,
        )
        return judgement

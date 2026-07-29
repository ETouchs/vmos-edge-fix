"""转正答题任务专用的文本大模型封装。"""

from __future__ import annotations

import json
import logging
import re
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
昵称必须是自然、易记的中英文组合，同时至少包含一个中文汉字和一个英文字母。
总长度必须为 2 到 8 个字符，只允许中文汉字和英文字母；不含数字、空格、标点、
引号、平台名或“官方”字样。
只输出合法 JSON 对象，且只能包含 nickname。
示例：{"nickname":"光影Lens"}
"""
NICKNAME_RE = re.compile(
    r"(?=.{2,8}\Z)(?=.*[\u4e00-\u9fff])(?=.*[A-Za-z])"
    r"[\u4e00-\u9fffA-Za-z]+"
)


def parse_generated_nickname(content: str) -> str:
    """解析并校验昵称模型的单字段 JSON 响应。"""
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"昵称生成模型未返回合法 JSON：{content}") from exc
    if not isinstance(result, dict) or set(result) != {"nickname"}:
        raise RuntimeError("昵称生成模型必须只返回 nickname 字段")
    nickname = result["nickname"]
    if not isinstance(nickname, str) or not NICKNAME_RE.fullmatch(
        nickname.strip()
    ):
        raise RuntimeError(
            "昵称必须是 2 到 8 个字符且同时包含中文汉字和英文字母："
            f"{nickname!r}"
        )
    return nickname.strip()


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

    def generate_nickname(self) -> str:
        """为影视剧推广账号生成一个经过字符和长度校验的中英混合昵称。"""
        LOGGER.info("请求昵称生成模型：model=%s", self.model)
        LOGGER.debug("昵称生成模型提示词：%s", NICKNAME_SYSTEM_PROMPT)
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": NICKNAME_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            "我是一个影视剧推广工作者，帮我想一个贴合的中英文"
                            "组合名字，只返回一个。"
                        ),
                    },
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
        nickname = parse_generated_nickname(content)
        LOGGER.info("昵称生成模型响应校验通过：nickname=%s", nickname)
        return nickname

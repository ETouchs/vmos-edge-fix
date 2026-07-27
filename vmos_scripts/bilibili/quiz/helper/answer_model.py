"""转正答题任务专用的大模型答题封装。"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any


LOGGER = logging.getLogger(__name__)
SYSTEM_PROMPT = """\
你是一个严谨的中文选择题答题器。

任务：
1. 阅读用户提供的 JSON，其中包含 question 和 options。
2. 根据可靠知识选择唯一一个最正确的选项。
3. answerIndex 必须等于 options 中真实存在的 index，禁止返回坐标。
4. confidence 必须是 0 到 1 的数字，表示你对答案的信心。
5. reason 使用简短中文说明依据，不超过 80 个汉字。

输出规则：
- 只输出一个合法 JSON 对象，不要输出 Markdown、代码块或额外文字。
- JSON 必须且只能包含 answerIndex、confidence、reason 三个字段。
- 格式示例：
  {"answerIndex": 0, "confidence": 0.99, "reason": "简短依据"}
"""


@dataclass(frozen=True)
class ModelAnswer:
    """经过字段、类型和选项索引校验的模型答案。"""

    answer_index: int
    confidence: float
    reason: str

    def as_dict(self) -> dict[str, Any]:
        """转换为与模型响应字段一致的可序列化字典。"""
        return {
            "answerIndex": self.answer_index,
            "confidence": self.confidence,
            "reason": self.reason,
        }


class QuizAnswerModel:
    """调用 OpenAI 兼容接口并严格校验选择题 JSON 响应。"""

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError(
                "未安装 openai，请执行：python3 -m pip install openai"
            ) from exc

        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)
        self.model = model

    def choose(self, quiz: dict[str, Any]) -> ModelAnswer:
        """选择答案；模型输出字段、类型或索引不合法时拒绝返回结果。"""
        LOGGER.info(
            "请求答题模型：model=%s option_count=%d",
            self.model,
            len(quiz.get("options", [])),
        )
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            "请根据以下选择题返回严格的 JSON 答案：\n"
                            + json.dumps(quiz, ensure_ascii=False)
                        ),
                    },
                ],
                response_format={"type": "json_object"},
                temperature=0,
                extra_body={"enable_thinking": False},
            )
            content = completion.choices[0].message.content
        except Exception as exc:
            raise RuntimeError(f"调用大模型失败：{exc}") from exc
        if not content:
            raise RuntimeError("模型返回内容为空")
        try:
            result = json.loads(content)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"模型未返回合法 JSON：{content}") from exc

        if not isinstance(result, dict):
            raise RuntimeError(f"模型 JSON 顶层必须是对象，实际为：{type(result).__name__}")
        expected_keys = {"answerIndex", "confidence", "reason"}
        if set(result) != expected_keys:
            raise RuntimeError(
                f"模型 JSON 字段不符合要求：期望 {sorted(expected_keys)}，"
                f"实际 {sorted(result)}"
            )

        answer_index = result["answerIndex"]
        confidence = result["confidence"]
        reason = result["reason"]
        valid_indices = {item["index"] for item in quiz["options"]}
        if type(answer_index) is not int or answer_index not in valid_indices:
            raise RuntimeError(f"模型返回了不存在的 answerIndex：{answer_index!r}")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= float(confidence) <= 1
        ):
            raise RuntimeError(f"模型返回了非法 confidence：{confidence!r}")
        if not isinstance(reason, str) or not reason.strip():
            raise RuntimeError("模型返回的 reason 为空或不是字符串")

        answer = ModelAnswer(answer_index, float(confidence), reason.strip())
        LOGGER.info(
            "答题模型响应校验通过：answer_index=%d confidence=%.3f",
            answer.answer_index,
            answer.confidence,
        )
        return answer

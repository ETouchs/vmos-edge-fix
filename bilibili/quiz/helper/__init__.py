"""哔哩哔哩转正答题任务的内部封装。"""

from .answer_model import ModelAnswer, QuizAnswerModel
from .captcha import handle_captcha
from .config import QuizConfig, load_config
from .quiz import (
    CAPTCHA_TRIGGER_TEXT,
    detect_quiz_page,
    extract_quiz,
    quiz_payload,
    random_click_point,
)
from .timing import wait_random_interval

__all__ = [
    "ModelAnswer",
    "CAPTCHA_TRIGGER_TEXT",
    "QuizAnswerModel",
    "QuizConfig",
    "detect_quiz_page",
    "extract_quiz",
    "handle_captcha",
    "load_config",
    "quiz_payload",
    "random_click_point",
    "wait_random_interval",
]

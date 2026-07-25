"""哔哩哔哩转正答题任务的内部封装。"""

from .answer_model import ModelAnswer, QuizAnswerModel
from .captcha import handle_captcha
from .config import QuizConfig, load_config
from .quiz import extract_quiz, quiz_payload, random_click_point
from .timing import wait_random_interval

__all__ = [
    "ModelAnswer",
    "QuizAnswerModel",
    "QuizConfig",
    "extract_quiz",
    "handle_captcha",
    "load_config",
    "quiz_payload",
    "random_click_point",
    "wait_random_interval",
]

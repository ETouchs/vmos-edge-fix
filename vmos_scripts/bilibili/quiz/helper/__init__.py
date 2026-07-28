"""哔哩哔哩转正答题任务的内部封装。"""

from .answer_model import ModelAnswer, QuizAnswerModel
from .captcha import MAX_CAPTCHA_ATTEMPTS, handle_captcha
from .config import QuizConfig, load_config
from .quiz import (
    CAPTCHA_TRIGGER_TEXT,
    detect_early_submit,
    detect_quiz_page,
    detect_wrong_answer_options,
    extract_quiz,
    next_retry_option_index,
    quiz_payload,
    random_click_point,
)
from .timing import wait_random_interval

__all__ = [
    "MAX_CAPTCHA_ATTEMPTS",
    "ModelAnswer",
    "CAPTCHA_TRIGGER_TEXT",
    "QuizAnswerModel",
    "QuizConfig",
    "detect_early_submit",
    "detect_quiz_page",
    "detect_wrong_answer_options",
    "extract_quiz",
    "handle_captcha",
    "load_config",
    "next_retry_option_index",
    "quiz_payload",
    "random_click_point",
    "wait_random_interval",
]

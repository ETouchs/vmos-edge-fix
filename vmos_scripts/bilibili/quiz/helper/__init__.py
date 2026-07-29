"""哔哩哔哩转正答题任务的内部封装。"""

from .answer_model import ModelAnswer, QuizAnswerModel, parse_generated_nickname
from .captcha import MAX_CAPTCHA_ATTEMPTS, refresh_captcha, submit_captcha
from .captcha_vision import (
    MATCH_PROMPT,
    CandidateRegion,
    CaptchaLayout,
    CaptchaLayoutDetector,
    CaptchaMatch,
    CaptchaMatcher,
    CaptchaMatchResult,
    parse_captcha_match,
    random_pixel_click,
)
from .config import QuizConfig, load_config
from .question_bank import (
    BankHit,
    QuestionBank,
    QuestionIdentity,
    build_question_identity,
    lookup_question_bank_read_only,
    normalize_quiz_text,
)
from .quiz import (
    CAPTCHA_TRIGGER_TEXT,
    NicknameDialog,
    detect_early_submit,
    detect_nickname_dialog,
    detect_promotion_success,
    detect_quiz_complete,
    detect_quiz_page,
    detect_wrong_answer_options,
    extract_quiz,
    next_retry_option_index,
    page_kind,
    quiz_payload,
    random_ocr_click_point,
)
from .timing import wait_page_transition, wait_random_interval
from .workflow import QuizWorkflow

__all__ = [
    "BankHit",
    "CAPTCHA_TRIGGER_TEXT",
    "MATCH_PROMPT",
    "MAX_CAPTCHA_ATTEMPTS",
    "CandidateRegion",
    "CaptchaLayout",
    "CaptchaLayoutDetector",
    "CaptchaMatch",
    "CaptchaMatchResult",
    "CaptchaMatcher",
    "ModelAnswer",
    "NicknameDialog",
    "QuestionBank",
    "QuestionIdentity",
    "QuizAnswerModel",
    "QuizConfig",
    "QuizWorkflow",
    "build_question_identity",
    "detect_early_submit",
    "detect_nickname_dialog",
    "detect_promotion_success",
    "detect_quiz_complete",
    "detect_quiz_page",
    "detect_wrong_answer_options",
    "extract_quiz",
    "load_config",
    "lookup_question_bank_read_only",
    "next_retry_option_index",
    "normalize_quiz_text",
    "page_kind",
    "parse_captcha_match",
    "parse_generated_nickname",
    "quiz_payload",
    "random_ocr_click_point",
    "random_pixel_click",
    "refresh_captcha",
    "submit_captcha",
    "wait_page_transition",
    "wait_random_interval",
]

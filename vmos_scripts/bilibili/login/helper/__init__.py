"""BI 站接码登录场景的内部公共接口。"""

from .captcha import (
    PixelBBox,
    PixelPoint,
    SliderCaptchaDetector,
    SliderCaptchaLayout,
)
from .config import LoginConfig, load_config
from .runtime import LoginRuntimeParameters, load_runtime_parameters
from .sms import (
    ActivationLease,
    ActivationLeaseState,
    CancellationDecision,
    CancellationResult,
    GrizzlySmsClient,
    GrizzlySmsRequestError,
    GrizzlySmsResponseError,
    GrizzlyStatusUpdateError,
    NationalPhoneNumber,
    SmsActivation,
    SmsCountry,
    parse_national_phone_number,
)
from .workflow import (
    LoginPageSnapshot,
    LoginPageState,
    LoginWorkflow,
    SmsManualInterventionRequired,
)

__all__ = [
    "LoginConfig",
    "LoginRuntimeParameters",
    "LoginPageSnapshot",
    "LoginPageState",
    "LoginWorkflow",
    "PixelBBox",
    "PixelPoint",
    "SliderCaptchaDetector",
    "SliderCaptchaLayout",
    "ActivationLease",
    "ActivationLeaseState",
    "CancellationDecision",
    "CancellationResult",
    "GrizzlySmsClient",
    "GrizzlySmsRequestError",
    "GrizzlySmsResponseError",
    "GrizzlyStatusUpdateError",
    "NationalPhoneNumber",
    "SmsActivation",
    "SmsCountry",
    "SmsManualInterventionRequired",
    "parse_national_phone_number",
    "load_config",
    "load_runtime_parameters",
]

"""Grizzly SMS 客户端与单个激活号码的生命周期守护。"""

from __future__ import annotations

import json
import logging
import math
import re
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Any

import certifi


LOGGER = logging.getLogger(__name__)
GRIZZLY_API_URL = "https://api.grizzlysms.com/stubs/handler_api.php"
SERVICE_CODE = "zs"
ERROR_PREFIXES = (
    "BAD_KEY",
    "BAD_ACTION",
    "BAD_SERVICE",
    "BAD_STATUS",
    "NO_ACTIVATION",
    "NO_NUMBERS",
    "NO_BALANCE",
    "MAX_PRICE_EXCEEDED",
    "SERVICE_UNAVAILABLE_REGION",
    "ERROR_SQL",
)


class GrizzlySmsRequestError(RuntimeError):
    """Grizzly HTTP 请求未完成；调用方可在业务时限内安全重试。"""


class GrizzlySmsResponseError(RuntimeError):
    """Grizzly 已明确返回业务错误，响应内容可用于安全分支判断。"""

    def __init__(self, action: str, response: str) -> None:
        self.action = action
        self.response = response
        super().__init__(f"Grizzly SMS {action} 返回错误：{response}")


class GrizzlyStatusUpdateError(RuntimeError):
    """setStatus 已收到明确响应，但响应没有确认目标状态。"""

    def __init__(self, status: int, expected: str, actual: str) -> None:
        self.status = status
        self.expected = expected
        self.actual = actual
        super().__init__(
            "Grizzly SMS setStatus 未确认目标状态："
            f"status={status} expected={expected} actual={actual[:120]}"
        )


class ActivationLeaseState(str, Enum):
    """激活租约的自动化处置状态。"""

    OPEN = "open"
    CLOSED = "closed"
    MANUAL = "manual"


class CancellationDecision(str, Enum):
    """双取消请求合并后的唯一允许决策。"""

    CONFIRMED = "confirmed"
    RETRY_ALLOWED = "retry_allowed"
    MANUAL = "manual"


@dataclass(frozen=True)
class StatusUpdateAttempt:
    """一次 setStatus 调用的结构化结果。"""

    status: int
    expected_response: str
    response: str | None
    error: str | None
    certain: bool
    confirmed: bool


@dataclass(frozen=True)
class CancellationResult:
    """状态 -1 与 8 两次取消请求的合并结果。"""

    decision: CancellationDecision
    attempts: tuple[StatusUpdateAttempt, StatusUpdateAttempt]
    reason: str


@dataclass(frozen=True)
class SmsCountry:
    """Grizzly 国家代码以及可用于 B 站列表匹配的名称别名。"""

    code: str
    name: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class SmsActivation:
    """一次取号返回的激活 ID 与原始手机号。"""

    activation_id: str
    phone_number: str


@dataclass(frozen=True)
class NationalPhoneNumber:
    """供已选国家输入框使用的电话区号与本地号码。"""

    calling_code: str
    national_number: str


def parse_national_phone_number(
    phone_number: str,
    calling_code_text: str,
) -> NationalPhoneNumber:
    """按 B 站手机号页显示的国际区号截取 Grizzly 完整号码。

    ``calling_code_text`` 必须来自当前页面的 ``country_code_text`` 节点，例如
    ``+66``。Grizzly 的 ``countryCode`` 是服务内部国家 ID，不是国际电话区号；
    因此不能用该字段裁剪号码，也不从号码库猜测页面实际选择的区号。
    """
    value = phone_number.strip()
    digits = value[1:] if value.startswith("+") else value
    if not digits or not digits.isdigit():
        raise RuntimeError("Grizzly SMS 手机号不是完整的国际数字号码")

    code_match = re.fullmatch(r"\+([1-9]\d{0,3})", calling_code_text.strip())
    if code_match is None:
        raise RuntimeError(
            "B 站手机号页的国家区号格式无效："
            f"country_code_text={calling_code_text!r}"
        )
    calling_code = code_match.group(1)
    if not digits.startswith(calling_code):
        raise RuntimeError(
            "Grizzly SMS 手机号与 B 站页面国家区号不一致："
            f"page_calling_code=+{calling_code}"
        )
    national_number = digits[len(calling_code) :]
    if not national_number:
        raise RuntimeError("去除 B 站页面国家区号后手机号为空")
    return NationalPhoneNumber(calling_code, national_number)


class GrizzlySmsClient:
    """按官方 ``handler_api.php`` 协议封装接码操作。"""

    def __init__(
        self,
        api_key: str,
        timeout: float,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        if not api_key.strip():
            raise RuntimeError(
                "未配置 Grizzly SMS API Key：请填写 sms.api_key "
                "或设置 GRIZZLY_SMS_API_KEY"
            )
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Grizzly SMS 请求超时必须是大于 0 的有限数字")
        self.api_key = api_key.strip()
        self.timeout = timeout
        # macOS 独立 Python、嵌入式 Python 等运行时经常没有同步系统钥匙串，显式
        # 使用 certifi CA 包，保证与桌面端主进程访问同一 HTTPS 端点时行为一致。
        self.ssl_context = ssl_context or ssl.create_default_context(
            cafile=certifi.where()
        )

    def _request(
        self,
        action: str,
        *,
        timeout: float | None = None,
        **parameters: str,
    ) -> str:
        """调用 Grizzly API；可按当前业务剩余时间收紧单次请求超时。"""
        request_timeout = self.timeout if timeout is None else min(self.timeout, timeout)
        if not math.isfinite(request_timeout) or request_timeout <= 0:
            raise ValueError("Grizzly SMS 请求超时必须是大于 0 的有限数字")
        query = {"api_key": self.api_key, "action": action, **parameters}
        request = urllib.request.Request(
            f"{GRIZZLY_API_URL}?{urllib.parse.urlencode(query)}",
            headers={
                "Accept": "application/json, text/plain;q=0.9",
                "User-Agent": "VMOS-Edge-Bilibili-Login",
            },
        )
        LOGGER.debug(
            "调用 Grizzly SMS：action=%s timeout=%.3fs parameter_keys=%s",
            action,
            request_timeout,
            sorted(parameters),
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=request_timeout,
                context=self.ssl_context,
            ) as response:
                raw = response.read(1024 * 1024 + 1)
        except urllib.error.HTTPError as exc:
            raise GrizzlySmsRequestError(
                f"Grizzly SMS {action} 返回 HTTP {exc.code}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GrizzlySmsRequestError(
                f"调用 Grizzly SMS {action} 失败：{exc}"
            ) from exc
        if len(raw) > 1024 * 1024:
            raise RuntimeError(f"Grizzly SMS {action} 响应超过 1 MB")
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            raise RuntimeError(f"Grizzly SMS {action} 返回空响应")
        if text.upper().startswith(ERROR_PREFIXES):
            raise GrizzlySmsResponseError(action, text)
        LOGGER.debug("Grizzly SMS 调用成功：action=%s response_length=%d", action, len(text))
        return text

    def get_balance(self) -> str:
        """获取账户余额，返回服务端的十进制文本。"""
        raw = self._request("getBalance")
        prefix = "ACCESS_BALANCE:"
        if not raw.upper().startswith(prefix):
            raise RuntimeError(f"Grizzly SMS getBalance 返回格式无效：{raw[:120]}")
        balance = raw[len(prefix) :].strip()
        try:
            float(balance)
        except ValueError as exc:
            raise RuntimeError("Grizzly SMS getBalance 余额不是数字") from exc
        return balance

    def get_countries(self) -> tuple[SmsCountry, ...]:
        """获取并规范化国家列表，兼容数组和代码映射两种 JSON 结构。"""
        raw = self._request("getCountries")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Grizzly SMS getCountries 未返回合法 JSON") from exc
        if isinstance(parsed, list):
            items = [(None, item) for item in parsed]
        elif isinstance(parsed, dict):
            items = list(parsed.items())
        else:
            items = []
        countries: dict[str, SmsCountry] = {}
        for fallback_code, item in items:
            if not isinstance(item, dict):
                continue
            code = _first_text(item, ("id", "code", "country", "countryCode"))
            code = code or str(fallback_code or "").strip()
            aliases = _unique_texts(
                item,
                (
                    "chn",
                    "zh",
                    "cn",
                    "nameZh",
                    "name_zh",
                    "eng",
                    "en",
                    "name",
                    "countryName",
                    "title",
                    "rus",
                ),
            )
            if code and aliases:
                countries[code] = SmsCountry(code, aliases[0], aliases)
        if not countries:
            raise RuntimeError("Grizzly SMS getCountries 没有返回可用国家")
        return tuple(sorted(countries.values(), key=lambda country: country.name.casefold()))

    def resolve_country(self, country_code: str) -> SmsCountry:
        """使用最新国家列表校验运行面板传入的国家代码。"""
        for country in self.get_countries():
            if country.code == country_code:
                return country
        raise RuntimeError(f"接码国家已不可用：country={country_code}")

    def get_number(self, country_code: str, max_price: float) -> SmsActivation:
        """在服务端原子价格上限内为固定 B 站服务 ``zs`` 获取号码。"""
        if not math.isfinite(max_price) or max_price <= 0:
            raise ValueError("Grizzly SMS 单号最高价格必须是大于 0 的有限数字")
        LOGGER.info(
            "准备调用 Grizzly SMS 取号：service=%s country_code=%s max_price=%.4f",
            SERVICE_CODE,
            country_code,
            max_price,
        )
        raw = self._request(
            "getNumber",
            service=SERVICE_CODE,
            country=country_code,
            maxPrice=format(max_price, ".15g"),
        )
        parts = raw.split(":", 2)
        if len(parts) != 3 or parts[0].upper() != "ACCESS_NUMBER":
            prefix = raw.partition(":")[0][:40]
            raise RuntimeError(
                "Grizzly SMS getNumber 返回格式无效："
                f"response_prefix={prefix!r} response_length={len(raw)}"
            )
        activation_id, phone_number = parts[1].strip(), parts[2].strip()
        if not activation_id or not phone_number or not phone_number.lstrip("+").isdigit():
            raise RuntimeError("Grizzly SMS getNumber 返回的激活 ID 或手机号无效")
        LOGGER.info(
            "Grizzly SMS 取号成功：activation_id=%s phone_suffix=%s",
            activation_id,
            phone_number[-4:],
        )
        return SmsActivation(activation_id, phone_number)

    def get_status(self, activation_id: str, timeout: float | None = None) -> str:
        """获取激活状态，并可限制本次请求的最长等待时间。"""
        return self._request("getStatus", timeout=timeout, id=activation_id)

    def set_status(
        self,
        activation_id: str,
        status: int,
        timeout: float | None = None,
    ) -> str:
        """更新激活状态，并严格匹配该动作唯一允许的确认响应。"""
        expected_responses = {
            -1: "ACCESS_CANCEL",
            1: "ACCESS_READY",
            3: "ACCESS_RETRY_GET",
            6: "ACCESS_ACTIVATION",
            8: "ACCESS_CANCEL",
        }
        expected = expected_responses.get(status)
        if expected is None:
            raise ValueError(f"不支持的 Grizzly SMS 激活状态：{status}")
        LOGGER.debug(
            "准备更新 Grizzly SMS 激活状态：activation_id=%s status=%d "
            "expected_response=%s timeout=%s",
            activation_id,
            status,
            expected,
            timeout if timeout is not None else self.timeout,
        )
        raw = self._request(
            "setStatus",
            timeout=timeout,
            id=activation_id,
            status=str(status),
        )
        LOGGER.debug(
            "Grizzly SMS 激活状态原始响应：activation_id=%s status=%d response=%s",
            activation_id,
            status,
            raw[:120],
        )
        if raw != expected:
            raise GrizzlyStatusUpdateError(status, expected, raw)
        LOGGER.info(
            "Grizzly SMS 激活状态更新成功：activation_id=%s status=%d response=%s",
            activation_id,
            status,
            raw,
        )
        return raw


class ActivationLease:
    """守护单个激活号码，并阻止人工接管后的隐式自动操作。"""

    def __init__(self, client: GrizzlySmsClient, activation: SmsActivation) -> None:
        self.client = client
        self.activation = activation
        self._state = ActivationLeaseState.OPEN
        self._lock = threading.Lock()

    @property
    def closed(self) -> bool:
        """返回激活是否已经确认取消，或已记录不可逆的完成意图。"""
        with self._lock:
            return self._state is ActivationLeaseState.CLOSED

    @property
    def state(self) -> ActivationLeaseState:
        """返回当前租约状态，供工作流区分已关闭与人工接管。"""
        with self._lock:
            return self._state

    def ready(self) -> None:
        """通知服务当前号码已经触发短信发送。"""
        self.client.set_status(self.activation.activation_id, 1)

    def retry(self) -> None:
        """通知服务在同一号码等待下一条短信。"""
        self.client.set_status(self.activation.activation_id, 3)

    def finish(self, reason: str = "已收到短信验证码") -> None:
        """收到验证码后完成激活；完成请求不确定时也绝不回退为取消。

        Grizzly 已返回验证码时，该号码已经可能计费。先记录终结意图再请求状态 6，
        可避免响应超时后 ``__exit__`` 又发送相反的状态 8。
        """
        with self._lock:
            if self._state is not ActivationLeaseState.OPEN:
                return
            self._state = ActivationLeaseState.CLOSED
            LOGGER.info(
                "Grizzly SMS 激活终结决策：activation_id=%s action=finish "
                "status=6 reason=%s",
                self.activation.activation_id,
                reason,
            )
        self.client.set_status(self.activation.activation_id, 6)

    def mark_cancelled(self, reason: str) -> None:
        """记录 getStatus 已明确表明激活关闭，不再发送取消请求。"""
        with self._lock:
            if self._state is not ActivationLeaseState.OPEN:
                return
            self._state = ActivationLeaseState.CLOSED
        LOGGER.info(
            "Grizzly SMS 激活终结决策：activation_id=%s action=mark_cancelled "
            "reason=%s",
            self.activation.activation_id,
            reason,
        )

    def handoff_manual(self, reason: str) -> None:
        """将仍未确认关闭的激活交由用户处理，禁止退出时隐式取消。"""
        with self._lock:
            if self._state is not ActivationLeaseState.OPEN:
                return
            self._state = ActivationLeaseState.MANUAL
        LOGGER.error(
            "Grizzly SMS 激活转人工处理：activation_id=%s reason=%s",
            self.activation.activation_id,
            reason,
        )

    def _attempt_status(self, status: int) -> StatusUpdateAttempt:
        """执行一次状态变更并保留明确响应与传输不确定性的差异。"""
        expected = "ACCESS_CANCEL" if status in {-1, 8} else ""
        try:
            response = self.client.set_status(self.activation.activation_id, status)
        except GrizzlySmsRequestError as exc:
            return StatusUpdateAttempt(status, expected, None, str(exc), False, False)
        except GrizzlySmsResponseError as exc:
            return StatusUpdateAttempt(
                status,
                expected,
                exc.response,
                str(exc),
                True,
                False,
            )
        except GrizzlyStatusUpdateError as exc:
            return StatusUpdateAttempt(
                status,
                expected,
                exc.actual,
                str(exc),
                True,
                False,
            )
        except (RuntimeError, OSError) as exc:
            return StatusUpdateAttempt(status, expected, None, str(exc), False, False)
        confirmed = response == expected
        return StatusUpdateAttempt(
            status,
            expected,
            response,
            None if confirmed else f"unexpected_response={response[:120]}",
            True,
            confirmed,
        )

    def cancel_both(self, reason: str) -> CancellationResult:
        """依次调用 -1 与 8，并在两次完成后合并取消结果。"""
        with self._lock:
            if self._state is not ActivationLeaseState.OPEN:
                raise RuntimeError(
                    f"当前激活租约状态不允许取消：state={self._state.value}"
                )
        LOGGER.warning(
            "Grizzly SMS 激活终结决策：activation_id=%s action=cancel_both "
            "statuses=(-1,8) reason=%s",
            self.activation.activation_id,
            reason,
        )
        attempts = (self._attempt_status(-1), self._attempt_status(8))
        LOGGER.info(
            "Grizzly SMS 双取消结果：activation_id=%s attempts=%s",
            self.activation.activation_id,
            [
                {
                    "status": attempt.status,
                    "response": attempt.response,
                    "certain": attempt.certain,
                    "confirmed": attempt.confirmed,
                    "error": attempt.error,
                }
                for attempt in attempts
            ],
        )
        if any(attempt.confirmed for attempt in attempts):
            with self._lock:
                self._state = ActivationLeaseState.CLOSED
            return CancellationResult(
                CancellationDecision.CONFIRMED,
                attempts,
                "至少一个取消请求精确返回 ACCESS_CANCEL",
            )

        explicit_responses = {
            (attempt.response or "").upper() for attempt in attempts
        }
        retry_allowed = (
            all(attempt.certain for attempt in attempts)
            and explicit_responses == {"EARLY_CANCEL_DENIED"}
        )
        if retry_allowed:
            return CancellationResult(
                CancellationDecision.RETRY_ALLOWED,
                attempts,
                "两个取消请求均有明确未生效响应，且激活仍处于提前取消限制",
            )
        return CancellationResult(
            CancellationDecision.MANUAL,
            attempts,
            "取消未确认且无法证明当前激活仍可安全重发",
        )

    def cancel(self, reason: str = "激活租约未完成") -> None:
        """执行双取消；只有合并结果确认成功才视为租约关闭。"""
        if self.state is not ActivationLeaseState.OPEN:
            return
        result = self.cancel_both(reason)
        if result.decision is not CancellationDecision.CONFIRMED:
            raise RuntimeError(
                "Grizzly SMS 双取消未确认成功："
                f"decision={result.decision.value} reason={result.reason}"
            )

    def __enter__(self) -> "ActivationLease":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if exc is not None and getattr(exc, "manual_handoff", False):
            self.handoff_manual(str(exc))
            return
        if self.state is not ActivationLeaseState.OPEN:
            return
        if exc_type is None:
            reason = "激活租约退出时未显式完成"
        else:
            reason = f"{exc_type.__name__}: {exc}"[:500]
        try:
            self.cancel(reason)
        except Exception as cancel_error:
            LOGGER.error(
                "取消 Grizzly SMS 激活失败：activation_id=%s reason=%s error=%s",
                self.activation.activation_id,
                reason,
                cancel_error,
            )


def _first_text(value: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        item = value.get(key)
        if isinstance(item, (str, int)) and str(item).strip():
            return str(item).strip()
    return ""


def _unique_texts(value: dict[str, Any], keys: tuple[str, ...]) -> tuple[str, ...]:
    result: list[str] = []
    for key in keys:
        item = value.get(key)
        if isinstance(item, (str, int)):
            text = str(item).strip()
            if text and text not in result:
                result.append(text)
    return tuple(result)

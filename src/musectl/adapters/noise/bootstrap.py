"""Standard-library HTTPS bootstrap preceding the Hatch WebSocket connection."""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import re
import urllib.error
import urllib.request
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import IO, Any, Protocol
from urllib.parse import urlsplit

from musectl.adapters.noise.mapping import (
    Effect,
    FailureKind,
    Stage,
    problem_for_failure,
)
from musectl.adapters.noise.secret import Secret
from musectl.domain.problem import (
    NotSent,
    network,
    not_logged_in,
    protocol_changed,
    rate_limited,
)

DEFAULT_ORIGIN = "https://muse.ai"
_GATEWAY_SUFFIX = ".metaaivm.com"
AUTH_CHECK_PATH = "/api/auth/check"
_VM_WAKE_PATH = "/api/hatch/vm/wake"
_ADMISSION_PATH = "/api/hatch/token"
_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/134.0.0.0 Safari/537.36"
)

_PAGE_KEYS = ("gatewayUrl", "vmName", "authToken", "viewerLocale", "notaryToken")
_REQUIRED_PAGE_KEYS = ("gatewayUrl", "vmName", "authToken")
_KEY_ALT = "|".join(_PAGE_KEYS)
_PLAIN_FIELD = re.compile(
    rf'(?<!\\)"(?P<key>{_KEY_ALT})"\s*:\s*"(?P<val>(?:[^"\\]|\\.)*)"'
)
_ESCAPED_FIELD = re.compile(
    rf'\\"(?P<key>{_KEY_ALT})\\"\s*:\s*\\"(?P<val>(?:\\\\\\"|\\[^"]|[^\\"])*)\\"'
)


@dataclass(frozen=True, repr=False)
class HatchBootstrap:
    """Bootstrap outputs required to open the Hatch WebSocket connection."""

    vm_name: Secret
    gateway_url: Secret
    admission: Secret
    notary: Secret | None
    locale: str
    account_key: str

    def socket_params(self) -> dict[str, Secret | str]:
        """Build query parameters for ``HatchConnection.open``."""
        params: dict[str, Secret | str] = {
            "vm_id": self.vm_name,
            "auth_token": self.admission,
        }
        if self.notary is not None:
            params["notary_token"] = self.notary
        return params

    def __repr__(self) -> str:
        return "HatchBootstrap(****)"

    def __format__(self, spec: str) -> str:
        return format(repr(self), spec)


class BootstrapHttp(Protocol):
    """HTTP transport interface used by ``bootstrap``."""

    async def get_page(self) -> tuple[int, str]: ...

    async def post_json(
        self, path: str, body: Mapping[str, object]
    ) -> tuple[int, object | None]: ...


def _unescape(raw: str, *, escaped: bool) -> str:
    try:
        value = json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        value = raw
    if escaped:
        return value.replace(r"\/", "/").replace(r"\"", '"')
    return value


def parse_bootstrap_page(html: str) -> dict[str, str]:
    """Extract embedded bootstrap fields from the Muse landing page HTML."""
    found: dict[str, str] = {}
    for pattern, escaped in ((_PLAIN_FIELD, False), (_ESCAPED_FIELD, True)):
        for match in pattern.finditer(html):
            key = match.group("key")
            if key not in found:
                found[key] = _unescape(match.group("val"), escaped=escaped)
    return found


def _check_status(status: int, route: str) -> None:
    if status == 200:
        return
    detail = f"HTTP status {status} from Muse at {route}"
    if status in (401, 403):
        raise not_logged_in.not_sent(detail)
    if status == 429:
        raise rate_limited.not_sent(detail)
    if status >= 500:
        raise network.not_sent(detail)
    raise protocol_changed.not_sent(detail)


def _validate_gateway_url(url: str) -> None:
    if any(ch.isspace() or ord(ch) < 0x20 for ch in url):
        raise problem_for_failure(
            FailureKind.LAYOUT_CHANGED, Stage.BEFORE_DISPATCH, Effect.READ, "/"
        )
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (
        parsed.scheme != "wss"
        or not host
        or host.startswith(".")
        or ".." in host
        or not host.endswith(_GATEWAY_SUFFIX)
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise problem_for_failure(
            FailureKind.LAYOUT_CHANGED, Stage.BEFORE_DISPATCH, Effect.READ, "/"
        )


def _require_json_object(payload: object | None, route: str) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise problem_for_failure(
            FailureKind.MALFORMED, Stage.BEFORE_DISPATCH, Effect.READ, route
        )
    return payload


async def _auth_check(http: BootstrapHttp) -> dict[str, object]:
    """Only an explicit positive result authenticates a set of cookies."""
    check_status, check_raw = await http.post_json(AUTH_CHECK_PATH, {})
    _check_status(check_status, AUTH_CHECK_PATH)
    check = _require_json_object(check_raw, AUTH_CHECK_PATH)
    ok = check.get("ok")
    if not isinstance(ok, bool):
        raise problem_for_failure(
            FailureKind.MALFORMED, Stage.BEFORE_DISPATCH, Effect.READ, AUTH_CHECK_PATH
        )
    if not ok:
        raise problem_for_failure(
            FailureKind.AUTH_REJECTED,
            Stage.BEFORE_DISPATCH,
            Effect.READ,
            AUTH_CHECK_PATH,
        )

    return check


async def bootstrap(http: BootstrapHttp) -> HatchBootstrap:
    """Run the four pre-dispatch HTTPS bootstrap steps (B1 through B4)."""
    page_status, html = await http.get_page()
    _check_status(page_status, "/")
    fields = parse_bootstrap_page(html)
    check = await _auth_check(http)

    if any(not fields.get(key) for key in _REQUIRED_PAGE_KEYS):
        raise problem_for_failure(
            FailureKind.LAYOUT_CHANGED, Stage.BEFORE_DISPATCH, Effect.READ, "/"
        )

    gateway_url = fields["gatewayUrl"]
    vm_name = fields["vmName"]
    _validate_gateway_url(gateway_url)

    viewer_id = check.get("viewer_id")
    if not isinstance(viewer_id, str) or not viewer_id:
        raise problem_for_failure(
            FailureKind.MALFORMED, Stage.BEFORE_DISPATCH, Effect.READ, AUTH_CHECK_PATH
        )
    account_key = hashlib.sha256(viewer_id.encode("utf-8")).hexdigest()

    wake_body: dict[str, object] = {
        "vm_id": vm_name,
        "retry_count": 0,
        "connect_attempt_id": str(uuid.uuid4()),
        "open_id": str(uuid.uuid4()),
        "away_ms": 0,
        "wake_trigger": "mount",
    }
    wake_status, wake_raw = await http.post_json(_VM_WAKE_PATH, wake_body)
    _check_status(wake_status, _VM_WAKE_PATH)
    _require_json_object(wake_raw, _VM_WAKE_PATH)

    token_body: dict[str, object] = {
        "vmAddress": gateway_url,
        "vmName": vm_name,
    }
    token_status, token_raw = await http.post_json(_ADMISSION_PATH, token_body)
    _check_status(token_status, _ADMISSION_PATH)
    token_payload = _require_json_object(token_raw, _ADMISSION_PATH)

    admission = token_payload.get("token")
    if not isinstance(admission, str) or not admission:
        raise problem_for_failure(
            FailureKind.MALFORMED,
            Stage.BEFORE_DISPATCH,
            Effect.READ,
            _ADMISSION_PATH,
        )

    raw_notary = token_payload.get("notary_token")
    if raw_notary is not None and not isinstance(raw_notary, str):
        raise problem_for_failure(
            FailureKind.MALFORMED,
            Stage.BEFORE_DISPATCH,
            Effect.READ,
            _ADMISSION_PATH,
        )
    notary_value = raw_notary or fields.get("notaryToken") or None
    locale = fields.get("viewerLocale") or "en-US"

    return HatchBootstrap(
        vm_name=Secret(vm_name),
        gateway_url=Secret(gateway_url),
        admission=Secret(admission),
        notary=Secret(notary_value) if notary_value else None,
        locale=locale,
        account_key=account_key,
    )


def _effective_port(scheme: str, port: int | None) -> int:
    if port is not None:
        return port
    return 443 if scheme == "https" else 80


class _RedirectRefusedError(OSError):
    """Raised when a redirect leaves the configured origin."""


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only within the exact configured scheme, host and port."""

    def __init__(self, scheme: str, host: str, port: int | None) -> None:
        self._scheme = scheme
        self._host = host
        self._port = _effective_port(scheme, port)

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        target = urlsplit(newurl)
        target_scheme = target.scheme.lower()
        target_host = (target.hostname or "").lower()
        target_port = _effective_port(target_scheme, target.port)
        if (
            target_scheme != self._scheme
            or target_host != self._host
            or target_port != self._port
        ):
            raise _RedirectRefusedError("redirect outside origin refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Opener(Protocol):
    """Minimal subset of ``urllib.request.OpenerDirector`` used by ``UrllibBootstrap``."""

    def open(
        self,
        fullurl: urllib.request.Request,
        data: bytes | None = None,
        timeout: float = ...,
    ) -> Any: ...


class UrllibBootstrap:
    """Standard-library ``urllib.request`` transport for ``bootstrap``."""

    def __init__(
        self,
        cookies: str,
        *,
        locale: str = "en-US",
        timeout_s: float = 20.0,
        opener: _Opener | None = None,
        origin: str = DEFAULT_ORIGIN,
    ) -> None:
        parsed = urlsplit(origin)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        if scheme not in ("http", "https") or not host:
            raise ValueError("origin must be an http or https URL")
        self._origin = origin.rstrip("/")
        self._cookies = Secret(cookies)
        self._locale = locale
        self._timeout_s = timeout_s
        self._opener = (
            opener
            if opener is not None
            else urllib.request.build_opener(
                _SameOriginRedirectHandler(scheme, host, parsed.port)
            )
        )

    def __repr__(self) -> str:
        return "UrllibBootstrap(****)"

    async def get_page(self) -> tuple[int, str]:
        return await asyncio.to_thread(self._get_page_sync)

    async def post_json(
        self, path: str, body: Mapping[str, object]
    ) -> tuple[int, object | None]:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("path must be a relative path starting with '/'")
        return await asyncio.to_thread(self._post_json_sync, path, body)

    def _require_cookies(self, route: str) -> str:
        raw = self._cookies.reveal()
        if not raw.strip():
            raise problem_for_failure(
                FailureKind.NO_SESSION, Stage.BEFORE_DISPATCH, Effect.READ, route
            )
        return raw

    def _open(self, request: urllib.request.Request, route: str) -> tuple[int, bytes]:
        try:
            with self._opener.open(request, timeout=self._timeout_s) as response:
                status = getattr(response, "status", response.getcode())
                return int(status), response.read(_MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as err:
            with err:
                return int(err.code), err.read(_MAX_RESPONSE_BYTES)
        except TimeoutError:
            raise problem_for_failure(
                FailureKind.TIMEOUT, Stage.BEFORE_DISPATCH, Effect.READ, route
            ) from None
        except urllib.error.URLError as err:
            kind = (
                FailureKind.TIMEOUT
                if isinstance(err.reason, TimeoutError)
                else FailureKind.UNREACHABLE
            )
            raise problem_for_failure(
                kind, Stage.BEFORE_DISPATCH, Effect.READ, route
            ) from None
        except (http.client.HTTPException, OSError):
            raise problem_for_failure(
                FailureKind.UNREACHABLE, Stage.BEFORE_DISPATCH, Effect.READ, route
            ) from None

    def _build_request(
        self,
        path: str,
        *,
        method: str,
        headers: dict[str, str],
        data: bytes | None = None,
    ) -> urllib.request.Request:
        # __init__ restricts self._origin to http/https; path starts with a single '/'.
        return urllib.request.Request(  # noqa: S310
            f"{self._origin}{path}",
            data=data,
            headers=headers,
            method=method,
        )

    def _get_page_sync(self) -> tuple[int, str]:
        cookies = self._require_cookies("/")
        request = self._build_request(
            "/",
            method="GET",
            headers={
                "Cookie": cookies,
                "User-Agent": _USER_AGENT,
                "Accept-Language": self._locale,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        status, data = self._open(request, "/")
        return status, data.decode("utf-8", errors="replace")

    def _post_json_sync(
        self, path: str, body: Mapping[str, object]
    ) -> tuple[int, object | None]:
        route = path.split("?", 1)[0]
        cookies = self._require_cookies(route)
        payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
        request = self._build_request(
            path,
            method="POST",
            data=payload,
            headers={
                "Cookie": cookies,
                "Content-Type": "application/json",
                "Origin": self._origin,
                "Referer": f"{self._origin}/",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
                "User-Agent": _USER_AGENT,
                "Accept-Language": self._locale,
                "Accept": "application/json",
            },
        )
        status, data = self._open(request, route)
        try:
            return status, json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return status, None


async def authenticated(cookies: str, origin: str, timeout_s: float) -> bool:
    """Validate sign-in over HTTPS without waking a VM or opening a socket to Hatch."""
    try:
        await _auth_check(UrllibBootstrap(cookies, origin=origin, timeout_s=timeout_s))
    except NotSent as exc:
        if exc.problem.status == 401:
            return False
        raise
    return True

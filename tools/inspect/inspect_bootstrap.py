"""Read-only probe: can the Hatch bootstrap run over plain Python HTTPS?

    uv run python tools/inspect/inspect_bootstrap.py --out bootstrap.json

Uses the saved session's muse.ai cookies with ``urllib`` only (no browser TLS
stack): loads ``/``, checks the session, wakes the VM and asks for an admission
token, as the page does on every load. Records HTTP status, the final path and
key names with value types. Tokens and ids stay in memory and are never written.
Never calls a quota-spending or mutating route.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from http.client import HTTPResponse
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from inspect_traffic import BOOTSTRAP_KEYS, bootstrap_keys, shape

from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home

ORIGIN = "https://muse.ai"
AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)


def _is_muse(domain: str) -> bool:
    host = domain.lstrip(".")
    return host == "muse.ai" or host.endswith(".muse.ai")


def cookie_header(state_path: Path) -> str:
    state = json.loads(state_path.read_text(encoding="utf-8"))
    pairs = [
        f"{c['name']}={c['value']}"
        for c in state.get("cookies", [])
        if _is_muse(str(c.get("domain", "")))
    ]
    return "; ".join(pairs)


def _send(
    path: str, cookies: str, body: dict[str, Any] | None = None
) -> tuple[int, str, bytes]:
    headers = {"Cookie": cookies, "User-Agent": AGENT, "Accept-Language": "en-US"}
    data = None
    if body is not None:
        data = json.dumps(body, separators=(",", ":")).encode()
        headers |= {
            "Content-Type": "application/json",
            "Origin": ORIGIN,
            "Referer": ORIGIN + "/",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        }
    request = Request(ORIGIN + path, data=data, headers=headers)  # noqa: S310 - fixed https origin
    try:
        response: HTTPResponse = urlopen(request, timeout=20)  # noqa: S310
        return response.status, urlsplit(response.geturl()).path, response.read()
    except HTTPError as error:
        return error.code, path, error.read()


def _json_shape(raw: bytes) -> Any:
    try:
        return shape(json.loads(raw))
    except ValueError:
        return {"not_json": True, "looks_like_challenge": b"challenge" in raw.lower()}


def _field(html: str, key: str) -> str | None:
    """The value of one bootstrap key, held in memory only."""
    found = re.search(rf'\\?"{key}\\?"\s*:\s*\\?"((?:[^"\\]|\\.)*?)\\?"', html)
    if not found:
        return None
    return json.loads(f'"{found.group(1)}"').replace("\\/", "/")


def run(state_path: Path) -> dict[str, Any]:
    cookies = cookie_header(state_path)
    out: dict[str, Any] = {"cookie_count": cookies.count("=")}
    try:
        status, final, raw = _send("/", cookies)
    except URLError as error:
        return out | {"B1": {"error": type(error).__name__}}
    html = raw.decode("utf-8", "replace")
    out["B1"] = {"status": status, "final_path": final, "keys": bootstrap_keys(html)}
    values = {k: _field(html, k) for k in BOOTSTRAP_KEYS}
    out["B1"]["parsed"] = {k: v is not None for k, v in values.items()}

    status, _, raw = _send("/api/auth/check", cookies, {})
    out["B2"] = {"status": status, "response": _json_shape(raw)}

    vm, gateway = values.get("vmName"), values.get("gatewayUrl")
    if not (vm and gateway):
        out["B3"] = out["B4"] = "skipped: bootstrap fields missing"
        return out
    wake = {"vm_id": vm, "retry_count": 0, "connect_attempt_id": str(uuid.uuid4())}
    status, _, raw = _send("/api/hatch/vm/wake", cookies, wake)
    out["B3"] = {"status": status, "response": _json_shape(raw)}
    status, _, raw = _send(
        "/api/hatch/token", cookies, {"vmAddress": gateway, "vmName": vm}
    )
    out["B4"] = {"status": status, "response": _json_shape(raw)}
    host = urlsplit(gateway).hostname or ""
    out["gateway"] = {
        "scheme": urlsplit(gateway).scheme,
        "metaaivm_host": host == "metaaivm.com" or host.endswith(".metaaivm.com"),
    }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    store = SessionStore(profile_home())
    if not store.exists():
        print("no saved session: run `musectl auth login` first", file=sys.stderr)
        return 1
    found = run(store.state_path)
    args.out.write_text(json.dumps(found, indent=2, sort_keys=True), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

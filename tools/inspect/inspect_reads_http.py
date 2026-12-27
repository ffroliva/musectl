"""Read-only probe: can the usage figures be read without a browser?

    uv run python tools/inspect/inspect_reads_http.py --out reads_http.json

Spends no quota. Opens the signed-in page and Settings, as ``musectl credits``
does, and never types into the composer. It then loads ``/`` and its script
chunks over plain HTTPS and replays only the request that Settings itself made,
5 seconds apart, stopping at the first status other than 200. Ids, header
values, cookies, bodies and figures stay in memory: the report holds statuses,
masked paths, field names, key types, booleans and timings.
"""

from __future__ import annotations

import argparse
import asyncio
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).parent))

from inspect_traffic import body_shape, template
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Response, async_playwright

from musectl.adapters.browser.navigation import MUSE_URL
from musectl.adapters.noise.bootstrap import _USER_AGENT, _SameOriginRedirectHandler
from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home
from musectl.domain.usage import Usage, parse_usage

PAUSE_S = 5.0
TIMEOUT_S = 60.0
_REPLAYED = (
    "accept",
    "content-type",
    "next-action",
    "next-router-state-tree",
    "x-deployment-id",
)

# (status, body, seconds) for one request.
Reply = tuple[int, bytes, float]


def action_name(chunk: str, action_id: str) -> str | None:
    """The function name Next.js writes after the id in ``createServerReference``."""
    found = re.search(
        rf'"{re.escape(action_id)}"(?:,(?:void 0|[\w$.]+))*,"([A-Za-z_$][\w$]*)"\)',
        chunk,
    )
    return found[1] if found else None


_SCRIPT = r'<script[^>]+src="([^"]+)"'


def script_urls(html: str, page: str) -> list[str]:
    """The scripts ``html`` names on the page's own origin."""
    origin = urlsplit(page)[:2]
    urls = (urljoin(page, src) for src in re.findall(_SCRIPT, html))
    return [url for url in urls if urlsplit(url)[:2] == origin]


def deployment_id(html: str) -> str | None:
    found = re.search(r'(?:data-dpl-id="|[?&]dpl=)([\w-]+)', html)
    return found[1] if found else None


def differences(browser: Usage, replayed: Usage) -> list[str]:
    """The names of the fields that differ, never their values."""
    other = asdict(replayed)
    return [name for name, value in asdict(browser).items() if other[name] != value]


def replay(
    variants: Iterable[tuple[str, dict[str, str], str]],
    send: Callable[[dict[str, str], str], Reply],
    browser: Usage,
    pause: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Send each (name, headers, cookies) in turn; stop at the first non-200."""
    results: list[dict[str, Any]] = []
    for name, headers, cookies in variants:
        pause(PAUSE_S)
        status, body, seconds = send(headers, cookies)
        result: dict[str, Any] = {
            "variant": name,
            "status": status,
            "seconds": round(seconds, 2),
        }
        results.append(result)
        try:
            usage = parse_usage(body.decode("utf-8", errors="replace"))
        except Exception as error:  # noqa: BLE001 - a probe records, never stops
            result["usage"] = type(error).__name__
        else:
            result["usage"] = "parsed"
            result["differs"] = differences(browser, usage)
        if status != 200:
            break
    return results


def leaks(report: str, secrets: Mapping[str, str]) -> list[str]:
    """The names of the secrets that reached the report, plain or JSON-escaped."""
    return [
        name
        for name, secret in secrets.items()
        if len(secret) > 5 and json.dumps(secret)[1:-1] in report
    ]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirected POST would be sent on as a GET and read as a 200."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def request(url: str, headers: dict[str, str], data: bytes | None = None) -> Reply:
    """One request; only a GET follows redirects, and only within muse.ai.

    Status 0 means no answer: a network error or a refused redirect.
    """
    opener = urllib.request.build_opener(
        _SameOriginRedirectHandler("https", "muse.ai", None)
        if data is None
        else _NoRedirect()
    )
    query = urllib.request.Request(  # noqa: S310 - every URL is on MUSE_URL
        url, data=data, headers={"User-Agent": _USER_AGENT, **headers}
    )
    started = time.perf_counter()
    try:
        with opener.open(query, timeout=TIMEOUT_S) as response:
            status, body = response.status, response.read(8_000_000)
    except urllib.error.HTTPError as error:
        status, body = error.code, b""
    except (OSError, http.client.HTTPException):
        status, body = 0, b""
    return status, body, time.perf_counter() - started


async def browse(state: Path) -> dict[str, Any]:
    """Open Settings as ``credits`` does and keep what it asked for."""
    found: asyncio.Future[tuple[dict[str, str], str, str, Usage]] = (
        asyncio.get_running_loop().create_future()
    )
    requests: list[dict[str, Any]] = []
    scripts: dict[str, str] = {}

    async def on_response(response: Response) -> None:
        kind = (response.headers.get("content-type") or "").split(";")[0]
        entry: dict[str, Any] = {
            "method": response.request.method,
            "path": template(response.url)[0],
            "status": response.status,
            "type": kind,
        }
        if urlsplit(response.url)[:2] == urlsplit(MUSE_URL)[:2]:
            requests.append(entry)  # before the body: a redirect has none
        try:
            body = await response.body()
            headers = await response.request.all_headers()
        except PlaywrightError:  # a redirect has no body, and the page may close
            return
        if "json" in kind:
            entry["shape"] = body_shape(body)
        if "javascript" in kind:
            scripts[response.url] = body.decode("utf-8", errors="replace")
        elif (
            kind == "text/x-component"
            and response.request.method == "POST"
            and "next-action" in headers
            and urlsplit(response.url)[:2] == urlsplit(MUSE_URL)[:2]
        ):
            with suppress(Exception):  # another action's reply, not the usage one
                usage = parse_usage(body.decode("utf-8", errors="replace"))
                # setting a future twice raises; the first answer wins
                found.done() or found.set_result(
                    (headers, response.request.post_data or "", response.url, usage)
                )

    started = time.perf_counter()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=str(state))
        page = await context.new_page()
        page.on("response", on_response)
        await page.goto(MUSE_URL, wait_until="load", timeout=TIMEOUT_S * 1000)
        await page.locator('button[data-pel-click="settings_menu_open_click"]').click()
        await page.locator(
            '[role="menuitem"][data-pel-click="settings_nav_click"]'
        ).click()
        headers, sent, url, usage = await asyncio.wait_for(found, TIMEOUT_S)
        seconds = time.perf_counter() - started
        await browser.close()
    return {
        "headers": {k: v for k, v in headers.items() if k in _REPLAYED},
        "body": sent,
        "url": url,
        "usage": usage,
        "seconds": seconds,
        "requests": requests,
        "scripts": scripts,
    }


def inspect(
    seen: dict[str, Any], cookies: str
) -> tuple[dict[str, Any], dict[str, str]]:
    """The plain-HTTPS half. Returns the report and what it must not contain."""
    headers: dict[str, str] = seen["headers"]
    action = headers["next-action"]
    usage: Usage = seen["usage"]
    carriers = [url for url, text in seen["scripts"].items() if action in text]
    names = [action_name(seen["scripts"][url], action) for url in carriers]
    status, body, page_seconds = request(MUSE_URL + "/", {"Cookie": cookies})
    html = body.decode("utf-8", errors="replace")
    listed = script_urls(html, MUSE_URL + "/")
    in_listed, read, failed = False, 0, None
    for url in listed if status == 200 else []:
        chunk_status, chunk, _ = request(url, {})  # public files: no cookies
        read += 1
        if chunk_status != 200:
            failed = chunk_status
            break
        if action.encode() in chunk:
            in_listed = True
            break
    searched_all = status == 200 and failed is None
    deployment = deployment_id(html)
    report: dict[str, Any] = {
        "date": date.today().isoformat(),
        "browser": {
            "seconds": round(seen["seconds"], 2),
            "usage_fields": {k: type(v).__name__ for k, v in asdict(usage).items()},
            "replayed_headers": sorted(headers),
            "requests": seen["requests"],
        },
        "action": {
            "in_a_loaded_script": bool(carriers),
            "script_is_listed_by_the_page": any(url in listed for url in carriers),
            "function_name": next((name for name in names if name), None),
        },
        "no_browser": {
            "page_status": status,
            "page_seconds": round(page_seconds, 2),
            "action_in_the_page": action in html,
            "scripts_listed": len(listed),
            "scripts_elsewhere": len(re.findall(_SCRIPT, html)) - len(listed),
            "scripts_read": read,
            "script_status_other_than_200": failed,
            # null: the search stopped before it could say no
            "action_in_a_listed_script": in_listed or (False if searched_all else None),
            "deployment_id_in_page": deployment is not None,
            "deployment_id_matches": deployment is not None
            and deployment == headers.get("x-deployment-id"),
        },
        "replays": [],
    }
    base = {**headers, "Origin": MUSE_URL}
    variants = [
        ("as_sent", base, cookies),
        (
            "without_router_state",
            {k: v for k, v in base.items() if k != "next-router-state-tree"},
            cookies,
        ),
    ]
    if deployment and deployment != headers.get("x-deployment-id"):
        variants.append(
            ("deployment_from_page", {**base, "x-deployment-id": deployment}, cookies)
        )
    variants.append(("without_cookies", base, ""))

    def send(sent: dict[str, str], cookie: str) -> Reply:
        extra = {"Cookie": cookie} if cookie else {}
        return request(seen["url"], {**sent, **extra}, seen["body"].encode())

    if searched_all:  # after any other status, send nothing more
        report["replays"] = replay(variants, send, usage)
    secrets = {
        "action id": action,
        "deployment id": deployment or "",
        "sent deployment id": headers.get("x-deployment-id", ""),
        "router state": headers.get("next-router-state-tree", ""),
        "top-up label": usage.topup_label or "",
    }
    for part in cookies.split(";"):
        name, _, value = part.strip().partition("=")
        if len(value) >= 16:  # a short value is a preference, not a session
            secrets[f"cookie {name}"] = value
    return report, secrets


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    store = SessionStore(profile_home())
    if not store.exists():
        print("no saved session: run `musectl auth login` first", file=sys.stderr)
        return 1
    try:
        seen = asyncio.run(browse(store.state_path))
    except (PlaywrightError, TimeoutError) as error:
        print(
            f"Settings showed no usage reply ({type(error).__name__}): "
            "nothing was written",
            file=sys.stderr,
        )
        return 1
    report, secrets = inspect(seen, store.cookie_header("muse.ai"))
    text = json.dumps(report, indent=2, sort_keys=True)
    if leaks(text, secrets):
        print("a secret reached the report: nothing was written", file=sys.stderr)
        return 1
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

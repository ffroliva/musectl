"""Drives the logged-in muse.ai web app in a headless browser."""

from __future__ import annotations

from musectl.adapters.browser.settings import AccountPages
from musectl.adapters.browser.turn import Turns
from musectl.adapters.session_store import SESSION_DOMAINS
from musectl.domain.media import Generated, Turn


class PlaywrightGateway(AccountPages, Turns):
    """``MuseGateway`` over Playwright."""

    # Class attributes so tests can shorten them.
    load_timeout_s = 20.0  # page, composer, history, Settings
    # Muse showed the controls of a Settings section up to 7 s after its heading (OKF-012).
    section_timeout_s = 10.0
    sections_timeout_s = 30.0  # all sections of Settings together
    accept_timeout_s = 30.0  # until our user row shows
    quiet_s = 30.0  # audio: a text-only reply unchanged this long is final
    media_quiet_s = 180.0  # image and video: Muse may still be rendering
    reply_quiet_s = 3.0  # chat send: an idle reply unchanged this long is final
    poll_s = 0.5
    capture_timeout_s = 10.0  # audio: Play loads the file
    view_timeout_s = 60.0  # image and video: the viewer shows the file
    upload_timeout_s = 120.0  # attachments: until Send is enabled
    headless = False  # login only: the user signs in in a visible window
    session_domains = SESSION_DOMAINS  # login saves only these sites' data

    async def generate(self, turn: Turn) -> Generated:
        # Looked up here, so that a turn can read the quota without importing Settings.
        return await self._generate(turn, self._settings_payload)

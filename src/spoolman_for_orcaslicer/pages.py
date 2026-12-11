"""The Spoolman tab and the settings window."""

from __future__ import annotations

from html import escape

from .assets import asset
from .spoolman import redact_url

ICON_SVG = asset("tab-icon.svg")


def spoolman_tab_html(url: str) -> str:
    """Spoolman's own web UI, full size; a hint while no address is set.

    A user:password in the address stays out of the page: web views block a frame whose URL carries
    them (Chromium/WebView2 does), and the page source would show them. The tab loads the bare address
    and says so; Spoolman's server asks for the login itself."""
    shown = redact_url(url)
    note = (
        "<p class='note'>Your Spoolman address has a user name and password, which OrcaSlicer's tab "
        "can't pass on. Sign in if it asks, or open Spoolman in your browser.</p>"
        if shown != url
        else ""
    )
    body = (
        f'{note}<iframe src="{escape(shown, quote=True)}" allow="clipboard-write"></iframe>'
        if url
        else "<p>Set your Spoolman address in Spoolman Settings (Space, then type Spoolman), "
        "then come back to this tab.</p>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "html,body{margin:0;height:100%;background:#1c1c1f}"
        "body{display:flex;flex-direction:column}"
        "iframe{border:0;width:100%;flex:1;display:block}"
        "p{color:#a0a4ab;font:14px/1.5 system-ui,sans-serif;padding:24px;margin:0}"
        "p.note{padding:8px 16px;font-size:13px}"
        f"</style></head><body>{body}</body></html>"
    )


SETTINGS_HTML = asset("settings.html")
ICON_INLINE = asset("icon.svg")

LIVE_NOTE = (
    "Loading changes without a restart needs an OrcaSlicer 2.6 nightly build. On this version, "
    "restart OrcaSlicer after a sync that changes presets."
)

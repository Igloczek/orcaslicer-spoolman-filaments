"""The Spoolman tab and the settings window."""

from __future__ import annotations

from html import escape

from .assets import asset

ICON_SVG = asset("tab-icon.svg")


def spoolman_tab_html(url: str) -> str:
    """Spoolman's own web UI, full size; a hint while no address is set."""
    body = (
        f'<iframe src="{escape(url, quote=True)}" allow="clipboard-write"></iframe>'
        if url
        else "<p>Set your Spoolman address in Spoolman Settings (Space, then type Spoolman), "
        "then come back to this tab.</p>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "html,body{margin:0;height:100%;background:#1c1c1f}"
        "iframe{border:0;width:100%;height:100%;display:block}"
        "p{color:#a0a4ab;font:14px/1.5 system-ui,sans-serif;padding:24px;margin:0}"
        f"</style></head><body>{body}</body></html>"
    )


SETTINGS_HTML = asset("settings.html")
ICON_INLINE = asset("icon.svg")

LIVE_NOTE = (
    "Loading changes without a restart needs an OrcaSlicer 2.6 nightly build. On this version, "
    "restart OrcaSlicer after a sync that changes presets."
)

"""Spoolman's REST API."""

from __future__ import annotations

import base64
import http.client
import json
import urllib.parse
from typing import Any

from .config import CHOICES, EXTRA_PREFIX, SHARE_FIELD, SYNCED


class SpoolmanError(RuntimeError):
    pass


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    return url if not url or "://" in url else "http://" + url


def redact_url(url: str) -> str:
    """The URL without user:password, for messages and logs."""
    parts = urllib.parse.urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    netloc = f"{parts.hostname or ''}:{parts.port}" if parts.port else parts.hostname or ""
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


class Spoolman:
    """The bits of Spoolman's REST API the plugin uses."""

    def __init__(self, url: str, timeout: float = 10):
        self.url = normalize_url(url)
        self.shown_url = redact_url(self.url)
        self.timeout = timeout

    def request(self, method: str, path: str, body: Any = None) -> Any:
        parts = urllib.parse.urlsplit(self.url + path)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SpoolmanError(f"Not an http(s) address: {self.shown_url}")
        # HTTPSConnection checks the certificate against the system's CAs.
        connection = (http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection)(
            parts.hostname, parts.port, timeout=self.timeout
        )
        headers = {"Accept": "application/json"}
        if parts.username is not None:  # https://user:pass@host -> HTTP Basic auth
            login = f"{urllib.parse.unquote(parts.username)}:{urllib.parse.unquote(parts.password or '')}"
            headers["Authorization"] = "Basic " + base64.b64encode(login.encode()).decode()
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            connection.request(
                method, urllib.parse.urlunsplit(("", "", parts.path, parts.query, "")), body=data, headers=headers
            )
            response = connection.getresponse()
            payload = response.read()
        except OSError as exc:
            raise SpoolmanError(f"Cannot reach Spoolman at {self.shown_url}: {exc}") from exc
        finally:
            connection.close()
        if response.status >= 400:
            raise SpoolmanError(f"Spoolman {method} {path}: HTTP {response.status}")
        try:
            return json.loads(payload) if payload else None
        except ValueError as exc:
            raise SpoolmanError(
                f"Spoolman {method} {path} didn't answer with JSON; is {self.shown_url} Spoolman's address?"
            ) from exc

    def spools(self) -> list[dict]:
        """Every spool that isn't archived, with its filament."""
        return [
            s
            for s in self.request("GET", "/api/v1/spool?allow_archived=false") or []
            if isinstance(s, dict) and not s.get("archived")
        ]

    def fields(self) -> dict[str, dict]:
        return {f["key"]: f for f in self.request("GET", "/api/v1/field/filament") or []}

    def add_missing_fields(self, existing: dict[str, dict]) -> list[str]:
        """Create the extra fields the plugin uses that Spoolman doesn't have yet."""
        added, order = [], 100 + len(existing)
        wanted = [
            (
                EXTRA_PREFIX + key,
                {
                    "name": f"Orca: {label}",
                    "field_type": kind,
                    **({"unit": unit} if unit and kind in ("integer", "float") else {}),
                    **({"choices": CHOICES[key], "multi_choice": False} if kind == "choice" else {}),
                },
            )
            for key, (label, kind, unit) in SYNCED.items()
        ]
        wanted.append(
            (
                SHARE_FIELD,
                {"name": "Orca: Profile (filaments with the same value share settings)", "field_type": "text"},
            )
        )
        for key, definition in wanted:
            if key not in existing:
                self.request("POST", f"/api/v1/field/filament/{key}", {**definition, "order": order})
                added.append(key)
                order += 1
        return added

    def use(self, spool_id: int, grams: float) -> None:
        """Book filament used to a spool."""
        self.request("PUT", f"/api/v1/spool/{int(spool_id)}/use", {"use_weight": round(float(grams), 2)})

    def set_filament_extra(self, filament_id: int, extra: dict[str, str | None]) -> None:
        """Set extra fields of a filament; None clears one. The others are kept.

        Spoolman up to 0.23 replaces a filament's whole `extra` on PATCH, so the patch carries
        every field: the current ones with these changes applied.
        """
        path = f"/api/v1/filament/{int(filament_id)}"
        current = dict((self.request("GET", path) or {}).get("extra") or {})
        for key, value in extra.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        self.request("PATCH", path, {"extra": current})

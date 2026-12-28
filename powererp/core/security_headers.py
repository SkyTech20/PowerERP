"""The security headers of every answer (docs/decisions/0051): one hook, registered first so it runs last (also on an
error and on the answer a failed commit puts in place of the route's).

Every answer: X-Content-Type-Options nosniff, X-Frame-Options DENY with frame-ancestors 'none' (no page of the ERP is
made to be framed: the web lead form a customer puts on its own site is HTML pasted there, which posts to the ERP),
Referrer-Policy same-origin (a route may set a stricter one: the public quote page), a Content-Security-Policy, and over
HTTPS Strict-Transport-Security (behind nginx: ERP_TRUSTED_PROXIES and X-Forwarded-Proto).

The policy of a page allows scripts from the ERP's own files only: no inline script but those of the page's file, by
their hash (computed from the file: editing index.html needs nothing here). Styles may be inline: the screens and the
printouts use style attributes. An answer that is no page (JSON, XML, an error) may load nothing.
"""

from __future__ import annotations

import base64
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from flask import Flask, Response, request

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
HSTS = "max-age=31536000"  # one year, this host only: the subdomains of a customer's domain are not ours
TURNSTILE = "https://challenges.cloudflare.com"  # the captcha of the public pages (static/js/signup.js)
_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
_PAGES = {"system.index": "index.html", "signup.page": "signup.html"}
_PRINT_BUTTON = "window.print()"  # templates/sales_invoice.html: its onclick
# a template page: its own inline style, a logo as a data: URL, forms and links to the ERP
_DOCUMENT = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'"
)
_NOTHING = "default-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
_FILE = "base-uri 'none'; frame-ancestors 'none'"  # a file (PDF, image, script): the browser's viewer may need more


def source_hash(code: str) -> str:
    """'sha256-...' of an inline script or handler, as the browser computes it (its line ends are always LF)."""
    text = code.replace("\r\n", "\n").replace("\r", "\n")
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


@lru_cache(maxsize=8)
def _script_hashes(name: str, _changed: int) -> tuple[str, ...]:
    html = (STATIC_DIR / name).read_bytes().decode("utf-8")
    return tuple(source_hash(code) for code in _SCRIPT.findall(html))


def page_policy(name: str) -> str:
    """The policy of a page of static/ (index.html, signup.html)."""
    hashes = _script_hashes(name, (STATIC_DIR / name).stat().st_mtime_ns)
    captcha = f" {TURNSTILE}" if name == "signup.html" else ""
    return "; ".join(
        (
            "default-src 'self'",
            " ".join(("script-src 'self'", *hashes)) + captcha,
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data: blob:",
            f"connect-src 'self'{captcha}",
            f"frame-src 'self'{captcha}",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        )
    )


def _policy(response: Response) -> str:
    endpoint = request.endpoint or ""
    kind = response.mimetype or ""
    if kind == "text/html" and response.status_code < 400:
        if endpoint in _PAGES:
            return page_policy(_PAGES[endpoint])
        if endpoint == "system.assets":
            name = str((request.view_args or {}).get("filename", ""))
            return page_policy(name) if name in _PAGES.values() else _NOTHING
    if kind == "text/html":
        if endpoint == "sales.sales_invoice_print":
            return f"{_DOCUMENT}; script-src 'unsafe-hashes' {source_hash(_PRINT_BUTTON)}"
        if endpoint.startswith("sales.quote_link"):
            return _DOCUMENT
        return _NOTHING
    if "json" in kind or "xml" in kind:  # also an SVG opened on its own: no script of it runs
        return _NOTHING + ("; style-src 'unsafe-inline'" if "svg" in kind else "")
    return _FILE


def init_app(app: Flask) -> None:
    @app.after_request
    def _headers(response: Response) -> Response:
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Content-Security-Policy", _policy(response))
        if request.is_secure:
            h.setdefault("Strict-Transport-Security", HSTS)
        return response


__all__ = ["init_app", "page_policy", "source_hash"]

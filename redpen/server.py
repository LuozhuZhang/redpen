"""The web app the tablet opens: an inbox, and a page to write on.

Every request needs the browser key. Opening any page with `?key=<key>`
stores it in a cookie and drops it from the address bar.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import re
import socket
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlsplit

from .link import short_name
from .store import ON_TABLET, REVIEWED, AlreadyReviewed, Store, StoreError

VISIBLE = (ON_TABLET, REVIEWED)

MAX_BODY = 64 * 1024 * 1024
STATIC = {
    "app.css": "text/css; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "icon.svg": "image/svg+xml",
}
PAGE_RE = re.compile(r"^/api/docs/([^/]+)/(pages|review)/(\d+)\.png$")
DOC_RE = re.compile(r"^/api/docs/([^/]+)$")
REVIEW_RE = re.compile(r"^/api/docs/([^/]+)/review$")
VIEW_RE = re.compile(r"^/d/([^/]+)$")


def _static(name: str) -> bytes:
    return resources.files("redpen").joinpath("static", name).read_bytes()


def make_handler(store: Store):
    key = store.token()
    here = short_name(socket.gethostname())

    def public(doc) -> dict:
        return {**doc.to_json(), "from": short_name(doc.origin) if doc.origin else here}

    def visible(doc_id: str):
        doc = store.get(doc_id)
        if doc.status not in VISIBLE:
            raise StoreError(f"no document {doc_id}")
        return doc

    class Handler(BaseHTTPRequestHandler):
        server_version = "redpen"
        sys_version = ""
        protocol_version = "HTTP/1.1"
        timeout = 60  # seconds a client may stall mid-request

        def log_message(self, fmt, *args):  # quiet by default
            pass

        # Responses ---------------------------------------------------

        def _send(self, status: int, body: bytes, ctype: str, headers: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, obj):
            self._send(status, json.dumps(obj).encode(), "application/json")

        def _error(self, status: int, message: str):
            self._json(status, {"error": message})

        # The key -----------------------------------------------------

        def _cookie_name(self) -> str:
            # Browsers share cookies across ports, so the name carries ours.
            return f"redpen_key_{self.server.server_address[1]}"

        def _authorized(self) -> bool:
            # Parsed by hand: other apps on this host may set cookies that
            # http.cookies cannot read, and they must not lock us out.
            name = self._cookie_name()
            for part in self.headers.get("Cookie", "").split(";"):
                k, sep, v = part.strip().partition("=")
                if sep and k == name and hmac.compare_digest(v.encode(), key.encode()):
                    return True
            return False

        def _key_in_query(self, query: str) -> bool:
            given = parse_qs(query).get("key", [""])[0]
            return hmac.compare_digest(given.encode(), key.encode())

        # Routes ------------------------------------------------------

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            url = urlsplit(self.path)
            path = url.path

            if path.startswith("/static/"):
                name = path[len("/static/"):]
                if name not in STATIC:
                    return self._error(404, "Not found.")
                return self._send(200, _static(name), STATIC[name])

            if url.query and self._key_in_query(url.query):
                # Lax, not Strict: the link is often tapped in another app, and
                # Strict would hold the cookie back on the redirect that follows.
                # Other sites still cannot post a review: POSTs need JSON.
                cookie = (f"{self._cookie_name()}={key}; Path=/; HttpOnly; SameSite=Lax; "
                          f"Max-Age={60 * 60 * 24 * 365}")
                return self._send(303, b"", "text/plain", {"Location": path, "Set-Cookie": cookie})

            is_page = path == "/" or VIEW_RE.match(path)
            if not self._authorized():
                if is_page:
                    return self._send(401, _static("locked.html"), "text/html; charset=utf-8")
                return self._error(401, "Open the link that `redpen serve` printed.")

            if path == "/":
                return self._send(200, _static("index.html"), "text/html; charset=utf-8")
            if VIEW_RE.match(path):
                return self._send(200, _static("doc.html"), "text/html; charset=utf-8")
            if path == "/api/docs":
                return self._json(200, {"docs": [public(d) for d in store.list() if d.status in VISIBLE]})

            try:
                m = DOC_RE.match(path)
                if m:
                    return self._json(200, public(visible(m.group(1))))
                m = PAGE_RE.match(path)
                if m:
                    doc_id, kind, n = m.group(1), m.group(2), int(m.group(3))
                    visible(doc_id)
                    file = store.page_path(doc_id, n, reviewed=(kind == "review"))
                    if not file.is_file():
                        return self._error(404, "Not reviewed yet.")
                    return self._send(200, file.read_bytes(), "image/png")
            except StoreError as e:
                return self._error(404, str(e))
            return self._error(404, "Not found.")

        def do_POST(self):
            # Some refusals leave the body unread; never reuse the connection.
            self.close_connection = True
            path = urlsplit(self.path).path
            if not self._authorized():
                return self._error(401, "Open the link that `redpen serve` printed.")
            m = REVIEW_RE.match(path)
            if not m:
                return self._error(404, "Not found.")
            # A form on another site cannot send JSON without a preflight.
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self._error(415, "Send JSON.")
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._error(411, "Content-Length is required.")
            if length < 0 or length > MAX_BODY:
                return self._error(413, "The review is too large.")
            try:
                body = json.loads(self.rfile.read(length))
                pages = {int(p["n"]): base64.b64decode(p["png"], validate=True) for p in body["pages"]}
                ink = [int(n) for n in body.get("ink", [])]
            except (ValueError, KeyError, TypeError, binascii.Error):
                return self._error(400, "The review is not in the expected form.")
            try:
                doc = store.submit_review(m.group(1), pages, ink)
            except AlreadyReviewed as e:
                return self._error(409, str(e))
            except StoreError as e:
                return self._error(400, str(e))
            return self._json(200, doc.to_json())

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A tablet that sleeps or leaves the page drops its connections;
        # that is normal and not worth a traceback.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_server(store: Store, host: str, port: int) -> ThreadingHTTPServer:
    server = Server((host, port), make_handler(store))
    return server

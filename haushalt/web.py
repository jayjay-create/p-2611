"""The page and its HTTP interface, on 127.0.0.1 only.

Every request must name the expected `Host` (against DNS rebinding). Everything but the
page's own files needs the install's secret in `X-Haushalt-Token`, which the double-click
link carries: another account on this Mac reaches the port, but not that file. A write
must also be JSON, carry the header `X-Haushalt` and come from this page's `Origin`, so
that no other website open in the browser can write.
"""

import hmac
import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from haushalt import drafts
from haushalt.household import Household, Ref, Unknown
from haushalt.store import DataError

ADDRESS = "127.0.0.1"
HEADER = "X-Haushalt"
TOKEN_HEADER = "X-Haushalt-Token"
MOST_BYTES = 64 * 1024
STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
ENTRY = re.compile(r"/api/entries/([A-Za-z0-9_]+)(/cancel)?")

log = logging.getLogger("haushalt")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self, household: Household, port: int, wake: Callable[[], None], token: str
    ) -> None:
        self.household = household
        self.token = token
        self.wake = wake
        super().__init__((ADDRESS, port), Handler)
        self.host = f"{ADDRESS}:{self.server_address[1]}"
        self.origin = f"http://{self.host}"


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 30

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def log_message(self, format: str, *args: Any) -> None:
        pass  # the page asks once a minute; a log of that says nothing

    def _handle(self, method: str) -> None:
        try:
            if self.headers.get_all("Host") != [self.server.host]:
                return self._error(HTTPStatus.FORBIDDEN, "Unerwarteter Host.")
            public = method == "GET" and self.path.split("?")[0] in FILES
            if not public and not self._knows_the_secret():
                return self._error(HTTPStatus.UNAUTHORIZED, "Ohne den Schlüssel geht es nicht.")
            if method != "GET" and not self._from_the_page():
                return self._error(HTTPStatus.FORBIDDEN, "Diese Anfrage kommt nicht von der Seite.")
            self._route(method)
        except drafts.Invalid as invalid:
            self._json({"field": invalid.field, "message": invalid.message}, HTTPStatus.BAD_REQUEST)
        except Unknown:
            self._error(HTTPStatus.NOT_FOUND, "Diesen Eintrag gibt es nicht mehr.")
        except DataError as error:
            self._error(HTTPStatus.SERVICE_UNAVAILABLE, str(error))
        except Exception as error:
            log.exception("request failed")
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"Das ist fehlgeschlagen: {error}")

    def _knows_the_secret(self) -> bool:
        given = (self.headers.get(TOKEN_HEADER) or "").encode()
        return hmac.compare_digest(given, self.server.token.encode())

    def _from_the_page(self) -> bool:
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        return (
            content_type == "application/json"
            and self.headers.get(HEADER) == "1"
            and self.headers.get("Origin") == self.server.origin
        )

    def _route(self, method: str) -> None:
        household = self.server.household
        path = self.path.split("?")[0]
        entry = ENTRY.fullmatch(path)
        if method == "GET" and path in FILES:
            name, kind = FILES[path]
            return self._send((STATIC / name).read_bytes(), kind)
        match method, path:
            case "GET", "/api/wall":
                return self._json(asdict(household.wall()))
            case "POST", "/api/preview":
                return self._json(asdict(household.preview(drafts.parse(self._body()))))
            case "POST", "/api/tick":
                return self._written(household.tick(_ref(self._body())))
            case "POST", "/api/entries":
                return self._written(household.add(drafts.parse(self._body())))
        if entry:
            entry_id, cancel = entry.groups()
            match method, bool(cancel):
                case "GET", False:
                    return self._json(drafts.to_json(household.entry(entry_id)))
                case "PUT", False:
                    return self._written(household.change(entry_id, drafts.parse(self._body())))
                case "POST", True:
                    return self._written(household.cancel(entry_id))
                case "DELETE", False:
                    return self._written(household.delete(entry_id))
        self._error(HTTPStatus.NOT_FOUND, "Das gibt es nicht.")

    def _body(self) -> object:
        unreadable = drafts.Invalid("kind", "Die Eingabe ist unlesbar.")
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            raise unreadable from None
        if not 0 <= length <= MOST_BYTES:
            raise drafts.Invalid("kind", "Die Eingabe ist zu groß.")
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError, RecursionError:
            raise unreadable from None

    def _written(self, wall: Any) -> None:
        self.server.wake()  # the run brings Reminders and the copy up to date
        self._json(asdict(wall))

    def _error(self, status: HTTPStatus, message: str) -> None:
        self._json({"message": message}, status)

    def _json(self, value: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        self._send(json.dumps(value).encode("utf-8"), "application/json", status)

    def _send(self, content: bytes, kind: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)


def _ref(raw: object) -> Ref:
    if isinstance(raw, dict):
        entry, key = raw.get("entry"), raw.get("key")
        if isinstance(entry, str) and isinstance(key, str):
            return Ref(entry, key)
    raise drafts.Invalid("kind", "Die Eingabe ist unlesbar.")

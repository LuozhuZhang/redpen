"""Documents on disk: one folder per document under the redpen home.

    <home>/token                      the browser key, 0600
    <home>/docs/<id>/meta.json        title, status, page count, marked pages
    <home>/docs/<id>/source.md        what the agent sent
    <home>/docs/<id>/pages/<n>.png    the typeset pages (on the hub only)
    <home>/docs/<id>/review/<n>.png   each page with the reviewer's ink on it

A document moves through these states:

    queued    `redpen send` wrote it; no hub has typeset it yet
    on tablet a hub typeset it and the tablet's inbox shows it
    reviewed  the reviewer tapped Done; review/ holds every page
    failed    the hub could not typeset it; `error` says why

The same document exists on the machine that sent it and, from "on tablet"
on, on the hub as well; `origin` names the machine a hub's copy came from.
meta.json is written last and atomically, so a reader that sees
"reviewed" also sees every review page.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{4,8}$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

QUEUED = "queued"
ON_TABLET = "on tablet"
REVIEWED = "reviewed"
FAILED = "failed"


class StoreError(Exception):
    """An expected failure the caller reports as is."""


class AlreadyReviewed(StoreError):
    pass


@dataclass
class Doc:
    id: str
    title: str
    created: float
    pages: int = 0
    status: str = QUEUED
    reviewed_at: float | None = None
    ink_pages: list[int] = field(default_factory=list)
    origin: str | None = None     # on a hub: the machine it came from
    returned: bool = False        # on a hub: the review reached the origin
    error: str | None = None

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, raw: dict) -> "Doc":
        known = {f.name for f in fields(cls)}
        doc = cls(**{k: v for k, v in raw.items() if k in known})
        if doc.status == "pending":  # written by redpen 0.1
            doc.status = ON_TABLET
        return doc


def default_home() -> Path:
    env = os.environ.get("REDPEN_HOME")
    return Path(env).expanduser() if env else Path.home() / ".redpen"


def _write_atomic(path: Path, data: bytes, mode: int = 0o644) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _check_pngs(pages) -> None:
    for png in pages:
        if not isinstance(png, bytes) or not png.startswith(PNG_MAGIC):
            raise StoreError("a page is not a PNG")


class Store:
    def __init__(self, home: Path | None = None):
        self.home = Path(home) if home else default_home()
        self.docs_dir = self.home / "docs"
        self._lock = threading.RLock()  # every change to a document's state

    def ensure(self) -> None:
        if not self.home.exists():
            self.home.mkdir(parents=True, mode=0o700)
            os.chmod(self.home, 0o700)  # mkdir's mode is masked by the umask
        self.docs_dir.mkdir(exist_ok=True)

    # The browser key -------------------------------------------------

    def token(self) -> str:
        """The key a browser needs; created once, kept owner-only."""
        self.ensure()
        path = self.home / "token"
        try:
            value = path.read_text().strip()
        except FileNotFoundError:
            value = ""
        if not value:
            value = secrets.token_urlsafe(18)
            _write_atomic(path, value.encode(), mode=0o600)
        return value

    # Reading ---------------------------------------------------------

    def new_id(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return f"{stamp}-{secrets.token_hex(3)}"

    def doc_dir(self, doc_id: str) -> Path:
        if not isinstance(doc_id, str) or not ID_RE.match(doc_id):
            raise StoreError(f"not a document id: {doc_id!r}")
        return self.docs_dir / doc_id

    def exists(self, doc_id: str) -> bool:
        return (self.doc_dir(doc_id) / "meta.json").is_file()

    def get(self, doc_id: str) -> Doc:
        path = self.doc_dir(doc_id) / "meta.json"
        try:
            raw = json.loads(path.read_text())
        except FileNotFoundError:
            raise StoreError(f"no document {doc_id}") from None
        return Doc.from_json(raw)

    def list(self) -> list[Doc]:
        if not self.docs_dir.is_dir():
            return []
        docs = []
        for entry in self.docs_dir.iterdir():
            if not ID_RE.match(entry.name):
                continue
            try:
                docs.append(self.get(entry.name))
            except StoreError:
                continue  # being created, or deleted while we list
        docs.sort(key=lambda d: d.created, reverse=True)
        return docs

    def page_path(self, doc_id: str, n: int, reviewed: bool = False) -> Path:
        doc = self.get(doc_id)
        if not 1 <= n <= doc.pages:
            raise StoreError(f"no page {n}")
        return self.doc_dir(doc_id) / ("review" if reviewed else "pages") / f"{n}.png"

    def source_path(self, doc_id: str) -> Path:
        return self.doc_dir(doc_id) / "source.md"

    # Changing state --------------------------------------------------

    def queue(self, doc_id: str, title: str, source: str) -> Doc:
        """`redpen send`: keep the Markdown until a hub typesets it."""
        with self._lock:
            d = self._new_dir(doc_id)
            _write_atomic(d / "source.md", source.encode())
            doc = Doc(id=doc_id, title=title, created=time.time())
            self._write_meta(doc)
            return doc

    def add(self, doc_id: str, title: str, source: str, pages: list[bytes],
            origin: str | None = None, created: float | None = None) -> Doc:
        """A hub's copy of a typeset document, ready for the tablet."""
        if not pages:
            raise StoreError("the document has no pages")
        _check_pngs(pages)
        with self._lock:
            d = self._new_dir(doc_id)
            _write_atomic(d / "source.md", source.encode())
            self._write_pages(d, pages)
            doc = Doc(id=doc_id, title=title, created=created or time.time(), pages=len(pages),
                      status=ON_TABLET, origin=origin)
            self._write_meta(doc)
            return doc

    def typeset(self, doc_id: str, pages: list[bytes]) -> Doc:
        """A hub typeset one of its own queued documents."""
        if not pages:
            raise StoreError("the document has no pages")
        _check_pngs(pages)
        with self._lock:
            doc = self._expect(doc_id, QUEUED)
            self._write_pages(self.doc_dir(doc_id), pages)
            doc.pages, doc.status = len(pages), ON_TABLET
            self._write_meta(doc)
            return doc

    def accept(self, doc_id: str, pages: int) -> Doc:
        """On the sending machine: a hub put the document on the tablet."""
        if not isinstance(pages, int) or pages < 1:
            raise StoreError("a document has at least one page")
        with self._lock:
            doc = self.get(doc_id)
            if doc.status != QUEUED:
                return doc  # a hub says it again after reconnecting
            doc.pages, doc.status = pages, ON_TABLET
            self._write_meta(doc)
            return doc

    def fail(self, doc_id: str, error: str) -> Doc:
        with self._lock:
            doc = self._expect(doc_id, QUEUED)
            doc.status, doc.error = FAILED, str(error)
            self._write_meta(doc)
            return doc

    def submit_review(self, doc_id: str, pages: dict[int, bytes], ink_pages: list[int]) -> Doc:
        """Save the reviewed pages. Every page must be present; a document
        is reviewed once, and a second review is refused."""
        with self._lock:
            doc = self.get(doc_id)
            if doc.status == REVIEWED:
                raise AlreadyReviewed(f"{doc_id} was already sent back")
            if doc.status != ON_TABLET:
                raise StoreError(f"{doc_id} is not on the tablet")
            if sorted(pages) != list(range(1, doc.pages + 1)):
                raise StoreError(f"expected pages 1 to {doc.pages}")
            bad = [n for n in ink_pages if n not in pages]
            if bad:
                raise StoreError(f"no page {bad[0]}")
            _check_pngs(pages.values())
            d = self.doc_dir(doc_id)
            for n, png in pages.items():
                _write_atomic(d / "review" / f"{n}.png", png)
            doc.status = REVIEWED
            doc.reviewed_at = time.time()
            doc.ink_pages = sorted(set(ink_pages))
            self._write_meta(doc)
            return doc

    def mark_returned(self, doc_id: str) -> Doc:
        """On a hub: the sending machine has the review."""
        with self._lock:
            doc = self._expect(doc_id, REVIEWED)
            doc.returned = True
            self._write_meta(doc)
            return doc

    # Internals -------------------------------------------------------

    def _new_dir(self, doc_id: str) -> Path:
        self.ensure()
        d = self.doc_dir(doc_id)
        try:
            (d / "pages").mkdir(parents=True)
        except FileExistsError:
            raise StoreError(f"{doc_id} already exists") from None
        (d / "review").mkdir()
        return d

    def _expect(self, doc_id: str, status: str) -> Doc:
        doc = self.get(doc_id)
        if doc.status != status:
            raise StoreError(f"{doc_id} is {doc.status}, not {status}")
        return doc

    @staticmethod
    def _write_pages(d: Path, pages: list[bytes]) -> None:
        for n, png in enumerate(pages, start=1):
            _write_atomic(d / "pages" / f"{n}.png", png)

    def _write_meta(self, doc: Doc) -> None:
        data = json.dumps(doc.to_json(), indent=2).encode()
        _write_atomic(self.doc_dir(doc.id) / "meta.json", data)

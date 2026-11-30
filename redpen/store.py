"""Documents on disk: one folder per document under the redpen home.

    <home>/token                      the browser key, 0600
    <home>/docs/<id>/meta.json        title, status, page count, inked pages
    <home>/docs/<id>/source.md        what the agent sent
    <home>/docs/<id>/pages/<n>.png    the typeset pages
    <home>/docs/<id>/review/<n>.png   each page with the reviewer's ink on it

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
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

PENDING = "pending"
REVIEWED = "reviewed"


class StoreError(Exception):
    """An expected failure the caller reports as is."""


class AlreadyReviewed(StoreError):
    pass


@dataclass
class Doc:
    id: str
    title: str
    created: float
    pages: int
    status: str = PENDING
    reviewed_at: float | None = None
    ink_pages: list[int] = field(default_factory=list)

    def to_json(self) -> dict:
        return asdict(self)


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


class Store:
    def __init__(self, home: Path | None = None):
        self.home = Path(home) if home else default_home()
        self.docs_dir = self.home / "docs"
        self._review_lock = threading.Lock()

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

    # Documents -------------------------------------------------------

    def new_id(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return f"{stamp}-{secrets.token_hex(2)}"

    def doc_dir(self, doc_id: str) -> Path:
        if not ID_RE.match(doc_id):
            raise StoreError(f"not a document id: {doc_id!r}")
        return self.docs_dir / doc_id

    def create(self, doc_id: str, title: str, source: str, pages: list[bytes]) -> Doc:
        """Store a typeset document. pages are PNG bytes, in order."""
        if not pages:
            raise StoreError("the document has no pages")
        for png in pages:
            if not png.startswith(PNG_MAGIC):
                raise StoreError("a page is not a PNG")
        self.ensure()
        d = self.doc_dir(doc_id)
        (d / "pages").mkdir(parents=True)
        (d / "review").mkdir()
        _write_atomic(d / "source.md", source.encode())
        for n, png in enumerate(pages, start=1):
            _write_atomic(d / "pages" / f"{n}.png", png)
        doc = Doc(id=doc_id, title=title, created=time.time(), pages=len(pages))
        self._write_meta(doc)
        return doc

    def get(self, doc_id: str) -> Doc:
        path = self.doc_dir(doc_id) / "meta.json"
        try:
            raw = json.loads(path.read_text())
        except FileNotFoundError:
            raise StoreError(f"no document {doc_id}") from None
        return Doc(**raw)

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

    def submit_review(self, doc_id: str, pages: dict[int, bytes], ink_pages: list[int]) -> Doc:
        """Save the reviewed pages. Every page must be present; a document
        is reviewed once, and a second review is refused."""
        with self._review_lock:
            return self._submit_review(doc_id, pages, ink_pages)

    def _submit_review(self, doc_id: str, pages: dict[int, bytes], ink_pages: list[int]) -> Doc:
        doc = self.get(doc_id)
        if doc.status == REVIEWED:
            raise AlreadyReviewed(f"{doc_id} was already sent back")
        if sorted(pages) != list(range(1, doc.pages + 1)):
            raise StoreError(f"expected pages 1 to {doc.pages}")
        bad = [n for n in ink_pages if n not in pages]
        if bad:
            raise StoreError(f"no page {bad[0]}")
        for n, png in pages.items():
            if not png.startswith(PNG_MAGIC):
                raise StoreError(f"page {n} is not a PNG")
        d = self.doc_dir(doc_id)
        for n, png in pages.items():
            _write_atomic(d / "review" / f"{n}.png", png)
        doc.status = REVIEWED
        doc.reviewed_at = time.time()
        doc.ink_pages = sorted(set(ink_pages))
        self._write_meta(doc)
        return doc

    def _write_meta(self, doc: Doc) -> None:
        data = json.dumps(doc.to_json(), indent=2).encode()
        _write_atomic(self.doc_dir(doc.id) / "meta.json", data)

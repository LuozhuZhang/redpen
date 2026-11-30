"""The hub and your other machines, over Open Machine.

The hub (`redpen serve --machine gpu-box.om`) opens one SSH session to each
machine and runs `redpen _link` there. The session carries JSON lines both
ways, for as long as both ends run:

    machine -> hub   {"type": "hello", "version"}            once, at the start
                     {"type": "doc", "id", "title", "source", "created"}
                     {"type": "ok", "id"}           a review arrived
                     {"type": "error", "id", "error"}
    hub -> machine   {"type": "accepted", "id", "pages"}
                     {"type": "failed", "id", "error"}
                     {"type": "review", "id", "ink", "pages": {"1": base64}}

The machine never connects to the hub: Open Machine lets the hub reach the
machine by name, and that one session is all redpen needs. Its access level,
rules and log apply to it as to any other session.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import threading
import time
from typing import Callable, IO

from .render import RenderError, render_pages
from . import __version__
from .store import QUEUED, REVIEWED, AlreadyReviewed, Store, StoreError

# Remote commands run without a login shell, where ~/.local/bin is often
# missing from PATH; the installer puts redpen there.
REMOTE_COMMAND = 'PATH="$HOME/.local/bin:$PATH" redpen _link'
SCAN_SECONDS = 1.0
INSTALL_URL = "https://raw.githubusercontent.com/LuozhuZhang/redpen/main/install.sh"


def short_name(machine: str) -> str:
    """entropy-node-03.openmachine.om -> entropy-node-03"""
    return machine.split(".")[0]


class Lines:
    """JSON lines on a stream, written from more than one thread."""

    def __init__(self, out: IO[str]):
        self.out = out
        self.lock = threading.Lock()

    def send(self, msg: dict) -> None:
        line = json.dumps(msg, separators=(",", ":")) + "\n"
        with self.lock:
            self.out.write(line)
            self.out.flush()


def _decode(line: str) -> dict | None:
    try:
        msg = json.loads(line)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) and isinstance(msg.get("type"), str) else None


# The machine's side --------------------------------------------------


def machine_side(store: Store, inp: IO[str], out: IO[str]) -> int:
    """`redpen _link`: offer queued documents to the hub, take back what it
    sends, until the hub hangs up."""
    lines = Lines(out)
    done = threading.Event()

    def read() -> None:
        for line in inp:
            msg = _decode(line)
            if msg is None:
                continue
            doc_id = msg.get("id", "")
            try:
                if msg["type"] == "accepted":
                    store.accept(doc_id, msg.get("pages"))
                elif msg["type"] == "failed":
                    store.fail(doc_id, msg.get("error") or "The hub could not typeset it.")
                elif msg["type"] == "review":
                    pages = {int(n): base64.b64decode(b64, validate=True)
                             for n, b64 in msg["pages"].items()}
                    ink = [int(n) for n in msg.get("ink", [])]
                    try:
                        store.submit_review(doc_id, pages, ink)
                    except AlreadyReviewed:
                        pass  # sent again after a reconnect
                    lines.send({"type": "ok", "id": doc_id})
            except (StoreError, KeyError, TypeError, ValueError) as e:
                lines.send({"type": "error", "id": doc_id, "error": str(e)})
        done.set()

    lines.send({"type": "hello", "version": __version__})
    threading.Thread(target=read, daemon=True).start()
    offered: set[str] = set()
    while not done.is_set():
        for doc in store.list():
            if doc.status == QUEUED and doc.origin is None and doc.id not in offered:
                source = store.source_path(doc.id).read_text()
                lines.send({"type": "doc", "id": doc.id, "title": doc.title,
                            "source": source, "created": doc.created})
                offered.add(doc.id)
        done.wait(SCAN_SECONDS)
    return 0


# The hub's side ------------------------------------------------------


def typeset_queued(store: Store, log: Callable[[str], None]) -> None:
    """The hub's own `redpen send`s: typeset them for the tablet."""
    for doc in store.list():
        if doc.status != QUEUED or doc.origin is not None:
            continue
        try:
            store.typeset(doc.id, render_pages(store.source_path(doc.id).read_text(), doc.title, doc.id))
            log(f"On the tablet: {doc.title}")
        except RenderError as e:
            store.fail(doc.id, str(e))
            log(f"Could not typeset {doc.title}: {e}")


class MachineLink:
    """Keeps one session open to one machine, and reconnects when it drops."""

    def __init__(self, store: Store, machine: str, log: Callable[[str], None],
                 command: list[str] | None = None):
        self.store = store
        self.machine = machine
        self.name = short_name(machine)
        self.log = log
        self.command = command or ["ssh", "-T", "-o", "BatchMode=yes",
                                   "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
                                   machine, REMOTE_COMMAND]
        self.stopping = threading.Event()
        self.proc: subprocess.Popen | None = None

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run, name=f"link {self.name}", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self.stopping.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def run(self) -> None:
        delay = 2.0
        while not self.stopping.is_set():
            started = time.monotonic()
            reason = self.session()
            if self.stopping.is_set():
                return
            if time.monotonic() - started > 30:
                delay = 2.0
            self.log(f"{self.name}: {reason} Trying again in {delay:g}s.")
            self.stopping.wait(delay)
            delay = min(delay * 2, 60.0)

    def session(self) -> str:
        """One connection: returns why it ended."""
        try:
            proc = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        except OSError as e:
            return f"cannot start ssh ({e.strerror})."
        self.proc = proc
        lines = Lines(proc.stdin)
        ended = threading.Event()
        sent_reviews: set[str] = set()

        def deliver_reviews() -> None:
            while not ended.wait(SCAN_SECONDS):
                for doc in self.store.list():
                    if (doc.origin == self.machine and doc.status == REVIEWED
                            and not doc.returned and doc.id not in sent_reviews):
                        try:
                            self.send_review(lines, doc)
                            sent_reviews.add(doc.id)
                        except (OSError, ValueError):
                            return  # the session is gone; the next one retries

        hello = False
        try:
            for line in proc.stdout:
                msg = _decode(line)
                if msg is None:
                    continue
                if not hello:
                    if msg["type"] != "hello":
                        continue
                    hello = True
                    self.log(f"{self.name}: connected (redpen {msg.get('version', '?')}).")
                    threading.Thread(target=deliver_reviews, daemon=True).start()
                    continue
                self.handle(lines, msg)
        except (OSError, ValueError):
            pass
        finally:
            ended.set()
            try:
                proc.stdin.close()
            except OSError:
                pass
            proc.wait()
            err = (proc.stderr.read() or "").strip().splitlines()
            proc.stdout.close()
            proc.stderr.close()
        detail = err[-1] if err else f"ssh exited with status {proc.returncode}"
        if proc.returncode == 127 or "redpen: command not found" in detail:
            detail = f"redpen is not installed there. Install it with: ssh {self.machine} 'curl -fsSL {INSTALL_URL} | sh'"
        return f"{'disconnected' if hello else 'cannot connect'}: {detail.rstrip('.')}."

    def handle(self, lines: Lines, msg: dict) -> None:
        kind, doc_id = msg["type"], msg.get("id", "")
        if kind == "doc":
            self.receive(lines, msg)
        elif kind == "ok":
            try:
                self.store.mark_returned(doc_id)
                self.log(f"{self.name}: your review of {self.store.get(doc_id).title} is back on {self.name}.")
            except StoreError:
                pass
        elif kind == "error":
            self.log(f"{self.name}: {msg.get('error')}")

    def receive(self, lines: Lines, msg: dict) -> None:
        doc_id = msg.get("id", "")
        title = str(msg.get("title") or "Untitled")
        try:
            if self.store.exists(doc_id):
                doc = self.store.get(doc_id)
                if doc.origin != self.machine:
                    raise StoreError(f"{doc_id} is already here from another machine")
                lines.send({"type": "accepted", "id": doc_id, "pages": doc.pages})
                return
            pages = render_pages(str(msg.get("source", "")), title, doc_id)
            created = msg.get("created")
            self.store.add(doc_id, title, str(msg.get("source", "")), pages, origin=self.machine,
                           created=created if isinstance(created, (int, float)) else None)
            lines.send({"type": "accepted", "id": doc_id, "pages": len(pages)})
            self.log(f"{self.name}: on the tablet: {title}")
        except RenderError as e:
            lines.send({"type": "failed", "id": doc_id, "error": str(e)})
            self.log(f"{self.name}: could not typeset {title}: {e}")
        except StoreError as e:
            self.log(f"{self.name}: skipped a document: {e}")

    def send_review(self, lines: Lines, doc) -> None:
        pages = {str(n): base64.b64encode(self.store.page_path(doc.id, n, reviewed=True).read_bytes()).decode()
                 for n in range(1, doc.pages + 1)}
        lines.send({"type": "review", "id": doc.id, "ink": doc.ink_pages, "pages": pages})


def run_machine_side(store: Store) -> int:
    # Binary-safe, line-buffered text on both ends of the SSH session.
    inp = open(sys.stdin.fileno(), "r", encoding="utf-8", closefd=False)
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False, buffering=1)
    return machine_side(store, inp, out)

"""redpen: send a document to your tablet, mark it up with a pen, and hand
the marks back to your agent."""

from __future__ import annotations

import argparse
import ipaddress
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .link import MachineLink, run_machine_side, typeset_queued
from .render import RenderError, title_from
from .store import FAILED, QUEUED, REVIEWED, Store, StoreError

DEFAULT_PORT = 8787


# Proxies and VPNs route through tunnel addresses a tablet cannot reach.
_TUNNEL = ipaddress.ip_network("198.18.0.0/15")


def lan_addresses() -> list[str]:
    """This computer's addresses on the local network, best first."""
    found: list[str] = []

    def add(text: str) -> None:
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            return
        if (ip.version == 4 and ip.is_private and not ip.is_loopback
                and not ip.is_link_local and ip not in _TUNNEL and text not in found):
            found.append(text)

    for cmd in (["ifconfig"], ["ip", "-4", "-o", "addr", "show"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for m in re.finditer(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", out):
            add(m.group(1))
        if found:
            break

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # picks a route; no packet is sent
            add(s.getsockname()[0])
    except OSError:
        pass

    rank = {"192": 0, "10": 1, "172": 2}
    return sorted(found, key=lambda a: rank.get(a.split(".")[0], 3))


def links(store: Store, port: int, lan: bool) -> list[str]:
    key = store.token()
    hosts = (lan_addresses() if lan else []) + ["127.0.0.1"]
    return [f"http://{h}:{port}/?key={key}" for h in hosts]


def cmd_send(store: Store, args) -> int:
    if args.file == "-":
        source, fallback = sys.stdin.read(), "Untitled"
    else:
        path = Path(args.file)
        source, fallback = path.read_text(), path.stem
    if not source.strip():
        print("redpen: the document is empty", file=sys.stderr)
        return 1
    title = args.title or title_from(source, fallback)
    doc = store.queue(store.new_id(), title, source)
    print(f"Sent: {doc.title}")
    print(f"ID:   {doc.id}")
    print(f"Next: redpen wait {doc.id}")
    return 0


def describe_review(store: Store, doc_id: str) -> str:
    doc = store.get(doc_id)
    lines = [f"Reviewed: {doc.title} ({doc.id})"]
    if doc.ink_pages:
        nums = ", ".join(str(n) for n in doc.ink_pages)
        lines.append(f"Marked pages: {nums} of {doc.pages}")
        lines.append("Read these images; the red ink is the reviewer's:")
        for n in doc.ink_pages:
            lines.append(f"  {store.page_path(doc.id, n, reviewed=True)}")
    else:
        lines.append("No marks: the reviewer approved it as written.")
    lines.append(f"Source: {store.source_path(doc.id)}")
    return "\n".join(lines)


def cmd_wait(store: Store, args) -> int:
    deadline = time.monotonic() + args.timeout if args.timeout > 0 else None
    while True:
        doc = store.get(args.id)
        if doc.status == REVIEWED:
            print(describe_review(store, doc.id))
            return 0
        if doc.status == FAILED:
            print(f"redpen: the hub could not typeset {doc.id}: {doc.error}", file=sys.stderr)
            return 1
        if deadline is not None and time.monotonic() >= deadline:
            where = "for a hub to pick it up" if doc.status == QUEUED else "for review"
            print(f"redpen: {doc.id} is still waiting {where} after {args.timeout:g}s",
                  file=sys.stderr)
            return 2
        time.sleep(args.interval)


STATE = {
    QUEUED: "waiting for a hub",
    "on tablet": "on the tablet",
    REVIEWED: "reviewed",
    FAILED: "failed",
}


def cmd_show(store: Store, args) -> int:
    doc = store.get(args.id)
    if doc.status == REVIEWED:
        print(describe_review(store, doc.id))
    elif doc.status == FAILED:
        print(f"Failed: {doc.title} ({doc.id}): {doc.error}")
    else:
        print(f"{STATE[doc.status].capitalize()}: {doc.title} ({doc.id})")
    return 0


def cmd_list(store: Store, args) -> int:
    docs = store.list()
    if not docs:
        print("No documents yet. Send one with: redpen send plan.md")
        return 0
    for d in docs:
        when = datetime.fromtimestamp(d.created).strftime("%Y-%m-%d %H:%M")
        source = f"  from {d.origin}" if d.origin else ""
        print(f"{d.id}  {STATE.get(d.status, d.status):<17}  {when}  {d.title}{source}")
    return 0


def cmd_link(store: Store, args) -> int:
    for link in links(store, args.port, args.lan):
        print(link)
    return 0


def log(line: str) -> None:
    print(f"{datetime.now():%H:%M:%S}  {line}", flush=True)


def start_typesetting(store: Store) -> None:
    def loop() -> None:
        while True:
            typeset_queued(store, log)
            time.sleep(1.0)

    threading.Thread(target=loop, name="typeset", daemon=True).start()


def cmd_serve(store: Store, args) -> int:
    from .server import make_server

    sys.stdout.reconfigure(line_buffering=True)
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    try:
        server = make_server(store, host, args.port)
    except OSError as e:
        print(f"redpen: cannot listen on {host}:{args.port}: {e.strerror}", file=sys.stderr)
        return 1
    print(f"redpen {__version__} is serving {store.home}")
    print("Open this link on your tablet (it carries your key; keep it private):")
    for link in links(store, args.port, args.lan):
        print(f"  {link}")
    if not args.lan:
        print("Only this computer can connect. Add --lan to reach it from a tablet on your Wi-Fi.")
    elif not lan_addresses():
        print("Couldn't find this computer's address on your network; use it in place of 127.0.0.1.")
    if args.machine:
        print(f"Collecting documents over Open Machine from: {', '.join(args.machine)}")
    print("Press Ctrl-C to stop.")
    start_typesetting(store)
    for machine in args.machine:
        MachineLink(store, machine, log).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_link_session(store: Store, args) -> int:
    return run_machine_side(store)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="redpen", description=__doc__)
    p.add_argument("--version", action="version", version=f"redpen {__version__}")
    p.add_argument("--home", type=Path, help="where documents are kept (default: $REDPEN_HOME or ~/.redpen)")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    s = sub.add_parser("send", help="put a Markdown file in the tablet's inbox")
    s.add_argument("file", help="a Markdown file, or - for standard input")
    s.add_argument("--title", help="the title (default: the first heading)")
    s.set_defaults(func=cmd_send)

    s = sub.add_parser("wait", help="wait until a document is reviewed, then print its marked pages")
    s.add_argument("id")
    s.add_argument("--timeout", type=float, default=0, help="give up after this many seconds (default: never)")
    s.add_argument("--interval", type=float, default=1.0, help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_wait)

    s = sub.add_parser("show", help="print a document's state and its marked pages")
    s.add_argument("id")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("list", help="list documents, newest first")
    s.set_defaults(func=cmd_list)

    for name, func, text in (("serve", cmd_serve, "serve the web app the tablet opens"),
                             ("link", cmd_link, "print the link to open on the tablet")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--lan", action="store_true", help="listen on the local network, not only this computer")
        s.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"(default: {DEFAULT_PORT})")
        s.set_defaults(func=func)
        if name == "serve":
            s.add_argument("--machine", action="append", default=[], metavar="HOST",
                           help="also collect documents from this Open Machine host, such as "
                                "gpu-box.om (repeat for more machines)")

    s = sub.add_parser("_link")  # what `serve --machine` runs on each machine
    s.set_defaults(func=cmd_link_session)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = Store(args.home)
    try:
        return args.func(store, args)
    except (StoreError, RenderError, FileNotFoundError) as e:
        print(f"redpen: {e}", file=sys.stderr)
        return 1

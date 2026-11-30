"""Typeset Markdown into page images with Typst."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from importlib import resources
from pathlib import Path

PPI = 200


class RenderError(Exception):
    pass


def typst_binary() -> str:
    path = shutil.which("typst")
    if not path:
        raise RenderError("Typst is not installed. Install it with `brew install typst` "
                          "(or see https://github.com/typst/typst#installation).")
    return path


def title_from(source: str, fallback: str) -> str:
    """The first heading of the Markdown outside code blocks, or the fallback."""
    fence = None
    for line in source.splitlines():
        f = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if f:
            if fence is None:
                fence = f.group(1)
            elif f.group(1).startswith(fence[0] * len(fence)):
                fence = None
            continue
        if fence is None:
            m = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
            if m:
                return m.group(1)
    return fallback


def render_pages(source: str, title: str, doc_id: str) -> list[bytes]:
    """Typeset the Markdown and return one PNG per page, in order."""
    typst = typst_binary()
    template = resources.files("redpen").joinpath("template.typ").read_text()
    with tempfile.TemporaryDirectory(prefix="redpen-") as tmp:
        work = Path(tmp)
        (work / "main.typ").write_text(template)
        (work / "source.md").write_text(source)
        cmd = [
            typst, "compile",
            "--root", str(work),
            "--format", "png", "--ppi", str(PPI),
            "--input", f"title={title}",
            "--input", f"id={doc_id}",
            str(work / "main.typ"), str(work / "page-{0p}.png"),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            raise RenderError("Typst could not typeset the document:\n" + proc.stderr.strip())
        files = sorted(work.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[1]))
        if not files:
            raise RenderError("Typst produced no pages.")
        return [f.read_bytes() for f in files]

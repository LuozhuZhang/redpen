import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from unittest import mock

from redpen import cli
from redpen.link import typeset_queued
from redpen.cli import main
from redpen.render import title_from
from redpen.store import Store

from .helpers import png


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.store = Store(self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def test_title_is_the_first_heading(self):
        self.assertEqual(title_from("intro\n\n## Plan: ship it ##\n# Later", "x"), "Plan: ship it")
        self.assertEqual(title_from("no heading", "fallback"), "fallback")
        self.assertEqual(title_from("```sh\n# install deps\n```\n# Real title", "x"), "Real title")
        self.assertEqual(title_from("~~~\n# a\n```\n# b\n~~~\n## c", "x"), "c")

    def test_lan_addresses_skip_loopback_and_proxy_tunnels(self):
        ifconfig = (
            "lo0: flags=8049<UP,LOOPBACK>\n\tinet 127.0.0.1 netmask 0xff000000\n"
            "utun4: flags=8051<UP,POINTOPOINT>\n\tinet 198.18.0.1 --> 198.18.0.1\n"
            "bridge0: flags=8863<UP>\n\tinet 10.0.0.5 netmask 0xffffff00\n"
            "en0: flags=8863<UP>\n\tinet 192.168.1.120 netmask 0xffffff00\n"
            "en5: flags=8863<UP>\n\tinet 169.254.3.3 netmask 0xffff0000\n"
        )
        done = mock.Mock(stdout=ifconfig)
        with mock.patch.object(cli.subprocess, "run", return_value=done), \
                mock.patch.object(cli.socket, "socket", side_effect=OSError):
            self.assertEqual(cli.lan_addresses(), ["192.168.1.120", "10.0.0.5"])

    def test_wait_gives_up_after_the_timeout(self):
        doc = self.store.add(self.store.new_id(), "t", "s", [png()])
        code, _, err = run("--home", str(self.home), "wait", doc.id, "--timeout", "0.2", "--interval", "0.05")
        self.assertEqual(code, 2)
        self.assertIn("still waiting", err)

    def test_wait_prints_only_the_marked_pages(self):
        doc = self.store.add(self.store.new_id(), "t", "s", [png(), png(), png()])
        self.store.submit_review(doc.id, {1: png(), 2: png(), 3: png()}, [3])
        code, out, _ = run("--home", str(self.home), "wait", doc.id)
        self.assertEqual(code, 0)
        self.assertIn("Marked pages: 3 of 3", out)
        self.assertIn(str(self.home / "docs" / doc.id / "review" / "3.png"), out)
        self.assertNotIn("review/1.png", out)

    def test_wait_says_when_nothing_was_marked(self):
        doc = self.store.add(self.store.new_id(), "t", "s", [png()])
        self.store.submit_review(doc.id, {1: png()}, [])
        code, out, _ = run("--home", str(self.home), "show", doc.id)
        self.assertEqual(code, 0)
        self.assertIn("approved it as written", out)

    def test_unknown_document(self):
        code, _, err = run("--home", str(self.home), "wait", "20990101-000000-abcd")
        self.assertEqual(code, 1)
        self.assertIn("no document", err)

    def test_send_queues_without_typesetting(self):
        source = Path(self.tmp.name) / "plan.md"
        source.write_text("Intro\n\n# The plan\n\nStep one.\n")
        code, out, err = run("--home", str(self.home), "send", str(source))
        self.assertEqual(code, 0, err)
        doc = self.store.list()[0]
        self.assertEqual((doc.title, doc.status, doc.pages), ("The plan", "queued", 0))
        self.assertIn(f"redpen wait {doc.id}", out)
        code, out, _ = run("--home", str(self.home), "show", doc.id)
        self.assertIn("Waiting for a hub: The plan", out)

    def test_wait_reports_a_document_the_hub_could_not_typeset(self):
        doc = self.store.queue(self.store.new_id(), "t", "s")
        self.store.fail(doc.id, "Typst is not installed")
        code, _, err = run("--home", str(self.home), "wait", doc.id)
        self.assertEqual(code, 1)
        self.assertIn("could not typeset", err)

    def test_wait_gives_up_after_its_timeout(self):
        doc = self.store.queue(self.store.new_id(), "t", "s")
        code, _, err = run("--home", str(self.home), "wait", doc.id, "--timeout", "0.2", "--interval", "0.05")
        self.assertEqual(code, 2)
        self.assertIn("waiting for a hub to pick it up", err)

    @unittest.skipUnless(shutil.which("typst"), "Typst is not installed")
    def test_the_hub_typesets_its_own_queue(self):
        long = "\n\n".join(f"Paragraph {i}: 中文也可以。" + " word" * 60 for i in range(30))
        a = self.store.queue(self.store.new_id(), "Long plan", f"# Long plan\n\n{long}\n")
        b = self.store.queue(self.store.new_id(), "Picture",
                             "# Picture\n\n![the architecture](diagram.png)\n\n![](x.png)\n")
        typeset_queued(self.store, lambda line: None)
        a, b = self.store.get(a.id), self.store.get(b.id)
        self.assertEqual((a.status, b.status), ("on tablet", "on tablet"))
        self.assertGreater(a.pages, 1)
        for n in range(1, a.pages + 1):
            self.assertTrue(self.store.page_path(a.id, n).read_bytes().startswith(b"\x89PNG"))

    def test_send_refuses_an_empty_file(self):
        source = Path(self.tmp.name) / "empty.md"
        source.write_text("  \n")
        code, _, err = run("--home", str(self.home), "send", str(source))
        self.assertEqual(code, 1)
        self.assertIn("empty", err)


if __name__ == "__main__":
    unittest.main()

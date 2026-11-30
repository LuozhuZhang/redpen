import io
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from redpen import link
from redpen.link import MachineLink, machine_side
from redpen.store import FAILED, ON_TABLET, REVIEWED, Store

from .helpers import png


def until(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out")


def fake_render(source, title, doc_id):
    if "BROKEN" in source:
        raise link.RenderError("the Markdown did not typeset")
    return [png(), png()]


class LinkTest(unittest.TestCase):
    """Both ends of a link, with a local process in place of `ssh <machine>`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.machine = Store(root / "machine")
        self.hub = Store(root / "hub")
        self.logged = []
        patch = mock.patch.object(link, "render_pages", fake_render)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def connect(self):
        command = [sys.executable, "-m", "redpen", "--home", str(self.machine.home), "_link"]
        self.link = MachineLink(self.hub, "gpu-box.example.om", self.logged.append, command=command)
        self.link.start()
        self.addCleanup(self.link.stop)

    def test_a_document_goes_to_the_hub_and_its_review_comes_back(self):
        sent = self.machine.queue(self.machine.new_id(), "GPU plan", "# GPU plan\n")
        self.connect()

        on_hub = until(lambda: self.hub.exists(sent.id) and self.hub.get(sent.id))
        self.assertEqual((on_hub.status, on_hub.origin, on_hub.pages), (ON_TABLET, "gpu-box.example.om", 2))
        until(lambda: self.machine.get(sent.id).status == ON_TABLET)
        self.assertEqual(self.machine.get(sent.id).pages, 2)

        marked = png(3, 3)
        self.hub.submit_review(sent.id, {1: png(), 2: marked}, [2])
        until(lambda: self.machine.get(sent.id).status == REVIEWED)
        self.assertEqual(self.machine.get(sent.id).ink_pages, [2])
        self.assertEqual(self.machine.page_path(sent.id, 2, reviewed=True).read_bytes(), marked)
        until(lambda: self.hub.get(sent.id).returned)
        self.assertTrue(any("connected" in line for line in self.logged))

    def test_a_document_that_does_not_typeset_fails_on_its_machine(self):
        sent = self.machine.queue(self.machine.new_id(), "Broken", "BROKEN\n")
        self.connect()
        until(lambda: self.machine.get(sent.id).status == FAILED)
        self.assertIn("did not typeset", self.machine.get(sent.id).error)
        self.assertFalse(self.hub.exists(sent.id))

    def test_a_review_waiting_on_the_hub_is_delivered_after_a_reconnect(self):
        sent = self.machine.queue(self.machine.new_id(), "Plan", "# Plan\n")
        # The hub has it and the review, but the machine never heard back.
        self.hub.add(sent.id, "Plan", "# Plan\n", [png()], origin="gpu-box.example.om")
        self.hub.submit_review(sent.id, {1: png()}, [])
        self.connect()
        until(lambda: self.machine.get(sent.id).status == REVIEWED)
        until(lambda: self.hub.get(sent.id).returned)

    def test_a_machine_that_cannot_be_reached_is_retried(self):
        self.link = MachineLink(self.hub, "gone.example.om", self.logged.append,
                                command=[sys.executable, "-c", "import sys; sys.exit('no route to host')"])
        self.link.start()
        self.addCleanup(self.link.stop)
        line = until(lambda: next((l for l in self.logged if "gone" in l), None))
        self.assertIn("cannot connect: no route to host", line)
        self.assertIn("Trying again", line)

    def test_a_machine_without_redpen_says_how_to_install_it(self):
        missing = "import sys; sys.stderr.write('bash: line 1: redpen: command not found\\n'); sys.exit(127)"
        self.link = MachineLink(self.hub, "new-box.om", self.logged.append, command=[sys.executable, "-c", missing])
        self.link.start()
        self.addCleanup(self.link.stop)
        line = until(lambda: next((l for l in self.logged if "new-box" in l), None))
        self.assertIn("redpen is not installed there", line)
        self.assertIn("ssh new-box.om 'curl -fsSL", line)


class MachineSideTest(unittest.TestCase):
    def test_a_bad_message_is_answered_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            inp = io.StringIO('not json\n{"type":"review","id":"20990101-000000-abcd","pages":{}}\n')
            out = io.StringIO()
            machine_side(store, inp, out)
            lines = out.getvalue().splitlines()
            self.assertIn('"type":"hello"', lines[0])
            self.assertIn('"type":"error"', lines[1])


if __name__ == "__main__":
    unittest.main()

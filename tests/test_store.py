import os
import stat
import tempfile
import unittest
from pathlib import Path

from redpen.store import AlreadyReviewed, Store, StoreError, REVIEWED

from .helpers import png


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "home")

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, pages=2):
        doc_id = self.store.new_id()
        return self.store.create(doc_id, "A plan", "# A plan\n", [png() for _ in range(pages)])

    def test_create_then_list_newest_first(self):
        first = self.make()
        second = self.make()
        self.assertEqual([d.id for d in self.store.list()], [second.id, first.id])
        self.assertEqual(self.store.get(first.id).pages, 2)
        self.assertTrue(self.store.page_path(first.id, 2).is_file())
        self.assertEqual(self.store.source_path(first.id).read_text(), "# A plan\n")

    def test_rejects_ids_that_are_not_ids(self):
        for bad in ("../etc", "x", "20261130-185706-FBCD", "20261130-185706-fbcd/.."):
            with self.assertRaises(StoreError):
                self.store.get(bad)

    def test_rejects_pages_that_are_not_png(self):
        with self.assertRaises(StoreError):
            self.store.create(self.store.new_id(), "t", "s", [b"GIF89a"])
        with self.assertRaises(StoreError):
            self.store.create(self.store.new_id(), "t", "s", [])

    def test_page_numbers_are_checked(self):
        doc = self.make(pages=1)
        with self.assertRaises(StoreError):
            self.store.page_path(doc.id, 2)
        with self.assertRaises(StoreError):
            self.store.page_path(doc.id, 0)

    def test_review_saves_every_page_and_the_marked_ones(self):
        doc = self.make(pages=2)
        done = self.store.submit_review(doc.id, {1: png(), 2: png()}, [2, 2])
        self.assertEqual(done.status, REVIEWED)
        self.assertEqual(done.ink_pages, [2])
        self.assertTrue(self.store.page_path(doc.id, 1, reviewed=True).is_file())
        self.assertEqual(self.store.get(doc.id).status, REVIEWED)

    def test_review_needs_all_pages(self):
        doc = self.make(pages=2)
        with self.assertRaises(StoreError):
            self.store.submit_review(doc.id, {1: png()}, [])
        with self.assertRaises(StoreError):
            self.store.submit_review(doc.id, {1: png(), 2: png(), 3: png()}, [])
        with self.assertRaises(StoreError):
            self.store.submit_review(doc.id, {1: png(), 2: png()}, [3])
        with self.assertRaises(StoreError):
            self.store.submit_review(doc.id, {1: png(), 2: b"not a png"}, [])
        self.assertNotEqual(self.store.get(doc.id).status, REVIEWED)

    def test_a_document_is_reviewed_once(self):
        doc = self.make(pages=1)
        self.store.submit_review(doc.id, {1: png()}, [])
        with self.assertRaises(AlreadyReviewed):
            self.store.submit_review(doc.id, {1: png()}, [1])
        self.assertEqual(self.store.get(doc.id).ink_pages, [])

    def test_a_vanished_document_is_skipped(self):
        kept = self.make()
        gone = self.make()
        (self.store.doc_dir(gone.id) / "meta.json").unlink()
        self.assertEqual([d.id for d in self.store.list()], [kept.id])

    def test_an_existing_home_keeps_its_mode(self):
        home = Path(self.tmp.name) / "existing"
        home.mkdir(mode=0o755)
        os.chmod(home, 0o755)
        Store(home).ensure()
        self.assertEqual(stat.S_IMODE(os.stat(home).st_mode), 0o755)

    def test_the_key_is_stable_and_private(self):
        key = self.store.token()
        self.assertGreaterEqual(len(key), 20)
        self.assertEqual(self.store.token(), key)
        mode = stat.S_IMODE(os.stat(self.store.home / "token").st_mode)
        self.assertEqual(mode, 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.store.home).st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()

import base64
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from redpen.server import make_server
from redpen.store import Store

from .helpers import png


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "home")
        self.key = self.store.token()
        self.server = make_server(self.store, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.cookie = f"redpen_key_{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.doc = self.store.add(self.store.new_id(), "A plan", "# A plan\n", [png(), png()])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None, key=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = dict(headers or {})
        if key:
            headers["Cookie"] = f"{self.cookie}={self.key}"
        conn.request(method, path, body=body, headers=headers)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res, data

    def review(self, pages, ink, content_type="application/json"):
        body = json.dumps({
            "pages": [{"n": n, "png": base64.b64encode(data).decode()} for n, data in pages.items()],
            "ink": ink,
        })
        return self.request("POST", f"/api/docs/{self.doc.id}/review", body, {"Content-Type": content_type})

    def test_the_inbox_shows_only_typeset_documents_and_where_they_came_from(self):
        queued = self.store.queue(self.store.new_id(), "Not typeset", "# x\n")
        remote = self.store.add(self.store.new_id(), "Remote", "# r\n", [png()], origin="gpu-box.example.om")
        res, body = self.request("GET", "/api/docs")
        docs = {d["id"]: d for d in json.loads(body)["docs"]}
        self.assertNotIn(queued.id, docs)
        self.assertEqual(docs[remote.id]["from"], "gpu-box")
        self.assertTrue(docs[self.doc.id]["from"])
        res, _ = self.request("GET", f"/api/docs/{queued.id}")
        self.assertEqual(res.status, 404)

    def test_everything_needs_the_key(self):
        res, body = self.request("GET", "/api/docs", key=False)
        self.assertEqual(res.status, 401)
        res, body = self.request("GET", "/", key=False)
        self.assertEqual(res.status, 401)
        self.assertIn(b"Pair this tablet", body)
        res, _ = self.request("GET", f"/api/docs/{self.doc.id}/pages/1.png", key=False)
        self.assertEqual(res.status, 401)
        res, _ = self.request("GET", "/api/docs", headers={"Cookie": f"{self.cookie}=wrong"}, key=False)
        self.assertEqual(res.status, 401)
        res, _ = self.request("GET", "/api/docs", headers={"Cookie": f"redpen_key_1={self.key}"}, key=False)
        self.assertEqual(res.status, 401)
        res, _ = self.request("POST", f"/api/docs/{self.doc.id}/review", "{}",
                              {"Content-Type": "application/json"}, key=False)
        self.assertEqual(res.status, 401)

    def test_the_link_stores_the_key_and_drops_it_from_the_address(self):
        res, _ = self.request("GET", f"/?key={self.key}", key=False)
        self.assertEqual(res.status, 303)
        self.assertEqual(res.getheader("Location"), "/")
        cookie = res.getheader("Set-Cookie")
        self.assertIn(f"{self.cookie}={self.key}", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        res, _ = self.request("GET", "/?key=wrong", key=False)
        self.assertEqual(res.status, 401)

    def test_static_files_need_no_key_and_nothing_else_is_served(self):
        res, _ = self.request("GET", "/static/app.js", key=False)
        self.assertEqual(res.status, 200)
        for path in ("/static/../store.py", "/static/locked.html", "/static/x"):
            res, _ = self.request("GET", path, key=False)
            self.assertEqual(res.status, 404, path)

    def test_other_apps_cookies_do_not_lock_us_out(self):
        for jar in (f'prefs={{"a":1}}; {self.cookie}={self.key}', f"x@y=1; {self.cookie}={self.key}; z"):
            res, _ = self.request("GET", "/api/docs", headers={"Cookie": jar}, key=False)
            self.assertEqual(res.status, 200, jar)

    def test_a_negative_length_is_refused(self):
        res, _ = self.request("POST", f"/api/docs/{self.doc.id}/review", None,
                              {"Content-Type": "application/json", "Content-Length": "-1"})
        self.assertEqual(res.status, 413)

    def test_lists_and_serves_documents(self):
        res, body = self.request("GET", "/api/docs")
        self.assertEqual(res.status, 200)
        self.assertEqual([d["id"] for d in json.loads(body)["docs"]], [self.doc.id])
        res, body = self.request("GET", f"/api/docs/{self.doc.id}/pages/2.png")
        self.assertEqual(res.status, 200)
        self.assertEqual(res.getheader("Content-Type"), "image/png")
        self.assertEqual(body, png())
        for path in (f"/api/docs/{self.doc.id}/pages/3.png", "/api/docs/nope",
                     f"/api/docs/{self.doc.id}/review/1.png"):
            res, _ = self.request("GET", path)
            self.assertEqual(res.status, 404, path)

    def test_review_round_trip(self):
        marked = png(3, 3)
        res, body = self.review({1: png(), 2: marked}, [2])
        self.assertEqual(res.status, 200, body)
        self.assertEqual(json.loads(body)["ink_pages"], [2])
        res, body = self.request("GET", f"/api/docs/{self.doc.id}/review/2.png")
        self.assertEqual(body, marked)
        res, body = self.review({1: png(), 2: png()}, [])
        self.assertEqual(res.status, 409)

    def test_bad_reviews_are_refused(self):
        res, _ = self.review({1: png(), 2: png()}, [], content_type="text/plain")
        self.assertEqual(res.status, 415)
        res, _ = self.review({1: png()}, [])
        self.assertEqual(res.status, 400)
        res, _ = self.review({1: png(), 2: b"GIF89a"}, [])
        self.assertEqual(res.status, 400)
        res, _ = self.request("POST", f"/api/docs/{self.doc.id}/review", '{"pages": [{"n": 1, "png": "%%"}]}',
                              {"Content-Type": "application/json"})
        self.assertEqual(res.status, 400)
        res, _ = self.request("POST", f"/api/docs/{self.doc.id}/review", "not json",
                              {"Content-Type": "application/json"})
        self.assertEqual(res.status, 400)
        self.assertEqual(self.store.get(self.doc.id).status, "on tablet")


if __name__ == "__main__":
    unittest.main()

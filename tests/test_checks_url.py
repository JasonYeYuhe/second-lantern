"""P4 and P5: the url check against a local server that misbehaves."""

import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend.checks import check_url, run_check
from backend.model import validate_claim


class Misbehaving(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):  # quiet
        pass

    def _send(self, status, ctype, body, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


    def do_GET(self):
        p = self.path
        try:
            if p == "/ok":
                self._send(200, "application/json", b'{"ok": true, "board": {"count": 3}}')
            elif p == "/404html":
                self._send(404, "text/html", b"<html><body>Not found \x00\x07 <script>x</script></body></html>")
            elif p == "/wrongtype":
                self._send(200, "text/html", b'{"ok": true}')
            elif p == "/badjson":
                self._send(200, "application/json", b'{"ok": tru')
            elif p == "/deepjson":
                self._send(200, "application/json", b"[" * 30000)
            elif p == "/timeout":
                time.sleep(4)
                self._send(200, "text/plain", b"late")
            elif p == "/huge":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                chunk = b"A" * 65536
                for _ in range(2000):  # 128 MiB if nobody stops us
                    self.wfile.write(chunk)
            elif p == "/drip":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.2)
            elif p == "/loop-a":
                self._send(302, "text/plain", b"", {"Location": "/loop-b"})
            elif p == "/loop-b":
                self._send(302, "text/plain", b"", {"Location": "/loop-a"})
            elif p.startswith("/chain/"):
                n = int(p.rsplit("/", 1)[1])
                self._send(302, "text/plain", b"", {"Location": f"/chain/{n + 1}"})
            elif p == "/elsewhere":
                self._send(302, "text/plain", b"", {"Location": "http://example.invalid/"})
            elif p == "/redirect-ok":
                self._send(301, "text/plain", b"", {"Location": "/ok"})
            elif p == "/reset":
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
                self.connection.close()
            elif p == "/garbage":
                self.wfile.write(b"\x16\x03\x01 this is not http\r\n\r\n")
            elif p == "/headerdrip":
                self.wfile.write(b"HTTP/1.0 200 OK\r\n")
                for _ in range(100):
                    self.wfile.write(b"X-A: b\r\n")
                    self.wfile.flush()
                    time.sleep(0.2)
            else:
                self._send(404, "text/plain", b"nope")
        except (BrokenPipeError, ConnectionResetError):
            pass


class UrlChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Misbehaving)
        cls.server.daemon_threads = True
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def url(self, path, **spec):
        return {"url": f"http://127.0.0.1:{self.port}{path}", "expectStatus": 200, **spec}

    def test_ok_json(self):
        r = check_url(self.url("/ok", expectContentType="json", expectJson=True,
                               jsonField="board.count", jsonEquals="3"), 1.0)
        self.assertTrue(r.ok, r.summary)
        self.assertEqual(r.facts["status"], 200)

    def test_json_field_missing_or_different(self):
        self.assertFalse(check_url(self.url("/ok", jsonField="board.nothing"), 1.0).ok)
        self.assertFalse(check_url(self.url("/ok", jsonField="board.count", jsonEquals="4"), 1.0).ok)

    def test_404_with_html(self):
        r = check_url(self.url("/404html"), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("status 404", r.summary)
        self.assertNotIn("\x00", r.snippet)
        self.assertNotIn("\x07", r.snippet)

    def test_wrong_content_type(self):
        r = check_url(self.url("/wrongtype", expectContentType="application/json"), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("content type", r.summary)

    def test_bad_json(self):
        r = check_url(self.url("/badjson", expectJson=True), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("not valid JSON", r.summary)

    def test_deep_json_does_not_crash(self):
        r = check_url(self.url("/deepjson", expectJson=True), 1.0)
        self.assertFalse(r.ok)

    def test_timeout(self):
        t = time.monotonic()
        r = check_url(self.url("/timeout"), 1.0, timeout=0.7)
        self.assertFalse(r.ok)
        self.assertLess(time.monotonic() - t, 2.0)

    def test_huge_body_is_capped(self):
        t = time.monotonic()
        r = check_url(self.url("/huge", expectStatus=200), 1.0, max_bytes=65536)
        self.assertLessEqual(r.facts["bytes"], 65536)
        self.assertTrue(r.facts["truncated"])
        self.assertLess(time.monotonic() - t, 5.0)

    def test_slow_body_stops_at_deadline(self):
        t = time.monotonic()
        r = check_url(self.url("/drip"), 1.0, timeout=1.0)
        self.assertFalse(r.ok)
        self.assertLess(time.monotonic() - t, 2.5)

    def test_slow_headers_stop_at_deadline(self):
        t = time.monotonic()
        r = check_url(self.url("/headerdrip"), 1.0, timeout=1.0)
        self.assertFalse(r.ok)
        self.assertLess(time.monotonic() - t, 2.5)

    def test_redirect_loop(self):
        r = check_url(self.url("/loop-a", followRedirects=True), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("redirect", r.summary)

    def test_long_redirect_chain(self):
        r = check_url(self.url("/chain/0", followRedirects=True), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("more than 5", r.summary)

    def test_redirect_not_followed_by_default(self):
        r = check_url(self.url("/redirect-ok"), 1.0)
        self.assertFalse(r.ok)
        self.assertEqual(r.facts["status"], 301)
        self.assertTrue(check_url(self.url("/redirect-ok", expectStatus=301), 1.0).ok)

    def test_redirect_followed_on_same_host_only(self):
        self.assertTrue(check_url(self.url("/redirect-ok", followRedirects=True), 1.0).ok)
        r = check_url(self.url("/elsewhere", followRedirects=True), 1.0)
        self.assertFalse(r.ok)
        self.assertIn("another host", r.summary)

    def test_reset_and_garbage_and_closed_port(self):
        for path in ("/reset", "/garbage"):
            claim, errors = validate_claim({"project": "p", "text": "t", "type": "url",
                                            "spec": {"url": f"http://127.0.0.1:{self.port}{path}"}})
            self.assertEqual(errors, [])
            self.assertFalse(run_check(claim, 1.0).ok, path)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        free = sock.getsockname()[1]
        sock.close()
        claim, _ = validate_claim({"project": "p", "text": "t", "type": "url",
                                   "spec": {"url": f"http://127.0.0.1:{free}/"}})
        r = run_check(claim, 1.0)
        self.assertFalse(r.ok)
        self.assertIn("could not connect", r.summary)

    def test_bad_host_never_raises(self):
        claim, _ = validate_claim({"project": "p", "text": "t", "type": "url",
                                   "spec": {"url": "http://no-such-host.invalid/"}})
        self.assertFalse(run_check(claim, 1.0).ok)

    def test_head(self):
        r = check_url({"url": f"http://127.0.0.1:{self.port}/ok", "method": "HEAD", "expectStatus": 501}, 1.0)
        self.assertEqual(r.facts["status"], 501)  # the test server has no HEAD: still a total answer

    def test_random_garbage_specs_never_raise(self):
        import random
        rng = random.Random(7)
        paths = ["/ok", "/404html", "/wrongtype", "/badjson", "/reset", "/garbage", "/nothing"]
        for _ in range(40):
            spec = {"url": f"http://127.0.0.1:{self.port}{rng.choice(paths)}",
                    "expectStatus": rng.choice([200, 404, 500]),
                    "expectJson": rng.random() < 0.5}
            claim, errors = validate_claim({"project": "p", "text": "t", "type": "url", "spec": spec})
            self.assertEqual(errors, [])
            result = run_check(claim, 5.0)
            self.assertIsInstance(result.ok, bool)


if __name__ == "__main__":
    unittest.main()

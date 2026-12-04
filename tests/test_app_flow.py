"""End to end inside one process: routes, store, timer and notification, with a fake gateway.

Needs aiohttp, which the Kiro Crew gateway ships. Skipped where it is missing.
"""

import asyncio
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
except ImportError:  # pragma: no cover
    web = None

from backend import routes, runtime
from backend.hooks import on_shutdown, on_startup
from backend.model import ClaimState, make_result, validate_claim
from backend.store import Store

PUSHES = []
STATE = {"up": True}


class Target(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        code = 200 if STATE["up"] else 404
        body = b'{"ok": true}' if STATE["up"] else b"<html>gone</html>"
        self.send_response(code)
        self.send_header("Content-Type", "application/json" if STATE["up"] else "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FakeGateway(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        PUSHES.append((self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(n))))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class Ctx:
    def __init__(self, data_dir, origin):
        self.data_dir = data_dir
        self._origin = origin
        self.owner = True

    def gateway_origin(self):
        return self._origin

    async def app_token(self):
        return "tok"

    async def require_owner(self, request, op):
        if request.headers.get("X-Owner") == "1":
            return None
        return web.json_response({"code": "owner_only"}, status=403)


@unittest.skipIf(web is None, "aiohttp is not installed")
class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        runtime.reset_for_tests()
        PUSHES.clear()
        STATE["up"] = True
        self.target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
        self.gateway = ThreadingHTTPServer(("127.0.0.1", 0), FakeGateway)
        for s in (self.target, self.gateway):
            s.daemon_threads = True
            threading.Thread(target=s.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.ctx = Ctx(Path(self.tmp.name), f"http://127.0.0.1:{self.gateway.server_address[1]}")
        await on_startup(self.ctx)
        app = web.Application()
        for r in routes.register_routes(self.ctx):
            async def h(request, _h=r.handler):
                return await _h(request, self.ctx)
            app.router.add_route(r.method, "/api/apps/second-lantern" + r.path, h)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await on_shutdown(self.ctx)
        self.target.shutdown()
        self.gateway.shutdown()
        self.tmp.cleanup()

    def claim(self):
        return {"project": "demo", "text": "The API is live", "type": "url",
                "spec": {"url": f"http://127.0.0.1:{self.target.server_address[1]}/api", "expectJson": True}}

    async def test_owner_only_writes(self):
        r = await self.client.post("/api/apps/second-lantern/claims", json=self.claim())
        self.assertEqual(r.status, 403)
        r = await self.client.post("/api/apps/second-lantern/claims", json=self.claim(), headers={"X-Owner": "1"})
        self.assertEqual(r.status, 201)
        r = await self.client.post("/api/apps/second-lantern/check", json={})
        self.assertEqual(r.status, 403)
        r = await self.client.delete("/api/apps/second-lantern/claims/abc", headers={"X-Owner": "1"})
        self.assertEqual(r.status, 404)

    async def test_bad_claims_are_refused(self):
        for patch in ({"type": "shell"}, {"spec": {"url": "file:///etc/passwd"}}, {"interval": 1}):
            r = await self.client.post("/api/apps/second-lantern/claims", json={**self.claim(), **patch},
                                       headers={"X-Owner": "1"})
            self.assertEqual(r.status, 400, patch)
        r = await self.client.post("/api/apps/second-lantern/claims", data=b"{not json", headers={"X-Owner": "1"})
        self.assertEqual(r.status, 400)
        r = await self.client.post("/api/apps/second-lantern/claims", data=b"x" * 70000, headers={"X-Owner": "1"})
        self.assertEqual(r.status, 413)

    async def test_true_then_false_notifies_once(self):
        h = {"X-Owner": "1"}
        r = await self.client.post("/api/apps/second-lantern/claims", json=self.claim(), headers=h)
        claim_id = (await r.json())["id"]
        view = await (await self.client.post("/api/apps/second-lantern/check", json={"id": claim_id}, headers=h)).json()
        self.assertEqual(view["claims"][0]["status"], "true")
        self.assertEqual(view["counts"]["true"], 1)

        STATE["up"] = False
        for _ in range(3):
            view = await (await self.client.post("/api/apps/second-lantern/check", json={"id": claim_id}, headers=h)).json()
        self.assertEqual(view["claims"][0]["status"], "false")
        self.assertIsNotNone(view["claims"][0]["lastOk"])  # the last good evidence is kept

        store = runtime.get_store()
        self.assertEqual(len(store.pending_notifications()), 1)
        # drive the timer's delivery step the way the loop does
        await asyncio.to_thread(runtime.scheduler.tick)
        pushes = [p for p in PUSHES if p[0] == "/api/notifications/push"]
        self.assertGreaterEqual(len(pushes), 1)
        self.assertEqual(pushes[0][1], "Bearer tok")
        self.assertEqual(pushes[0][2]["channel"], "alerts")
        self.assertIn("The API is live", pushes[0][2]["body"])
        before = len(PUSHES)
        await asyncio.to_thread(runtime.scheduler.tick)
        self.assertEqual(len(PUSHES), before)  # delivered once, nothing pending any more
        self.assertEqual(store.pending_notifications(), [])

    async def test_state_survives_restart(self):
        h = {"X-Owner": "1"}
        r = await self.client.post("/api/apps/second-lantern/claims", json=self.claim(), headers=h)
        claim_id = (await r.json())["id"]
        await self.client.post("/api/apps/second-lantern/check", json={"id": claim_id}, headers=h)
        again = Store(Path(self.tmp.name))
        view = again.view()
        self.assertEqual(view["claims"][0]["status"], "true")

    async def test_agent_tool_hides_bodies(self):
        h = {"X-Owner": "1"}
        c = {**self.claim()}
        STATE["up"] = False
        await self.client.post("/api/apps/second-lantern/claims", json=c, headers=h)
        r = await self.client.post("/api/apps/second-lantern/agent-tools",
                                   json={"tool": "second_lantern_state", "arguments": {"refresh": True, "project": "demo"}})
        data = await r.json()
        self.assertFalse(data["allTrue"])
        self.assertEqual(data["claims"][0]["status"], "false")
        self.assertNotIn("gone", json.dumps(data))  # the 404 body is not handed to the agent
        r = await self.client.post("/api/apps/second-lantern/agent-tools", json={"tool": "other"})
        self.assertEqual(r.status, 400)
        empty = await (await self.client.post("/api/apps/second-lantern/agent-tools",
                                              json={"tool": "second_lantern_state", "arguments": {"project": "none"}})).json()
        self.assertFalse(empty["allTrue"])

    async def test_hand_edit_of_claims_is_picked_up(self):
        store = runtime.get_store()
        self.assertEqual(store.view()["claims"], [])
        claim, _ = validate_claim(self.claim())
        (Path(self.tmp.name) / "claims.json").write_text(json.dumps({"claims": [claim.to_json()]}))
        await asyncio.to_thread(runtime.scheduler.tick)  # reloads, then checks the new claim
        view = store.view()
        self.assertEqual(len(view["claims"]), 1)
        self.assertEqual(view["claims"][0]["status"], "true")

    async def test_damaged_files_do_not_stop_the_app(self):
        (Path(self.tmp.name) / "claims.json").write_text("{broken")
        (Path(self.tmp.name) / "states.json").write_text("[]")
        store = Store(Path(self.tmp.name))
        self.assertEqual(store.view()["claims"], [])


if __name__ == "__main__":
    unittest.main()

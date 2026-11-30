"""Public-reader network boundaries and durable late-delivery HTTP contracts."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations"))
from astrbot_plugin_qpet import safe_http as http
from astrbot_plugin_qpet.delayed_delivery import DeliveryOutbox, _read_confined, trusted_session

TOKEN = "fixture-token-0123456789abcdef0123456789abcdef"
SESSION = "qpet-public-test"
DELIVERY = "astr-late-" + "1" * 32


class PublicReaderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = web.Application()
        app.router.add_get("/{path:.*}", self.serve)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self.requests = []

    async def asyncTearDown(self):
        await self.runner.cleanup()

    async def serve(self, request):
        self.requests.append(request.path)
        self.assertNotIn("Authorization", request.headers)
        self.assertNotIn("Cookie", request.headers)
        if request.path == "/private":
            raise web.HTTPFound("http://127.0.0.1/private-secret")
        if request.path == "/redirect":
            raise web.HTTPFound("https://reader.example/doc")
        if request.path == "/binary":
            return web.Response(body=b"binary", content_type="application/octet-stream")
        if request.path == "/compressed":
            return web.Response(body=b"not-decoded", headers={"Content-Encoding": "gzip"}, content_type="text/plain")
        if request.path == "/large":
            return web.Response(text="x" * 1025)
        return web.Response(text="<title>Public fixture</title><h1>Visible result</h1><script>do not execute</script>", content_type="text/html")

    def local_network(self):
        # The production DNS validation and pinning are tested separately.
        # This test-only connector maps the already pinned public address to a
        # loopback fixture while exercising the real aiohttp client and parser.
        original = http._PinnedResolver
        port = self.port
        class FixtureResolver(original):
            async def resolve(self, host, port=0, family=socket.AF_INET):
                rows = await super().resolve(host, port, family)
                for row in rows:
                    row.update(host="127.0.0.1", port=port_number, family=socket.AF_INET)
                return rows
        port_number = port
        return patch.object(http, "_PinnedResolver", FixtureResolver)

    async def test_public_reader_preserves_source_and_drops_script(self):
        with patch.object(http, "resolve_public", AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)])), self.local_network():
            result = await http.read_public_document("http://reader.example/doc")
        self.assertTrue(result["ok"])
        self.assertEqual(result["sources"][0]["url"], "http://reader.example/doc")
        self.assertEqual(result["sources"][0]["title"], "Public fixture")
        self.assertIn("Visible result", result["content"])
        self.assertNotIn("do not execute", result["content"])
        self.assertEqual(self.requests, ["/doc"])

    async def test_private_redirect_is_rejected_before_second_connection(self):
        with patch.object(http, "resolve_public", AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)])), self.local_network():
            with self.assertRaises(ValueError):
                await http.read_public_document("http://reader.example/private")
        self.assertEqual(self.requests, ["/private"])

    async def test_body_type_encoding_and_size_are_enforced(self):
        with patch.object(http, "resolve_public", AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)])), self.local_network():
            for path in ("binary", "compressed", "large"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    await http.fetch_public("http://reader.example/" + path, limit=1024)

    async def test_dns_private_answers_and_rebinding_are_rejected(self):
        loop = asyncio.get_running_loop()
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]
        with patch.object(loop, "getaddrinfo", AsyncMock(side_effect=[public, private])) as dns:
            addresses = await http.resolve_public("reader.example", 80)
            pinned = http._PinnedResolver("reader.example", addresses)
            self.assertEqual((await pinned.resolve("reader.example", 80))[0]["host"], "93.184.216.34")
            self.assertEqual(dns.await_count, 1, "Pinned connector must not perform a second DNS lookup")
            with self.assertRaises(ValueError):
                await http.resolve_public("reader.example", 80)
        with patch.object(loop, "getaddrinfo", AsyncMock(return_value=public + private)), self.assertRaises(ValueError):
            await http.resolve_public("reader.example", 80)

    async def test_url_rejects_private_network_credentials_and_non_http(self):
        urls = ["http://127.0.0.1/", "http://10.0.0.1/", "http://169.254.169.254/", "http://[::1]/",
                "http://[::ffff:127.0.0.1]/", "http://224.0.0.1/", "http://localhost/", "http://a.local/",
                "http://user:pass@example.com/", "file:///etc/passwd", "http://example.com:8317/", "http://example.com/\n"]
        for url in urls:
            with self.subTest(url=url), self.assertRaises(ValueError):
                http.public_url(url)
        self.assertEqual(http.github_resource("https://github.com/example/project.git"), "https://api.github.com/repos/example/project")


class DelayedOutboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.posts = []
        self.receipts = {}
        self.post_http = 200
        self.delivery_status = "sent"
        self.action_receipts = None
        self.receipt_progress = {}
        self.key_id = "fixture-key"
        app = web.Application()
        app.router.add_post("/bridge/v1/astrbot/deliveries", self.post)
        app.router.add_get("/bridge/v1/astrbot/deliveries/{id}", self.get)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.home = "http://127.0.0.1:" + str(site._server.sockets[0].getsockname()[1])
        self.directory = Path(self.tmp.name) / "queue"
        self.outbox = await self.open_box()

    async def open_box(self):
        box = DeliveryOutbox(self.directory, lambda: (self.home, TOKEN, self.key_id))
        await box.start()
        await box.close()  # Deterministic attempts; restart loading remains real.
        return box

    async def asyncTearDown(self):
        await self.outbox.close()
        await self.runner.cleanup()
        self.tmp.cleanup()

    async def post(self, request):
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        body = await request.json()
        self.posts.append(body)
        self.assertEqual(body["sessionId"], SESSION)
        self.receipts[body["deliveryId"]] = {"ok": True, "status": self.delivery_status,
            "receipt": None, "receipts": self.action_receipts, **self.receipt_progress}
        return web.json_response(self.receipts[body["deliveryId"]], status=self.post_http)

    async def get(self, request):
        self.assertEqual(request.headers.get("Authorization"), "Bearer " + TOKEN)
        self.assertEqual(request.query.get("sessionId"), SESSION)
        return web.json_response(self.receipts.get(request.match_info["id"], {"ok": True, "status": "not_found"}))

    async def enqueue(self):
        await self.outbox.enqueue(SESSION, self.key_id, DELIVERY, [{"type": "text", "data": {"text": "scheduled reply"}}])
        return self.outbox.entries[DELIVERY]

    async def test_lost_ack_reconciles_receipt_without_duplicate_send(self):
        entry = await self.enqueue()
        self.post_http = 503  # Q-PET accepted, but the caller did not get an ACK.
        await self.outbox._attempt(entry)
        self.assertEqual(entry["status"], "verifying")
        self.outbox = await self.open_box()
        restored = self.outbox.entries[DELIVERY]
        await self.outbox._attempt(restored)
        self.assertEqual(restored["status"], "sent")
        self.assertEqual(len(self.posts), 1)
        self.assertNotIn("body", restored)

    async def test_unknown_receipt_reuses_same_id_and_payload(self):
        entry = await self.enqueue()
        entry["status"] = "submitting"
        self.outbox._save(entry)
        self.outbox = await self.open_box()
        restored = self.outbox.entries[DELIVERY]
        self.assertEqual(restored["status"], "verifying")
        await self.outbox._attempt(restored)
        self.assertEqual(restored["status"], "sent")
        self.assertEqual(self.posts[0]["deliveryId"], DELIVERY)

    async def test_file_ack_reconciles_and_preserves_file_identity_after_restart(self):
        segments = [{"type": "file", "data": {"file": "base64://cmVwb3J0", "name": "report.txt"}}]
        self.action_receipts = [{"action": "upload_private_file", "status": "sent",
            "fileId": "private-file-fixture", "messageId": None, "name": "report.txt"}]
        self.receipt_progress = {"fileReceipts": self.action_receipts, "completedActions": 1, "totalActions": 1}
        await self.outbox.enqueue(SESSION, self.key_id, DELIVERY, segments)
        self.post_http = 503
        await self.outbox._attempt(self.outbox.entries[DELIVERY])
        self.assertEqual(self.outbox.entries[DELIVERY]["status"], "verifying")
        self.outbox = await self.open_box()
        restored = self.outbox.entries[DELIVERY]
        await self.outbox._attempt(restored)
        self.assertEqual(restored["status"], "sent")
        self.assertIsNone(restored["receipt"]["receipt"])
        self.assertEqual(restored["receipt"]["receipts"], self.action_receipts)
        self.assertEqual(restored["receipt"]["fileReceipts"], self.action_receipts)
        self.assertEqual(restored["receipt"]["completedActions"], 1)
        self.assertEqual(restored["receipt"]["totalActions"], 1)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0]["segments"], segments)
        self.assertNotIn("body", restored)
        self.outbox = await self.open_box()
        self.assertEqual(self.outbox.entries[DELIVERY]["receipt"]["receipts"], self.action_receipts)

    async def test_partial_file_progress_remains_terminal_after_restart(self):
        confirmed = {"action": "upload_private_file", "status": "sent", "fileId": "confirmed-part", "name": "report.txt"}
        self.action_receipts = [confirmed, {"action": "send_private_msg", "status": "unknown"}]
        self.receipt_progress = {"fileReceipts": [confirmed], "completedActions": 1, "totalActions": 3}
        self.delivery_status = "uncertain"
        await self.outbox.enqueue(SESSION, self.key_id, DELIVERY, [
            {"type": "file", "data": {"file": "base64://cmVwb3J0", "name": "report.txt"}},
            {"type": "text", "data": {"text": "caption"}},
            {"type": "file", "data": {"file": "base64://bGF0ZXI=", "name": "later.txt"}},
        ])
        entry = self.outbox.entries[DELIVERY]
        await self.outbox._attempt(entry)
        self.assertEqual(entry["status"], "uncertain")
        self.outbox = await self.open_box()
        restored = self.outbox.entries[DELIVERY]
        await self.outbox._attempt(restored)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(restored["receipt"]["receipts"], self.action_receipts)
        self.assertEqual(restored["receipt"]["fileReceipts"], [confirmed])
        self.assertEqual(restored["receipt"]["completedActions"], 1)
        self.assertEqual(restored["receipt"]["totalActions"], 3)
        self.assertNotIn("body", restored)

    async def test_uncertain_is_terminal_and_owner_rotation_cannot_redirect(self):
        self.delivery_status = "uncertain"
        entry = await self.enqueue()
        await self.outbox._attempt(entry)
        self.assertEqual(entry["status"], "uncertain")
        self.outbox = await self.open_box()
        await self.outbox._attempt(self.outbox.entries[DELIVERY])
        self.assertEqual(len(self.posts), 1)
        ident = "astr-late-" + "2" * 32
        await self.outbox.enqueue(SESSION, self.key_id, ident, [{"type": "text", "data": {"text": "other"}}])
        self.key_id = "new-owner"
        await self.outbox._attempt(self.outbox.entries[ident])
        self.assertEqual(self.outbox.entries[ident]["status"], "failed")
        self.assertEqual(len(self.posts), 1)

    async def test_same_delivery_id_requires_same_body(self):
        entry = await self.enqueue()
        with self.assertRaises(ValueError):
            await self.outbox.enqueue(SESSION, self.key_id, DELIVERY, [{"type": "text", "data": {"text": "changed"}}])
        self.assertEqual(entry["status"], "pending")

    async def test_trusted_owner_and_managed_media_boundaries(self):
        self.assertEqual(trusted_session("webchat!api_key:fixture-key!" + SESSION, "fixture-key"), SESSION)
        for value in ("webchat!api_key:someone-else!" + SESSION, "webchat!api_key:fixture-key!other", "webchat!api_key:fixture-key!qpet-../escape"):
            with self.assertRaises(ValueError):
                trusted_session(value, "fixture-key")
        allowed = Path(self.tmp.name) / "attachments"
        allowed.mkdir()
        file = allowed / "image.png"
        file.write_bytes(b"image fixture")
        self.assertEqual(_read_confined(str(file), (allowed,)), b"image fixture")
        private = Path(self.tmp.name) / "config.json"
        private.write_text("private fixture", encoding="utf-8")
        with self.assertRaises(ValueError):
            _read_confined(str(private), (allowed,))
        try:
            (allowed / "escape.png").symlink_to(private)
        except (OSError, NotImplementedError):
            return
        with self.assertRaises(ValueError):
            _read_confined(str(allowed / "escape.png"), (allowed,))


if __name__ == "__main__":
    unittest.main()

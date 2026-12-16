"""Offline coverage of navigation acknowledgements at the Fleet REST boundary."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import tesla
from app.services.errors import ServiceError


class NavigationTransportTests(unittest.IsolatedAsyncioTestCase):
    stop = {"name": "A", "lat": 30, "lon": 120}

    def setUp(self):
        self.settings = {"TESLA_VIN": "test-vin", "TESLA_ACCESS_TOKEN": "test-secret"}
        settings = patch.object(tesla, "get_setting", side_effect=self.settings.get)
        settings.start()
        self.addCleanup(settings.stop)
        self.responses = []
        self.requests = []
        transport = httpx.MockTransport(self.handle)
        client = httpx.AsyncClient
        clients = patch.object(tesla.httpx, "AsyncClient", side_effect=lambda **kw: client(transport=transport, **kw))
        clients.start()
        self.addCleanup(clients.stop)

    def handle(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def test_preflight_and_auth_failure_never_send_navigation(self):
        with patch.object(tesla, "_refresh_access_token", AsyncMock(side_effect=ServiceError("expired"))):
            for field in ("TESLA_VIN", "TESLA_ACCESS_TOKEN"):
                with patch.dict(self.settings, {field: ""}):
                    result = await tesla.start_navigation([self.stop])
                    self.assertEqual(result["failure_kind"], "not_sent")
                    self.assertNotIn("http_status", result)
        self.assertFalse(self.requests)

    async def test_http_and_business_results_are_classified_without_replaying(self):
        for response, kind in (
            (httpx.Response(403), "rejected"),
            (httpx.Response(429), "rejected"),
            (httpx.Response(408), "unknown"),
            (httpx.Response(503), "unknown"),
            (httpx.Response(200, json={"response": {"result": False}}), "rejected"),
            (httpx.Response(200, json={"error": "denied"}), "rejected"),
            (httpx.Response(200, json={"response": {"reason": "denied"}}), "unknown"),
            (httpx.Response(200, json={}), "unknown"),
            (httpx.Response(200, json=[]), "unknown"),
            (httpx.Response(200, content=b"bad json"), "unknown"),
            (httpx.Response(204), "unknown"),
        ):
            with self.subTest(response=response, kind=kind), \
                    patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
                self.responses.append(response)
                count = len(self.requests)
                result = await tesla.start_navigation([self.stop])
                self.assertEqual(result["failure_kind"], kind)
                self.assertEqual(result["http_status"], response.status_code)
                self.assertEqual(len(self.requests) - count, 1)
                self.assertNotIn("test-secret", str(result))

    async def test_timeout_after_first_stop_keeps_accepted_prefix(self):
        self.responses = [httpx.Response(200, json={"response": {"result": True}}),
                          httpx.ReadTimeout("test-secret")]
        result = await tesla.start_navigation([self.stop] * 3)
        self.assertEqual(result["failure_kind"], "unknown")
        self.assertEqual(result["failed_order"], 2)
        self.assertEqual([s["order"] for s in result["sent"]], [1])
        self.assertNotIn("http_status", result)
        self.assertNotIn("test-secret", str(result))
        self.assertEqual(len(self.requests), 2)

    async def test_login_takeover_during_refresh_does_not_start_another_post(self):
        active = True
        async def takeover(old):
            nonlocal active
            active = False
            return "new"
        marker = tesla.navigation_owner.set(lambda:active)
        self.responses = [httpx.Response(401)]
        try:
            with patch.object(tesla, "_refresh_access_token", takeover):
                result = await tesla.start_navigation([self.stop])
        finally:
            tesla.navigation_owner.reset(marker)
        self.assertEqual(result["failure_kind"], "not_sent")
        self.assertEqual(len(self.requests), 1)

    async def test_401_only_applies_until_second_request_starts(self):
        self.responses = [httpx.Response(401), httpx.Response(401), httpx.ReadTimeout("timeout")]
        with patch.object(tesla, "_refresh_access_token", AsyncMock(side_effect=[ServiceError("expired"), "new"])):
            rejected = await tesla.start_navigation([self.stop])
            self.assertEqual((rejected["failure_kind"], rejected["http_status"]), ("rejected", 401))
            unknown = await tesla.start_navigation([self.stop])
            self.assertEqual(unknown["failure_kind"], "unknown")
            self.assertNotIn("http_status", unknown)
        self.assertEqual(len(self.requests), 3)

    async def test_unclassified_errors_and_missing_ack_are_unknown(self):
        with patch.object(tesla, "call_command", AsyncMock(side_effect=[
                ServiceError("HTTP 403"), None, RuntimeError("test-secret"), asyncio.CancelledError()])):
            for _ in range(3):
                result = await tesla.start_navigation([self.stop])
                self.assertEqual(result["failure_kind"], "unknown")
                self.assertNotIn("http_status", result)
                self.assertNotIn("test-secret", str(result))
            with self.assertRaises(asyncio.CancelledError):
                await tesla.start_navigation([self.stop])
        self.assertIsNone(tesla._navigation_attempt.get())

    async def test_success_shape_unchanged(self):
        self.responses = [httpx.Response(200, json={"response": {"result": True}})]
        result = await tesla.start_navigation([self.stop])
        self.assertEqual(result, {"ok": True, "sent": [
            {"order": 1, "name": "A", "result": {"ok": True, "response": {"result": True}}}
        ]})

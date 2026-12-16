from __future__ import annotations

import asyncio
import json
import os
import ssl
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.services import baidu_map, home_assistant, router_engine, tesla, tesla_fleet
from app.services.errors import ServiceError

RealClient = httpx.AsyncClient


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "TESLA_PROXY_URL": "https://proxy.example",
            "TESLA_VIN": "TESTVIN12345678901",
            "TESLA_ACCESS_TOKEN": "old-access",
            "TESLA_CLIENT_ID": "test-client",
            "TESLA_REFRESH_TOKEN": "old-refresh",
            "TESLA_AUTH_URL": "https://auth.example/token",
            "OPENAI_BASE_URL": "https://openai.example/v1",
            "OPENAI_API_KEY": "test-key",
            "BAIDU_MAP_AK": "secret-map-key",
            "HA_URL": "https://ha.example",
            "HA_TOKEN": "test-ha-token",
            "HA_GATE_ENTITY": "cover.gate",
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        tesla._refresh_lock = None
        self.log = patch.object(router_engine.log_bus, "emit", new_callable=AsyncMock)
        self.emit = self.log.start()
        self.addCleanup(self.log.stop)

    async def test_live_rest_reuses_client_and_never_rotates_during_early_read(self):
        from app.services.voice_actions import read_vehicle
        requests = []
        def handler(req):
            requests.append(req)
            return httpx.Response(401)
        self.transport(handler)
        with patch.object(tesla, "_refresh_access_token", new_callable=AsyncMock) as refresh:
            async with tesla.live_rest_session():
                client = tesla._live_rest.get()
                flag = tesla.early_read.set(True)
                try:
                    self.assertIsNone(await read_vehicle("climate"))
                    self.assertIsNone(await read_vehicle("battery"))
                    with self.assertRaises(ServiceError):
                        await tesla.call_command("door_lock", {})
                finally:
                    tesla.early_read.reset(flag)
                self.assertEqual(httpx.AsyncClient.call_count, 1)
                self.assertEqual([req.method for req in requests], ["GET","GET"])
                refresh.assert_not_awaited()
            self.assertTrue(client.is_closed)
            self.assertIsNone(tesla._live_rest.get())

    def transport(self, handler):
        transport = httpx.MockTransport(handler)
        factory = patch("httpx.AsyncClient", side_effect=lambda **kw: RealClient(transport=transport, **kw))
        factory.start()
        self.addCleanup(factory.stop)

    async def test_tesla_http_error_cannot_be_success(self):
        self.transport(lambda req: httpx.Response(503, json={"error": "unavailable"}))
        with self.assertRaisesRegex(ServiceError, "HTTP 503"):
            await tesla.call_command("door_lock")

    async def test_tesla_business_rejection_cannot_be_success(self):
        self.transport(lambda req: httpx.Response(200, json={"response": {"result": False, "reason": "vehicle unavailable"}}))
        with self.assertRaisesRegex(ServiceError, "vehicle unavailable"):
            await tesla.call_command("door_lock")

    async def test_tesla_error_data_is_not_empty_vehicle_data(self):
        self.transport(lambda req: httpx.Response(200, json={"error": "denied"}))
        with self.assertRaises(ServiceError):
            await tesla.get_location_and_battery()

    async def test_missing_battery_range_is_not_reported_as_zero(self):
        self.transport(lambda req: httpx.Response(200, json={"response": {"drive_state": {"latitude": 30, "longitude": 120}}}))
        result = await tesla.get_location_and_battery()
        self.assertIsNone(result["battery_range_km"])
        self.assertEqual(result["data_source"], "live")

    async def test_baidu_uses_vehicle_native_gcj_pair_without_affecting_other_callers(self):
        drive = {"latitude": 30, "longitude": 120, "native_location_supported": True, "native_type": "gcj",
                 "native_latitude": 30.002, "native_longitude": 120.004}
        self.transport(lambda req: httpx.Response(200, json={"response": {"drive_state": drive}}))
        for flag in (True, 1, 0, False, "false", "1", 2, None):
            drive["native_location_supported"] = flag
            point = await tesla.get_location_and_battery(for_baidu=True)
            expected = (30.002, 120.004) if flag in (True, 1) else (30, 120)
            self.assertEqual((point["lat"], point["lon"]), expected)
        drive["native_location_supported"] = 1
        data = await tesla.get_location_and_battery()
        self.assertEqual((data["lat"], data["lon"]), (30, 120))
        del drive["native_latitude"]
        with self.assertRaises(ServiceError):
            await tesla.get_location_and_battery(for_baidu=True)

    async def test_navigation_never_fetches_cached_battery_when_live_location_unavailable(self):
        requests = []
        def respond(req):
            requests.append(req)
            return httpx.Response(408, json={})
        self.transport(respond)
        with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
            with self.assertRaises(tesla.TeslaAPIError):
                await tesla.get_location_and_battery(for_baidu=True)
        self.assertEqual(len(requests), 1)

    async def test_vehicle_reads_use_china_fleet_api_independently_of_proxy(self):
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(200, json={"response": {"charge_state": {"battery_level": 63, "battery_range": 100}}})

        self.transport(handler)
        for proxy in (None, "", "https://proxy.example"):
            with self.subTest(proxy=proxy):
                if proxy is None:
                    os.environ.pop("TESLA_PROXY_URL", None)
                else:
                    os.environ["TESLA_PROXY_URL"] = proxy
                result = await tesla.get_location_and_battery()
                self.assertEqual(result["battery_level"], 63)
                self.assertEqual(result["battery_range_km"], 160.9)
                self.assertEqual(requests[-1].method, "GET")
                self.assertEqual(requests[-1].url.host, "fleet-api.prd.cn.vn.cloud.tesla.cn")
                self.assertEqual(requests[-1].url.path, "/api/1/vehicles/TESTVIN12345678901/vehicle_data")
                self.assertEqual(requests[-1].url.params["endpoints"], "location_data;charge_state")
                self.assertEqual(requests[-1].headers["Authorization"], "Bearer old-access")
        self.assertEqual(len(requests), 3)

    async def test_vehicle_reads_use_configured_fleet_api(self):
        os.environ["TESLA_API_URL"] = "https://fleet.example/"
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(200, json={"response": {"charge_state": {"battery_level": 63}}})

        self.transport(handler)
        await tesla.get_location_and_battery()
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].url.host, "fleet.example")
        self.assertEqual(requests[0].url.path, "/api/1/vehicles/TESTVIN12345678901/vehicle_data")

    async def test_vehicle_commands_use_signature_proxy(self):
        os.environ["TESLA_API_URL"] = "https://fleet.example"
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(200, json={"response": {"result": True}})

        self.transport(handler)
        await tesla.call_command("set_charge_limit", {"percent": 80})
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].method, "POST")
        self.assertEqual(requests[0].url.host, "proxy.example")
        self.assertEqual(requests[0].url.path, "/api/1/vehicles/TESTVIN12345678901/command/set_charge_limit")
        self.assertEqual(json.loads(requests[0].content), {"percent": 80})

    async def test_missing_signature_proxy_fails_before_network_or_token_refresh(self):
        os.environ["TESLA_ACCESS_TOKEN"] = ""
        for proxy in (None, ""):
            with self.subTest(proxy=proxy):
                if proxy is None:
                    os.environ.pop("TESLA_PROXY_URL", None)
                else:
                    os.environ["TESLA_PROXY_URL"] = proxy
                with patch.object(tesla.httpx, "AsyncClient") as client:
                    with self.assertRaisesRegex(ServiceError, "TESLA_PROXY_URL"):
                        await tesla.call_command("door_lock")
                client.assert_not_called()

    async def test_gps_navigation_uses_official_rest_without_signature_proxy(self):
        os.environ["TESLA_API_URL"] = "https://fleet.example"
        os.environ["TESLA_PROXY_URL"] = ""
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(200, json={"response": {"result": True}})

        self.transport(handler)
        result = await tesla.start_navigation([{"lat": 30.1, "lon": 120.2}, {"lat": 31.2, "lon": 121.3}])
        self.assertTrue(result["ok"])
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(req.method == "POST" and req.url.host == "fleet.example" for req in requests))
        self.assertTrue(all(req.url.path == "/api/1/vehicles/TESTVIN12345678901/command/navigation_gps_request" for req in requests))
        self.assertEqual([json.loads(req.content) for req in requests], [
            {"lat": 30.1, "lon": 120.2, "order": 1}, {"lat": 31.2, "lon": 121.3, "order": 2},
        ])
        self.assertEqual(requests[0].headers["Authorization"], "Bearer old-access")

    async def test_rest_navigation_exception_does_not_allow_other_commands_to_bypass_proxy(self):
        os.environ["TESLA_PROXY_URL"] = ""
        for command in ("navigation_request", "navigation_gps_request_extra", "door_unlock"):
            with self.subTest(command=command), patch.object(tesla.httpx, "AsyncClient") as client:
                with self.assertRaisesRegex(ServiceError, "TESLA_PROXY_URL"):
                    await tesla.call_command(command)
                client.assert_not_called()

    async def test_command_success_requires_boolean_true(self):
        for value in (False, None, 0, 1, "true", "false"):
            with self.subTest(value=value):
                self.transport(lambda req: httpx.Response(200, json={"response": {"result": value}}))
                with self.assertRaises(ServiceError):
                    await tesla.call_command("door_lock")

    async def test_bioweapon_mode_includes_required_manual_override(self):
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(200, json={"response": {"result": True}})

        self.transport(handler)
        await tesla.call_command("set_bioweapon_mode", {"on": True})
        self.assertEqual(json.loads(requests[0].content), {"on": True, "manual_override": True})

    async def test_unsupported_boombox_is_not_offered_or_sent(self):
        self.assertNotIn("remote_boombox", router_engine.SAFE_TESLA_COMMANDS)
        self.assertNotIn("remote_boombox", [tool["function"]["name"] for tool in router_engine.CATEGORY_SCHEMAS["body"]])
        with patch.object(tesla.httpx, "AsyncClient") as client:
            with self.assertRaisesRegex(ServiceError, "尚不支持"):
                await tesla.call_command("remote_boombox")
            client.assert_not_called()

    async def test_custom_ca_is_applied_only_to_https_signature_proxy(self):
        os.environ["TESLA_PROXY_CA_CERT"] = "/test/proxy-ca.pem"
        os.environ["TESLA_API_URL"] = "https://fleet.example"
        context = ssl.create_default_context()
        options = []
        requests = []

        def handler(req):
            requests.append(req)
            response = {"climate_state": {"inside_temp": 21}} if req.method == "GET" else {"result": True}
            return httpx.Response(200, json={"response": response})

        def factory(**kwargs):
            options.append(dict(kwargs))
            # Avoid httpx creating its own context while the Tesla loader is patched.
            kwargs.setdefault("verify", context)
            return RealClient(transport=httpx.MockTransport(handler), **kwargs)

        with patch.object(tesla.ssl, "create_default_context", return_value=context) as load_ca:
            with patch.object(tesla.httpx, "AsyncClient", side_effect=factory):
                await tesla.call_command("door_lock")
                await tesla.get_climate_state()
                await tesla.start_navigation([{"lat": 30, "lon": 120}])
        load_ca.assert_called_once_with(cafile="/test/proxy-ca.pem")
        self.assertIs(options[0]["verify"], context)
        self.assertNotIn("verify", options[1])
        self.assertNotIn("verify", options[2])
        self.assertEqual([req.url.host for req in requests], ["proxy.example", "fleet.example", "fleet.example"])
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    async def test_http_signature_proxy_does_not_load_ca_file(self):
        os.environ["TESLA_PROXY_URL"] = "http://127.0.0.1:4443"
        os.environ["TESLA_PROXY_CA_CERT"] = "/test/proxy-ca.pem"
        context = ssl.create_default_context()
        captured = []

        def factory(**kwargs):
            captured.append(dict(kwargs))
            kwargs.setdefault("verify", context)
            return RealClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"response": {"result": True}})), **kwargs)

        with patch.object(tesla.ssl, "create_default_context") as load_ca:
            with patch.object(tesla.httpx, "AsyncClient", side_effect=factory):
                await tesla.call_command("door_lock")
        load_ca.assert_not_called()
        self.assertNotIn("verify", captured[0])

    async def test_invalid_proxy_ca_fails_before_network_or_token_refresh(self):
        os.environ["TESLA_PROXY_CA_CERT"] = "/missing/proxy-ca.pem"
        os.environ["TESLA_ACCESS_TOKEN"] = ""
        with patch.object(tesla.ssl, "create_default_context", side_effect=OSError("secret path")):
            with patch.object(tesla.httpx, "AsyncClient") as client:
                with self.assertRaisesRegex(ServiceError, "TESLA_PROXY_CA_CERT") as result:
                    await tesla.call_command("door_lock")
                self.assertNotIn("secret", str(result.exception))
                client.assert_not_called()

    async def test_climate_query_reads_actual_state_without_proxy(self):
        os.environ["TESLA_PROXY_URL"] = ""
        climate = {"inside_temp": 21.5, "outside_temp": 7.0, "driver_temp_setting": 22.0, "passenger_temp_setting": 22.5, "is_climate_on": False}
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(200, json={"response": {"climate_state": climate}})

        self.transport(handler)
        self.assertEqual(await tesla.get_climate_state(), {"data_source": "live", "climate_state": climate})
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].method, "GET")
        self.assertEqual(requests[0].url.host, "fleet-api.prd.cn.vn.cloud.tesla.cn")
        self.assertEqual(requests[0].url.params["endpoints"], "climate_state")

    async def test_climate_query_does_not_invent_state_when_missing(self):
        for climate in (None, {}, [], "unknown"):
            with self.subTest(climate=climate):
                self.transport(lambda req: httpx.Response(200, json={"response": {"climate_state": climate}}))
                with self.assertRaisesRegex(ServiceError, "空调状态"):
                    await tesla.get_climate_state()

    async def test_offline_vehicle_read_uses_recorded_battery_without_wake_or_live_retry(self):
        os.environ["TESLA_API_URL"] = "https://fleet.example"
        requests = []

        def handler(req):
            requests.append(req)
            if req.url.path.endswith("/vehicle_data_cached"):
                return httpx.Response(200, json={"response": {
                    "charge_state": {"battery_level": 48, "battery_range": 100, "timestamp": 1797053852566},
                    "drive_state": {"latitude": 30.1, "longitude": 120.2},
                    "timestamp": 1797057452566,
                }})
            return httpx.Response(408, json={"error": "vehicle unavailable"})

        self.transport(handler)
        with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
            result = await tesla.get_location_and_battery()
        self.assertEqual(result["battery_level"], 48)
        self.assertEqual(result["battery_range_km"], 160.9)
        self.assertEqual(result["data_source"], "cached")
        self.assertEqual(result["battery_updated_at"], "2026-12-12 13:37 北京时间")
        self.assertIs(result["vehicle_online"], False)
        self.assertIsNone(result["lat"])
        self.assertIsNone(result["lon"])
        self.assertIn("不是实时", result["freshness_note"])
        self.assertIn("不得使用缓存推断当前位置", result["freshness_note"])
        self.assertEqual([(req.method, req.url.host, req.url.path) for req in requests], [
            ("GET", "fleet.example", "/api/1/vehicles/TESTVIN12345678901/vehicle_data"),
            ("GET", "fleet.example", "/api/1/vehicles/TESTVIN12345678901/vehicle_data_cached"),
        ])

    async def test_cached_battery_with_unknown_or_invalid_charge_timestamp_never_uses_other_timestamp(self):
        timestamp_cases = ({}, {"timestamp": None}, {"timestamp": "1797053852566"}, {"timestamp": True}, {"timestamp": -1}, {"timestamp": 1e100})
        for timestamp_fields in timestamp_cases:
            with self.subTest(timestamp_fields=timestamp_fields):
                requests = []

                def handler(req):
                    requests.append(req)
                    if req.url.path.endswith("/vehicle_data_cached"):
                        return httpx.Response(200, json={"response": {
                            "charge_state": {"battery_level": 0, **timestamp_fields},
                            "drive_state": {"latitude": 30.1, "longitude": 120.2, "timestamp": 1797053852566},
                            "timestamp": 1797053852566,
                        }})
                    return httpx.Response(408)

                self.transport(handler)
                with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
                    result = await tesla.get_location_and_battery()
                self.assertEqual(result["battery_level"], 0)
                self.assertIsNone(result["battery_updated_at"])
                self.assertIsNone(result["lat"])
                self.assertIsNone(result["lon"])
                self.assertIn("记录时间未知", result["freshness_note"])
                self.assertEqual(len(requests), 2)

    async def test_cached_data_requires_valid_numeric_battery_otherwise_preserves_offline_error(self):
        cached_cases = [
            {}, {"charge_state": []}, {"charge_state": {}},
            *[{"charge_state": {"battery_level": value}} for value in (None, True, False, -1, 101, "48", [], {})],
        ]
        for cached in cached_cases:
            with self.subTest(cached=cached):
                requests = []

                def handler(req):
                    requests.append(req)
                    if req.url.path.endswith("/vehicle_data_cached"):
                        return httpx.Response(200, json={"response": cached})
                    return httpx.Response(408)

                self.transport(handler)
                with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
                    with self.assertRaises(tesla.TeslaAPIError) as result:
                        await tesla.get_location_and_battery()
                self.assertEqual(result.exception.status_code, 408)
                self.assertIn("已尝试唤醒", str(result.exception))
                self.assertEqual(len(requests), 2)

    async def test_unusable_cache_preserves_original_actionable_offline_error(self):
        for cache_result in (404, 412, 500, "timeout", "connection", "invalid_response", "business_error"):
            with self.subTest(cache_result=cache_result):
                requests = []

                def handler(req):
                    requests.append(req)
                    if req.url.path.endswith("/vehicle_data_cached"):
                        if cache_result == "timeout":
                            raise httpx.ReadTimeout("secret", request=req)
                        if cache_result == "connection":
                            raise httpx.ConnectError("secret", request=req)
                        if cache_result == "invalid_response":
                            return httpx.Response(200, json={"response": []})
                        if cache_result == "business_error":
                            return httpx.Response(200, json={"error": "secret"})
                        return httpx.Response(cache_result)
                    return httpx.Response(408)

                self.transport(handler)
                with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
                    with self.assertRaises(tesla.TeslaAPIError) as result:
                        await tesla.get_location_and_battery()
                self.assertEqual(result.exception.status_code, 408)
                self.assertIn("已尝试唤醒", str(result.exception))
                self.assertNotIn("secret", str(result.exception))
                self.assertEqual(len(requests), 2)
                self.assertTrue(all(req.method == "GET" for req in requests))

    async def test_live_failure_other_than_408_does_not_use_cache(self):
        for live_result in (403, 500, "timeout", "business_error"):
            with self.subTest(live_result=live_result):
                requests = []

                def handler(req):
                    requests.append(req)
                    if live_result == "timeout":
                        raise httpx.ReadTimeout("secret", request=req)
                    if live_result == "business_error":
                        return httpx.Response(200, json={"error": "secret"})
                    return httpx.Response(live_result)

                self.transport(handler)
                with self.assertRaises(ServiceError):
                    await tesla.get_location_and_battery()
                self.assertEqual(len(requests), 1)
                self.assertTrue(requests[0].url.path.endswith("/vehicle_data"))

    async def test_live_401_after_refresh_does_not_use_cache(self):
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(401)

        self.transport(handler)
        with patch.object(tesla, "_refresh_access_token", new_callable=AsyncMock, return_value="new-access") as refresh:
            with self.assertRaises(tesla.TeslaAPIError) as result:
                await tesla.get_location_and_battery()
        self.assertEqual(result.exception.status_code, 401)
        refresh.assert_awaited_once_with("old-access")
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(req.url.path.endswith("/vehicle_data") for req in requests))

    async def test_offline_vehicle_read_is_actionable_when_cache_is_also_unavailable(self):
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(408, json={"error": "vehicle unavailable secret"})

        self.transport(handler)
        with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
            with self.assertRaises(ServiceError) as result:
                await tesla.get_location_and_battery()
        self.assertIn("HTTP 408", str(result.exception))
        self.assertIn("已尝试唤醒", str(result.exception))
        self.assertIn("在线", str(result.exception))
        self.assertNotIn("secret", str(result.exception))
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(req.method == "GET" for req in requests))

    async def test_408_auto_wakes_and_returns_live_data(self):
        tesla._wake_online_until = 0.0
        calls = []

        def handler(req):
            calls.append((req.method, req.url.path))
            if req.url.path.endswith("/wake_up"):
                return httpx.Response(200, json={"response": {"state": "online"}})
            if len([p for _, p in calls if p.endswith("/vehicle_data")]) == 1:
                return httpx.Response(408)
            return httpx.Response(200, json={"response": {"climate_state": {"inside_temp": 21.5, "is_climate_on": False}}})

        self.transport(handler)
        result = await tesla.get_climate_state()
        self.assertEqual(result["data_source"], "live")
        self.assertEqual(result["climate_state"]["inside_temp"], 21.5)
        self.assertTrue(any(p.endswith("/wake_up") for _, p in calls))

    async def test_offline_command_never_uses_cache_or_replays(self):
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(408)

        self.transport(handler)
        with patch.object(tesla, "wake_and_wait", AsyncMock(return_value=False)):
            with self.assertRaises(tesla.TeslaAPIError) as result:
                await tesla.call_command("door_lock")
        self.assertEqual(result.exception.status_code, 408)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].method, "POST")

    async def test_vehicle_read_401_refreshes_once_and_keeps_fleet_api_destination(self):
        os.environ["TESLA_API_URL"] = "https://fleet.example"
        requests = []

        def handler(req):
            requests.append(req)
            if req.url.host == "auth.example":
                return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh"})
            if req.headers["Authorization"] == "Bearer old-access":
                return httpx.Response(401)
            return httpx.Response(200, json={"response": {"charge_state": {"battery_level": 63}}})

        self.transport(handler)
        with patch.object(tesla, "update_env", side_effect=os.environ.update):
            result = await tesla.get_location_and_battery()
        self.assertEqual(result["battery_level"], 63)
        self.assertEqual([(req.method, req.url.host) for req in requests], [
            ("GET", "fleet.example"), ("POST", "auth.example"), ("GET", "fleet.example"),
        ])
        self.assertEqual(requests[-1].headers["Authorization"], "Bearer new-access")

    async def test_401_refresh_rotates_and_retries_once(self):
        requests = []
        saved = []

        def handler(req):
            requests.append(req)
            if req.url.host == "auth.example":
                self.assertIn(b"grant_type=refresh_token", req.content)
                self.assertIn(b"client_id=test-client", req.content)
                self.assertIn(b"refresh_token=old-refresh", req.content)
                return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh"})
            if req.headers["Authorization"] == "Bearer old-access":
                return httpx.Response(401)
            return httpx.Response(200, json={"response": {"result": True}})

        def persist(payload):
            saved.append(payload)
            os.environ.update(payload)

        self.transport(handler)
        with patch.object(tesla, "update_env", side_effect=persist):
            result = await tesla.call_command("door_lock")
        self.assertTrue(result["ok"])
        self.assertEqual(len(requests), 3)
        self.assertEqual(saved, [{"TESLA_ACCESS_TOKEN": "new-access", "TESLA_REFRESH_TOKEN": "new-refresh"}])
        self.assertEqual(requests[-1].headers["Authorization"], "Bearer new-access")

    async def test_concurrent_expired_token_refreshes_only_once(self):
        refreshes = []

        async def handler(req):
            refreshes.append(req)
            await asyncio.sleep(0)
            return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh"})

        self.transport(handler)
        with patch.object(tesla, "update_env", side_effect=os.environ.update):
            results = await asyncio.gather(tesla._refresh_access_token("old-access"), tesla._refresh_access_token("old-access"))
        self.assertEqual(results, ["new-access", "new-access"])
        self.assertEqual(len(refreshes), 1)

    async def test_refresh_failure_does_not_replay_command(self):
        requests = []

        def handler(req):
            requests.append(req)
            return httpx.Response(401)

        self.transport(handler)
        with patch.object(tesla, "update_env") as persist:
            with self.assertRaises(ServiceError):
                await tesla.call_command("honk_horn")
        self.assertEqual(len(requests), 2)
        persist.assert_not_called()

    async def test_timeout_does_not_replay_or_expose_url(self):
        requests = []

        def handler(req):
            requests.append(req)
            raise httpx.ReadTimeout("secret should never be logged", request=req)

        self.transport(handler)
        with self.assertRaises(ServiceError) as result:
            await tesla.call_command("honk_horn")
        self.assertIn("执行结果未知", str(result.exception))
        self.assertNotIn("secret", str(result.exception))
        self.assertEqual(len(requests), 1)

    async def test_partial_navigation_failure_stops_remaining_destinations(self):
        with patch.object(tesla, "call_command", new_callable=AsyncMock, side_effect=[{"ok": True}, ServiceError("rejected")]) as command:
            result = await tesla.start_navigation([{"lat": 1, "lon": 2}, {"lat": 3, "lon": 4}, {"lat": 5, "lon": 6}])
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed_order"], 2)
        self.assertEqual(len(result["sent"]), 1)
        self.assertEqual(command.await_count, 2)

    async def test_home_assistant_http_failure_is_explicit(self):
        self.transport(lambda req: httpx.Response(500, json={"message": "failed"}))
        with self.assertRaisesRegex(ServiceError, "HTTP 500"):
            await home_assistant.control_gate("close")

    async def test_invalid_home_action_is_not_interpreted_as_close(self):
        with patch.object(home_assistant.httpx, "AsyncClient") as client:
            with self.assertRaises(ServiceError):
                await home_assistant.control_gate("typo")
        client.assert_not_called()

    async def test_baidu_business_failure_is_not_empty_success(self):
        self.transport(lambda req: httpx.Response(200, json={"status": 302, "message": "invalid ak"}))
        with self.assertRaisesRegex(ServiceError, "302"):
            await baidu_map.search_poi("coffee", 30, 120)

    async def test_baidu_timeout_does_not_expose_ak(self):
        def handler(req):
            raise httpx.ConnectTimeout(str(req.url), request=req)

        self.transport(handler)
        with self.assertRaises(ServiceError) as result:
            await baidu_map.search_poi("coffee", 30, 120)
        self.assertNotIn("secret-map-key", str(result.exception))

    def completion(self, name, args=None, call_id="test-call"):
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args or {})}},
        ]}}]}

    async def test_router_http_failure_is_not_successful_noop(self):
        self.transport(lambda req: httpx.Response(401, json={"error": {"message": "bad key"}}))
        result = await router_engine.dispatch_category("body", "lock doors")
        self.assertFalse(result["ok"])
        self.assertIn("HTTP 401", result["error"])
        self.assertEqual(result["executed"], [])

    async def test_router_logs_business_command_failure_as_error(self):
        self.transport(lambda req: httpx.Response(200, json=self.completion("door_lock")))
        with patch.object(tesla, "call_command", new_callable=AsyncMock, side_effect=ServiceError("rejected")):
            result = await router_engine.dispatch_category("body", "lock doors")
        self.assertFalse(result["ok"])
        self.assertEqual(result["executed"][0]["result"]["error"], "rejected")
        self.assertTrue(any(call.args[0] == "ERR" for call in self.emit.await_args_list))

    async def test_router_rejects_tool_from_other_category(self):
        self.transport(lambda req: httpx.Response(200, json=self.completion("door_unlock")))
        with patch.object(tesla, "call_command", new_callable=AsyncMock) as command:
            result = await router_engine.dispatch_category("climate", "turn AC on")
        self.assertFalse(result["ok"])
        command.assert_not_awaited()

    async def test_router_validates_arguments_before_command(self):
        self.transport(lambda req: httpx.Response(200, json=self.completion("set_charge_limit", {"percent": 900})))
        with patch.object(tesla, "call_command", new_callable=AsyncMock) as command:
            result = await router_engine.dispatch_category("charging", "set limit")
        self.assertFalse(result["ok"])
        command.assert_not_awaited()

    async def test_temperature_question_offers_only_read_tool_and_never_changes_settings(self):
        payloads = []

        def handler(req):
            payloads.append(json.loads(req.content))
            return httpx.Response(200, json=self.completion("get_vehicle_climate_state"))

        self.transport(handler)
        state = {"data_source": "live", "climate_state": {"inside_temp": 22.5, "is_climate_on": True}}
        with patch.object(tesla, "get_climate_state", new_callable=AsyncMock, return_value=state) as read:
            with patch.object(tesla, "call_command", new_callable=AsyncMock) as command:
                result = await router_engine.dispatch_category("climate", "查询当前后排座椅加热状态")
        self.assertTrue(result["ok"])
        read.assert_awaited_once_with()
        command.assert_not_awaited()
        self.assertEqual([tool["function"]["name"] for tool in payloads[0]["tools"]], ["get_vehicle_climate_state"])
        self.assertEqual(result["executed"][0]["result"], state)

    async def test_temperature_question_rejects_hallucinated_setter(self):
        self.transport(lambda req: httpx.Response(200, json=self.completion("set_climate_keeper_mode", {"climate_keeper_mode": 1})))
        with patch.object(tesla, "get_climate_state", new_callable=AsyncMock) as read:
            with patch.object(tesla, "call_command", new_callable=AsyncMock) as command:
                result = await router_engine.dispatch_category("climate", "查询当前后排座椅加热状态")
        self.assertFalse(result["ok"])
        self.assertEqual(result["executed"], [])
        read.assert_not_awaited()
        command.assert_not_awaited()

    async def test_explicit_ac_start_still_offers_and_executes_control(self):
        with patch.object(tesla_fleet, "execute", new_callable=AsyncMock, return_value={"ok": True}) as command:
            result = await router_engine.dispatch_category("climate", "打开空调")
        self.assertTrue(result["ok"])
        command.assert_awaited_once_with("vehicle_auto_conditioning_start", {}, context_id=None, request_intent="打开空调")

    async def test_invalid_seat_parameters_cannot_reach_command(self):
        cases = [
            ("remote_seat_heater_request", {"seat_position": 9, "level": 1}),
            ("remote_seat_heater_request", {"seat_position": 0, "level": 4}),
            ("remote_seat_cooler_request", {"seat_position": 0, "seat_cooler_level": 1}),
            ("remote_seat_cooler_request", {"seat_position": 1, "seat_cooler_level": 0}),
        ]
        for fn, args in cases:
            with self.subTest(fn=fn, args=args):
                self.transport(lambda req: httpx.Response(200, json=self.completion(fn, args)))
                with patch.object(tesla, "call_command", new_callable=AsyncMock) as command:
                    result = await router_engine.dispatch_category("climate", "打开座椅加热或通风")
                self.assertFalse(result["ok"])
                command.assert_not_awaited()

    async def test_region_search_keeps_explicit_city(self):
        self.transport(lambda req: httpx.Response(200, json=self.completion("search_baidu_poi", {"query": "Apple Store", "lat": 30.1, "lon": 120.2, "region": "杭州市"})))
        with patch.object(baidu_map, "search_poi", new_callable=AsyncMock, return_value={"ok": True, "pois": []}) as search:
            result = await router_engine.dispatch_category("navigation", "找杭州市 Apple Store")
        self.assertTrue(result["ok"])
        search.assert_awaited_once_with("Apple Store", 30.1, 120.2, 3000, region="杭州市")

    async def test_router_search_can_use_returned_vehicle_location(self):
        payloads = []

        def handler(req):
            payloads.append(json.loads(req.content))
            if len(payloads) == 1:
                return httpx.Response(200, json=self.completion("get_vehicle_location_and_battery"))
            return httpx.Response(200, json=self.completion("search_baidu_poi", {"query": "coffee", "lat": 30.1, "lon": 120.2}, "search-call"))

        self.transport(handler)
        with patch.object(tesla, "get_location_and_battery", new_callable=AsyncMock, return_value={"lat": 30.1, "lon": 120.2}):
            with patch.object(baidu_map, "search_poi", new_callable=AsyncMock, return_value={"ok": True, "pois": []}) as search:
                result = await router_engine.dispatch_category("navigation", "find nearby coffee")
        self.assertTrue(result["ok"])
        self.assertEqual(len(payloads), 2)
        tool_results = [m for m in payloads[1]["messages"] if m["role"] == "tool"]
        self.assertEqual(json.loads(tool_results[0]["content"])["lat"], 30.1)
        search.assert_awaited_once_with("coffee", 30.1, 120.2, 3000)

    async def test_window_close_does_not_substitute_vehicle_coordinates_for_user_location(self):
        with patch.object(tesla, "get_location_and_battery", new_callable=AsyncMock) as location:
            with patch.object(tesla_fleet, "execute", new_callable=AsyncMock) as command:
                result = await router_engine.dispatch_category("body", "关闭所有车窗", context_id="window-test")
        self.assertFalse(result["ok"])
        location.assert_not_awaited()
        command.assert_not_awaited()

    async def test_window_vent_does_not_require_extra_location_lookup(self):
        with patch.object(tesla, "get_location_and_battery", new_callable=AsyncMock) as location:
            with patch.object(tesla_fleet, "execute", new_callable=AsyncMock, return_value={
                    "ok": False, "confirmation_required": True, "message": "请确认四窗通风"}) as command:
                result = await router_engine.dispatch_category("body", "车窗通风", context_id="window-test")
        self.assertFalse(result["ok"])
        self.assertTrue(result["confirmation_required"])
        location.assert_not_awaited()
        command.assert_awaited_once_with("vehicle_window_control", {"command": "vent"}, context_id="window-test", request_intent="车窗通风")


if __name__ == "__main__":
    unittest.main()

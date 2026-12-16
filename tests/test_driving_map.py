"""Only public fixture points and MockTransport; never query a map or vehicle."""
import asyncio
from copy import deepcopy
import io
import json
import logging
import unittest
from unittest.mock import patch

import httpx

from app.services import driving_map as driving
from app.services.errors import ServiceError

RealClient = httpx.AsyncClient
ORIGIN = (40.0, 116.0)
DESTINATION = (40.02, 116.03)
KEY = "fake-credential-do-not-log"


def route_payload():
    return {"status": 0, "result": {"routes": [{"distance": 4000, "duration": 600, "steps": [
        {"distance": 1500, "path": "116.0,40.0;116.01,40.01"},
        {"distance": 2500, "path": "116.01,40.01;116.03,40.02"},
    ]}]}}


class DrivingMapTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.key = patch.object(driving, "get_setting", return_value=KEY)
        self.key.start(); self.addCleanup(self.key.stop)
        self.requests = []

    def transport(self, handler):
        def recorded(request):
            self.requests.append(request)
            return handler(request)

        mocked = httpx.MockTransport(recorded)
        factory = patch.object(driving.httpx, "AsyncClient", side_effect=lambda **kwargs: RealClient(transport=mocked, **kwargs))
        factory.start(); self.addCleanup(factory.stop)

    async def test_lite_returns_real_lat_lon_path_and_typed_metrics(self):
        self.transport(lambda request: httpx.Response(200, json=route_payload()))
        result = await driving.driving_route(ORIGIN, DESTINATION)
        self.assertEqual(result, {"duration_s": 600, "distance_m": 4000,
                                 "path": [(40.0, 116.0), (40.01, 116.01), (40.02, 116.03)],
                                 "provider": "baidu_directionlite_v1"})
        self.assertEqual(len(self.requests), 1)
        query = self.requests[0].url.params
        self.assertEqual(query["origin"], "40.000000,116.000000")
        self.assertEqual(query["destination"], "40.020000,116.030000")
        self.assertEqual(query["coord_type"], "gcj02")
        self.assertEqual(query["ret_coordtype"], "gcj02")
        self.assertEqual(query["steps_info"], "1")
        self.assertNotIn("waypoints", query)

    async def test_ordered_via_points_are_sent_in_one_request_without_reordering(self):
        self.transport(lambda request: httpx.Response(200, json=route_payload()))
        await driving.driving_route(ORIGIN, DESTINATION, [(40.01, 116.01), (40.015, 116.02)])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.params["waypoints"], "40.010000,116.010000|40.015000,116.020000")

    async def test_lite_failure_can_use_standard_service_with_same_coordinates_and_order(self):
        def handler(request):
            return httpx.Response(200, json={"status": 302, "message": KEY}) if "directionlite" in request.url.path else httpx.Response(200, json=route_payload())

        self.transport(handler)
        result = await driving.driving_route(ORIGIN, DESTINATION, [(40.01, 116.01)])
        self.assertEqual(result["provider"], "baidu_direction_v2")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0].url.params["waypoints"], self.requests[1].url.params["waypoints"])
        self.assertEqual(self.requests[1].url.params["intelligent_plan"], "0")
        self.assertEqual(self.requests[1].url.params["alternatives"], "0")

    async def test_eleven_to_eighteen_points_use_only_standard_service(self):
        self.transport(lambda request: httpx.Response(200, json=route_payload()))
        await driving.driving_route(ORIGIN, DESTINATION, [(40.01, 116.01)] * 11)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].url.path, "/direction/v2/driving")
        self.assertEqual(len(self.requests[0].url.params["waypoints"].split("|")), 11)

    async def test_provider_ignoring_or_reversing_waypoints_is_not_success(self):
        self.transport(lambda request: httpx.Response(200, json=route_payload()))
        for via in ([(20.0, 100.0)], [(40.02, 116.03), (40.01, 116.01)]):
            with self.subTest(via=via), self.assertRaisesRegex(ServiceError, "顺序经过"):
                await driving.driving_route(ORIGIN, DESTINATION, via)

    async def test_complete_ordered_leg_metadata_agrees_with_the_waypoint_count(self):
        payload = route_payload()
        payload["result"]["routes"][0]["steps"][0]["leg_index"] = 0
        payload["result"]["routes"][0]["steps"][1]["leg_index"] = 1
        self.transport(lambda request: httpx.Response(200, json=payload))
        result = await driving.driving_route(ORIGIN, DESTINATION, [(40.01, 116.01)])
        self.assertEqual(result["distance_m"], 4000)
        payload["result"]["routes"][0]["steps"][1]["leg_index"] = 0
        with self.assertRaisesRegex(ServiceError, "途经路段"):
            await driving.driving_route(ORIGIN, DESTINATION, [(40.01, 116.01)])

    async def test_missing_ak_does_not_request_any_service(self):
        self.key.stop()
        with patch.object(driving, "get_setting", return_value=""):
            with patch.object(driving.httpx, "AsyncClient") as client:
                with self.assertRaisesRegex(ServiceError, "BAIDU_MAP_AK"):
                    await driving.driving_route(ORIGIN, DESTINATION)
                client.assert_not_called()

    async def test_bad_input_is_rejected_before_network_without_echoing_values(self):
        invalid = [(True, 116), (float("nan"), 116), (91, 116), (40, 181),
                   (4500000, 12900000), (40,), ("private-location", 116)]
        with patch.object(driving.httpx, "AsyncClient") as client:
            for point in invalid:
                with self.subTest(point=point), self.assertRaises(ServiceError) as error:
                    await driving.driving_route(point, DESTINATION)
                self.assertNotIn("private-location", str(error.exception))
            with self.assertRaises(ServiceError):
                await driving.driving_route(ORIGIN, DESTINATION, [ORIGIN] * 19)
            with self.assertRaises(ServiceError):
                await driving.driving_route(ORIGIN, DESTINATION, (ORIGIN,))
            client.assert_not_called()

    async def test_timeout_falls_back_once_then_raises_without_key_or_coordinates(self):
        def handler(request):
            raise httpx.ReadTimeout(f"secret URL {request.url}", request=request)

        self.transport(handler)
        with self.assertRaises(ServiceError) as error:
            await driving.driving_route(ORIGIN, DESTINATION)
        self.assertEqual(len(self.requests), 2)
        for secret in (KEY, "116.000000", "40.000000"):
            self.assertNotIn(secret, str(error.exception))
        self.assertIn("超时", str(error.exception))

    async def test_business_failures_never_echo_provider_message_or_make_a_route(self):
        self.transport(lambda request: httpx.Response(200, json={"status": 101, "message": f"{KEY} {request.url}"}))
        with self.assertRaises(ServiceError) as error:
            await driving.driving_route(ORIGIN, DESTINATION)
        self.assertIn("状态码 101", str(error.exception))
        self.assertNotIn(KEY, str(error.exception))
        self.assertNotIn("116.000000", str(error.exception))

    async def test_http_and_invalid_json_errors_do_not_expose_response_contents(self):
        for status, body in ((503, KEY), (200, KEY)):
            with self.subTest(status=status):
                self.transport(lambda request: httpx.Response(status, text=body))
                with self.assertRaises(ServiceError) as error:
                    await driving.driving_route(ORIGIN, DESTINATION)
                self.assertNotIn(KEY, str(error.exception))

    async def test_empty_route_or_missing_geometry_is_not_replaced_by_a_straight_line(self):
        payloads = [{"status": 0, "result": {"routes": []}},
                    {"status": 0, "result": {"routes": [{"distance": 1, "duration": 1, "steps": []}]}},
                    {"status": 0, "result": {"routes": [{"distance": 1, "duration": 1, "steps": [{"distance": 1}]}]}}]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.transport(lambda request: httpx.Response(200, json=payload))
                with self.assertRaises(ServiceError):
                    await driving.driving_route(ORIGIN, DESTINATION)

    async def test_mercator_metres_and_swapped_or_invalid_geometry_are_not_accepted(self):
        for path in ("12900000,4500000;12901000,4501000", "40,116;40.02,116.03",
                     "nan,40;116,40", "invalid;116,40", "1,2,3;4,5,6", "1,2;1.1,2.1"):
            with self.subTest(path=path):
                payload = route_payload()
                payload["result"]["routes"][0]["steps"] = [{"path": path}]
                self.transport(lambda request: httpx.Response(200, json=payload))
                with self.assertRaises(ServiceError):
                    await driving.driving_route(ORIGIN, DESTINATION)

    async def test_projected_lite_geometry_can_fall_back_to_valid_standard_degrees(self):
        broken = route_payload()
        broken["result"]["routes"][0]["steps"][0]["path"] = "12900000,4500000"
        self.transport(lambda request: httpx.Response(200, json=broken if "directionlite" in request.url.path else route_payload()))
        result = await driving.driving_route(ORIGIN, DESTINATION)
        self.assertEqual(result["provider"], "baidu_direction_v2")
        self.assertEqual(result["path"][0], ORIGIN)

    async def test_invalid_metrics_or_boolean_status_cannot_be_success(self):
        for field, value in (("duration", -1), ("distance", float("nan")), ("duration", True), ("distance", "4000")):
            payload = route_payload()
            payload["result"]["routes"][0][field] = value
            self.transport(lambda request: httpx.Response(200, content=json.dumps(payload).encode()))
            with self.subTest(field=field, value=value), self.assertRaises(ServiceError):
                await driving.driving_route(ORIGIN, DESTINATION)
        self.transport(lambda request: httpx.Response(200, json={"status": False, "result": route_payload()["result"]}))
        with self.assertRaises(ServiceError):
            await driving.driving_route(ORIGIN, DESTINATION)

    async def test_fractional_actual_metrics_round_up_and_only_adjacent_duplicates_are_removed(self):
        payload = route_payload()
        data = payload["result"]["routes"][0]
        data.update(distance=4000.1, duration=600.2)
        data["steps"] = [{"path": "116,40;116.01,40.01;116,40;116.03,40.02"}]
        original = deepcopy(payload)
        self.transport(lambda request: httpx.Response(200, json=payload))
        result = await driving.driving_route(ORIGIN, DESTINATION)
        self.assertEqual((result["distance_m"], result["duration_s"]), (4001, 601))
        self.assertEqual(result["path"].count(ORIGIN), 2)
        self.assertEqual(payload, original)

    async def test_network_info_and_debug_logs_hide_private_request_only(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("httpx")
        previous = logger.level
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(logger.setLevel, previous)

        def response(request):
            logger.debug("private request %s", request.url)
            return httpx.Response(200, json=route_payload())

        self.transport(response)
        await driving.driving_route(ORIGIN, DESTINATION)
        logger.info("other requests keep their logs")
        self.assertIn("other requests", stream.getvalue())
        self.assertNotIn(KEY, stream.getvalue())
        self.assertNotIn("116.000000", stream.getvalue())
        self.assertNotIn("private request", stream.getvalue())

    async def test_hard_request_deadline_is_sanitized(self):
        async def slow(request):
            await asyncio.sleep(0.05)
            return httpx.Response(200, json=route_payload())

        factory = patch.object(driving.httpx, "AsyncClient", side_effect=lambda **kwargs: RealClient(transport=httpx.MockTransport(slow), **kwargs))
        with factory, patch.object(driving, "REQUEST_DEADLINE_S", 0.001):
            with self.assertRaisesRegex(ServiceError, "超时"):
                await driving.driving_route(ORIGIN, DESTINATION)


if __name__ == "__main__":
    unittest.main()

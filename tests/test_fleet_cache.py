"""Pure async mocks; no PostgreSQL driver, socket, real DB, or service is used."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch

from app.services import fleet_cache as cache
REAL_CONNECT = cache._connect

VIN = "TESTVIN12345678901"
OTHER_VIN = "OTHERVIN1234567890"
DSN = "postgresql://test-role:mock-password@never-connect.invalid/mock"


def endpoint(name="vehicle_options", **changes):
    return {"id": name, "category": "query", "method": "GET", "enabled": True,
            "requires_confirmation": False, **changes}


def api_result(response=None):
    return {"ok": True, "endpoint": "vehicle_options", "data_source": "tesla_api", "response": response or {
        "vin": VIN, "model": "Model X", "options": [{"code": "PMNG", "name": "Midnight Silver"}]}}


class Cursor:
    def __init__(self, row, rowcount=1):
        self.row = row
        self.rowcount = rowcount

    async def fetchone(self):
        return self.row


class Connection:
    def __init__(self, store, calls):
        self.store, self.calls = store, calls
        self.closed = False
        self.read_error = self.write_error = False

    async def execute(self, sql, params):
        self.calls.append((sql, params))
        if sql.startswith("SELECT"):
            if self.read_error:
                raise RuntimeError("dsn and secret must never escape")
            key, scope, name, version = params
            row = self.store.get(key)
            return Cursor(row[2:] if row and row[:2] == (scope, name) else None)
        if self.write_error:
            raise RuntimeError("dsn and secret must never escape")
        key, scope, name, version, payload, fetched, expires = params
        prior = self.store.get(key)
        if prior and prior[3] > fetched:
            return Cursor(None, rowcount=0)
        self.store[key] = (scope, name, json.loads(payload), fetched, expires)
        return Cursor(None)

    async def close(self):
        self.closed = True


class FleetCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"FLEET_CACHE_DSN": DSN}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.store, self.sql, self.connections = {}, [], []

        async def connect(dsn):
            self.assertEqual(dsn, DSN)
            connection = Connection(self.store, self.sql)
            self.connections.append(connection)
            return connection

        self.connector = patch.object(cache, "_connect", AsyncMock(side_effect=connect))
        self.connect = self.connector.start()
        self.addCleanup(self.connector.stop)
        self.load = AsyncMock(return_value=api_result())
        self.grant = "actual-current-access-token"
        self.account = "actual-account-scope"

    async def query(self, *, ep=None, arguments=None, load=None, grant=None, account=None, **kwargs):
        return await cache.cached_query(ep or endpoint(), arguments or {"vin": VIN}, load or self.load,
            grant=self.grant if grant is None else grant,
            account=self.account if account is None else account, **kwargs)

    async def test_disabled_by_default_needs_no_driver_and_preserves_original_result(self):
        os.environ.pop("FLEET_CACHE_DSN")
        result = await self.query()
        self.assertIs(result, self.load.return_value)
        self.connect.assert_not_awaited()
        self.assertNotIn("cache", result)

    async def test_dsn_enables_and_disables_dynamically(self):
        await self.query()
        os.environ["FLEET_CACHE_DSN"] = ""
        await self.query()
        self.connect.assert_awaited_once()
        self.assertEqual(self.load.await_count, 2)

    async def test_refresh_skips_read_but_updates_the_existing_entry(self):
        await self.query()
        self.sql.clear()
        self.load.return_value = api_result({"model": "Model S"})
        refreshed = await self.query(refresh=True)
        self.assertEqual(refreshed["cache"]["status"], "refresh")
        self.assertEqual(refreshed["response"], {"model": "Model S"})
        self.assertTrue(self.sql)
        self.assertTrue(all(sql.startswith("INSERT") for sql, _ in self.sql))
        hit = await self.query()
        self.assertTrue(hit["cache"]["hit"])
        self.assertEqual(hit["response"], {"model": "Model S"})
        self.assertEqual(self.load.await_count, 2)

    async def test_bypass_true_still_skips_both_read_and_write_even_with_refresh(self):
        result = await self.query(bypass=True, refresh=True)
        self.assertEqual(result["cache"]["reason"], "explicit_bypass")
        self.connect.assert_not_awaited()
        self.assertEqual(self.store, {})

    async def test_static_config_refresh_forwards_refresh_and_replaces_old_colour(self):
        load = AsyncMock(return_value={"vehicle_config": {"car_type": "modelx", "exterior_color": "PearlWhite"}})
        await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account)
        load.return_value = {"vehicle_config": {"car_type": "modelx", "exterior_color": "SolidBlack"}}
        refreshed = await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account, refresh=True)
        self.assertEqual(refreshed["cache"]["status"], "refresh")
        hit = await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account)
        self.assertEqual(hit["response"]["vehicle_config"]["exterior_color"], "SolidBlack")
        load.assert_awaited()
        self.assertEqual(load.await_count, 2)

    async def test_concurrent_old_slow_response_does_not_overwrite_newer_query(self):
        old_started, finish_old = asyncio.Event(), asyncio.Event()

        async def old_load():
            old_started.set()
            await finish_old.wait()
            return api_result({"model": "Model X"})

        now = datetime.now(timezone.utc)
        with patch.object(cache, "_utcnow", side_effect=[now, now + timedelta(seconds=1)]):
            old = asyncio.create_task(self.query(load=old_load, refresh=True))
            await old_started.wait()
            newer = await self.query(load=AsyncMock(return_value=api_result({"model": "Model S"})), refresh=True)
            finish_old.set()
            older = await old
        self.assertEqual(newer["cache"]["status"], "refresh")
        self.assertEqual(older["cache"]["status"], "not_stored")
        stored = next(iter(self.store.values()))
        self.assertEqual(stored[2]["response"], {"model": "Model S"})
        self.assertIn("WHERE query_cache.fetched_at <= EXCLUDED.fetched_at", cache._WRITE_SQL)

    async def test_miss_then_hit_reuses_static_projection_with_times_and_source(self):
        first = await self.query()
        second = await self.query()
        self.assertEqual(first["cache"]["status"], "miss")
        self.assertFalse(first["cache"]["hit"])
        self.assertEqual(second["cache"]["status"], "hit")
        self.assertEqual(second["data_source"], "postgres_cache")
        self.assertEqual(second["cache"]["fetched_at"], first["cache"]["fetched_at"])
        self.assertEqual(second["cache"]["expires_at"], first["cache"]["expires_at"])
        self.assertTrue(second["partial_response"])
        self.assertNotIn("vin", second["response"])
        self.load.assert_awaited_once()
        self.assertEqual(len(self.connections), 2)  # One connection per invocation.
        self.assertTrue(all(connection.closed for connection in self.connections))

    async def test_expired_entry_is_not_served_even_on_api_failure(self):
        await self.query()
        for key, row in self.store.items():
            self.store[key] = (*row[:3], row[3] - timedelta(days=2), row[4] - timedelta(days=2))
        self.load.side_effect = RuntimeError("upstream fails")
        with self.assertRaisesRegex(RuntimeError, "upstream fails"):
            await self.query()
        self.assertEqual(self.load.await_count, 2)

    async def test_grant_account_vin_and_parameters_are_isolated(self):
        await self.query()
        await self.query(grant="new-real-token")
        await self.query(account="other-account")
        await self.query(arguments={"vin": OTHER_VIN})
        await self.query(arguments={"vin": VIN, "language": "zh_CN"})
        self.assertEqual(self.load.await_count, 5)
        self.assertEqual(len(self.store), 5)

    async def test_keys_bind_endpoint_and_canonical_argument_order(self):
        left = cache._identity("vehicle_options", {"vin": VIN, "a": 1}, self.grant, self.account)
        right = cache._identity("vehicle_options", {"a": 1, "vin": VIN}, self.grant, self.account)
        other = cache._identity("vehicle_specs", {"a": 1, "vin": VIN}, self.grant, self.account)
        self.assertEqual(left, right)
        self.assertNotEqual(left[0], other[0])
        self.assertRegex(left[0], r"^[a-f0-9]{64}$")
        self.assertRegex(left[1], r"^[a-f0-9]{64}$")

    async def test_no_plaintext_credentials_identifiers_location_or_args_enter_sql(self):
        self.load.return_value = api_result({"vin": VIN, "email": "person@example.com", "user_id": 123,
            "access_token": self.grant, "lat": 30.123456, "lon": 120.654321,
            "model": "Model X", "options": [{"code": "SAFE", "name": "seat", "owner": "private-person"}]})
        await self.query(arguments={"vin": VIN, "opaque": "never-save-this-argument"})
        serialized = str(self.sql)
        for secret in (VIN, self.grant, self.account, "person@example.com", "private-person",
                       "30.123456", "120.654321", "never-save-this-argument", "mock-password"):
            self.assertNotIn(secret, serialized)
        self.assertIn("Model X", serialized)

    async def test_sensitive_values_hidden_inside_allowed_static_fields_are_not_stored(self):
        self.load.return_value = api_result({"model": "Model X", "options": [
            {"name": "person@example.com", "code": VIN, "description": "Bearer private-token"}]})
        result = await self.query()
        self.assertEqual(result["response"], {"model": "Model X"})
        self.assertNotIn("private-token", str(self.sql))

    async def test_free_text_option_names_and_descriptions_never_persist_identifiers_or_coordinates(self):
        self.load.return_value = api_result({"model": "Model X", "options": [
            {"code": "SAFE", "description": "纬度30.123456 经度120.654321"},
            {"code": "PMNG", "name": "车主张三", "description": "联系电话13800138000"},
            {"code": "privateperson", "name": "Alice Smith"}]})
        result = await self.query()
        self.assertEqual(result["response"], {"model": "Model X", "options": [{"code": "SAFE"}, {"code": "PMNG"}]})
        for forbidden in ("30.123456", "120.654321", "张三", "13800138000", "Alice", "privateperson"):
            self.assertNotIn(forbidden, str(self.store))

    async def test_position_or_phone_labels_inside_other_static_fields_are_rejected(self):
        self.load.return_value = api_result({"model": "Model X", "trimName": "车主张三", "paintColor": "联系电话13800138000",
                                             "exteriorColor": "纬度30.123456 经度120.654321"})
        result = await self.query()
        self.assertEqual(result["response"], {"model": "Model X"})

    def test_sql_bounds_database_payload_before_driver_json_decoding_and_on_storage(self):
        sql = (Path(__file__).resolve().parents[1] / "deploy/fleet-cache.sql").read_text()
        self.assertIn("octet_length(payload::text) <= 65536", cache._READ_SQL)
        self.assertIn("octet_length(payload::text) <= 65536", sql)

    async def test_dynamic_endpoints_controls_disabled_and_confirmation_never_connect(self):
        for ep in (endpoint("vehicle_vehicle_data"), endpoint("vehicle_vehicle_data_cached"),
                   endpoint("vehicle_specs", category="control"), endpoint(enabled=False),
                   endpoint(requires_confirmation=True), endpoint(method="POST")):
            with self.subTest(endpoint=ep):
                result = await self.query(ep=ep)
                self.assertFalse(result["cache"]["hit"])
                self.assertEqual(result["cache"]["reason"], "not_static_whitelist")
        self.connect.assert_not_awaited()

    async def test_whole_specs_always_bypasses_and_returns_dynamic_fields_intact(self):
        self.load.return_value = api_result({"model": "Model X", "batterySoH": 93.5})
        result = await self.query(ep=endpoint("vehicle_specs"))
        self.assertEqual(result["response"]["batterySoH"], 93.5)
        self.assertEqual(result["cache"]["reason"], "mixed_dynamic_specs")
        self.assertNotIn("partial_response", result)
        self.connect.assert_not_awaited()

    async def test_explicit_static_specs_drops_all_dynamic_battery_estimates(self):
        self.load.return_value = api_result({"model": "Model X", "modelYear": 2020,
            "batteryCapacityKwh": 91.2, "batterySoH": 93.5, "batterySoHTimestamp": "2026-12-13"})
        first = await self.query(ep=endpoint("vehicle_specs"), static_only=True)
        second = await self.query(ep=endpoint("vehicle_specs"), static_only=True)
        self.assertEqual(first["response"], {"model": "Model X", "modelYear": 2020})
        self.assertEqual(second["response_scope"], "static_vehicle_specs")
        self.assertTrue(second["partial_response"])
        self.assertNotIn("battery", str(self.store))
        self.load.assert_awaited_once()

    async def test_health_location_and_latest_status_language_bypass_static_opt_in(self):
        for intent in ("查询电池健康", "电池容量多少", "车辆当前位置", "latest battery health", "查询最新配置"):
            with self.subTest(intent=intent):
                result = await self.query(ep=endpoint("vehicle_specs"), static_only=True, request_intent=intent)
                self.assertEqual(result["cache"]["reason"], "dynamic_request")
        self.connect.assert_not_awaited()

    async def test_missing_current_grant_account_or_vin_disables_cache_read_and_write(self):
        for kwargs in ({"grant": ""}, {"account": ""}, {"arguments": {"vin": ""}}):
            result = await self.query(**kwargs)
            self.assertEqual(result["cache"]["reason"], "missing_grant_scope_or_vin")
        self.connect.assert_not_awaited()

    async def test_actual_grant_rotation_during_api_call_prevents_old_scope_write(self):
        identity = {"grant": "old-grant"}

        async def load():
            identity["grant"] = "rotated-current-grant"
            return api_result()

        result = await self.query(grant=lambda: identity["grant"], load=load)
        self.assertEqual(result["cache"]["reason"], "grant_or_scope_changed")
        self.assertEqual(self.store, {})

    async def test_database_unavailable_falls_back_once_and_does_not_expose_dsn(self):
        self.connect.side_effect = RuntimeError(DSN)
        result = await self.query()
        self.assertEqual(result["cache"]["status"], "unavailable")
        self.assertNotIn(DSN, str(result))
        self.load.assert_awaited_once()

    async def test_read_failure_closes_connection_and_uses_api_once(self):
        connection = Connection(self.store, self.sql)
        connection.read_error = True
        self.connect.side_effect = None
        self.connect.return_value = connection
        result = await self.query()
        self.assertEqual(result["cache"]["status"], "unavailable")
        self.assertTrue(connection.closed)
        self.load.assert_awaited_once()

    async def test_write_failure_keeps_live_result_and_never_reloads(self):
        connection = Connection(self.store, self.sql)
        connection.write_error = True
        self.connect.side_effect = None
        self.connect.return_value = connection
        result = await self.query()
        self.assertEqual(result["cache"]["status"], "write_failed")
        self.assertEqual(result["data_source"], "tesla_api")
        self.assertTrue(connection.closed)
        self.load.assert_awaited_once()

    async def test_error_empty_and_cached_upstream_results_are_never_stored(self):
        for response in ({"ok": False, "error": "HTTP 401"}, {"ok": True, "empty_response": True},
                         {**api_result(), "data_source": "cached"}, {**api_result(), "business_status_unverified": True}):
            with self.subTest(response=response):
                self.load.return_value = response
                result = await self.query()
                self.assertEqual(self.store, {})

    async def test_top_level_business_error_code_cannot_be_mistaken_for_an_option(self):
        self.load.return_value = api_result({"code": 403, "description": "denied"})
        result = await self.query()
        self.assertEqual(result["cache"]["reason"], "no_safe_static_fields")
        self.assertEqual(self.store, {})

    async def test_scope_supplier_failure_cannot_break_the_live_query(self):
        calls = 0

        def actual_grant():
            nonlocal calls
            calls += 1
            if calls > 1:
                raise RuntimeError("credential source unavailable")
            return self.grant

        result = await self.query(grant=actual_grant)
        self.assertEqual(result["cache"]["reason"], "scope_unavailable")
        self.connect.assert_not_awaited()
        self.load.assert_awaited_once()

    async def test_explicit_static_config_returns_only_safe_fields_and_can_hit(self):
        raw = {"vin": VIN, "vehicle_config": {"car_type": "modelx", "exterior_color": "PearlWhite",
            "wheel_type": "Turbine22", "seat_type": 2, "timestamp": 999999, "user_id": 123,
            "lat": 30.123456}, "charge_state": {"battery_level": 53}, "drive_state": {"latitude": 30.123456}}
        load = AsyncMock(return_value=raw)
        first = await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account)
        second = await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account)
        expected = {"vehicle_config": {"car_type": "modelx", "exterior_color": "PearlWhite", "wheel_type": "Turbine22", "seat_type": 2}}
        self.assertEqual(first["response"], expected)
        self.assertEqual(second["response"], expected)
        self.assertTrue(second["cache"]["hit"])
        self.assertEqual(second["response_scope"], "static_vehicle_config")
        self.assertNotIn("battery_level", str(self.store))
        self.assertNotIn("latitude", str(self.store))
        self.assertNotIn(VIN, str(self.store))
        load.assert_awaited_once()
        self.assertEqual(raw["vehicle_config"]["timestamp"], 999999)  # Original unchanged.

    async def test_static_config_still_projects_when_cache_is_disabled(self):
        os.environ.pop("FLEET_CACHE_DSN")
        load = AsyncMock(return_value={"vehicle_config": {"car_type": "modelx", "vin": VIN}, "vin": VIN})
        result = await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account)
        self.assertEqual(result["response"], {"vehicle_config": {"car_type": "modelx"}})
        self.assertTrue(result["partial_response"])
        self.connect.assert_not_awaited()

    async def test_static_config_does_not_pretend_missing_data_is_valid(self):
        load = AsyncMock(return_value={"vehicle_config": {"vin": VIN, "timestamp": 123}})
        result = await cache.cached_config(load, vin=VIN, grant=self.grant, account=self.account)
        self.assertFalse(result["ok"])
        self.assertEqual(self.store, {})

    async def test_one_async_psycopg_v3_connect_has_small_client_and_server_timeouts(self):
        # Exercise the real helper using a fake imported driver only.
        fake_connection = object()
        fake_driver = type("Driver", (), {"AsyncConnection": type("AsyncConnection", (), {"connect": AsyncMock(return_value=fake_connection)})})
        with patch.object(cache.importlib, "import_module", return_value=fake_driver) as imported:
            result = await REAL_CONNECT(DSN)
        self.assertIs(result, fake_connection)
        imported.assert_called_once_with("psycopg")
        self.assertEqual(fake_driver.AsyncConnection.connect.await_args.kwargs["connect_timeout"], 1)
        self.assertIn("statement_timeout=200", fake_driver.AsyncConnection.connect.await_args.kwargs["options"])

    async def test_read_timeout_falls_back_and_closes_without_retry(self):
        connection = Connection(self.store, self.sql)

        async def slow(*args):
            await asyncio.sleep(0.05)

        connection.execute = slow
        self.connect.side_effect = None
        self.connect.return_value = connection
        with patch.object(cache, "OPERATION_TIMEOUT", 0.001):
            result = await self.query()
        self.assertEqual(result["cache"]["status"], "unavailable")
        self.assertTrue(connection.closed)
        self.load.assert_awaited_once()

    async def test_real_connect_helper_enforces_deadline_without_real_driver_or_network(self):
        async def slow_connect(*args, **kwargs):
            await asyncio.sleep(0.05)

        fake_driver = type("Driver", (), {"AsyncConnection": type("AsyncConnection", (), {"connect": AsyncMock(side_effect=slow_connect)})})
        with patch.object(cache.importlib, "import_module", return_value=fake_driver), patch.object(cache, "CONNECT_TIMEOUT", 0.001):
            with self.assertRaises(asyncio.TimeoutError):
                await REAL_CONNECT(DSN)


if __name__ == "__main__":
    unittest.main()

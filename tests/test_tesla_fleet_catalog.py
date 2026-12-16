"""Regression checks for the official Fleet inventory and Live exposure boundary."""
import re
import unittest
from collections import Counter

from app.services.tesla_fleet_catalog import (
    FLEET_ENDPOINTS, REGIONAL_BASE_URLS, build_tool_definitions,
    get_endpoint, list_endpoints,
)


EXCLUDED = {
    "vehicle_erase_user_data", "vehicle_clear_pin_to_drive_admin",
    "vehicle_set_pin_to_drive", "vehicle_reset_pin_to_drive_pin",
    "vehicle_reset_valet_pin", "vehicle_speed_limit_clear_pin",
    "vehicle_speed_limit_clear_pin_admin", "vehicle_parental_controls_clear_pin_admin",
    "vehicle_set_valet_mode", "vehicle_speed_limit_activate",
    "vehicle_parental_controls_activate",
}
COMMANDS = set("""
actuate_trunk add_charge_schedule add_precondition_schedule adjust_volume
auto_conditioning_start auto_conditioning_stop cancel_software_update
charge_max_range charge_port_door_close charge_port_door_open charge_standard
charge_start charge_stop clear_pin_to_drive_admin door_lock door_unlock
erase_user_data flash_lights guest_mode honk_horn media_next_fav
media_next_track media_prev_fav media_prev_track media_toggle_playback
media_volume_down media_volume_up navigation_gps_request navigation_request
navigation_sc_request navigation_waypoints_request parental_controls_activate
parental_controls_clear_pin_admin parental_controls_deactivate
parental_controls_enable_setting parental_controls_set_speed_limit
remote_auto_seat_climate_request remote_auto_steering_wheel_heat_climate_request
remote_boombox remote_seat_cooler_request remote_seat_heater_request
remote_start_drive remote_steering_wheel_heat_level_request
remote_steering_wheel_heater_request remove_charge_schedule
remove_precondition_schedule reset_pin_to_drive_pin reset_valet_pin
schedule_software_update set_bioweapon_mode set_cabin_overheat_protection
set_charge_limit set_charging_amps set_climate_keeper_mode set_cop_temp
set_pin_to_drive set_preconditioning_max set_scheduled_charging
set_scheduled_departure set_sentry_mode set_temps set_valet_mode
set_vehicle_name speed_limit_activate speed_limit_clear_pin
speed_limit_clear_pin_admin speed_limit_deactivate speed_limit_set_limit
sun_roof_control trigger_homelink upcoming_calendar_entries window_control
""".split())


class FleetCatalogTests(unittest.TestCase):
    def test_complete_seven_page_inventory(self):
        self.assertEqual(len(FLEET_ENDPOINTS), 133)
        self.assertEqual(Counter(e["source_group"] for e in FLEET_ENDPOINTS.values()), {
            "vehicle-commands": 72, "vehicle-endpoints": 27, "energy": 16,
            "charging-endpoints": 3, "user-endpoints": 3, "partner-endpoints": 4,
            "vehicle-management": 8,
        })
        self.assertEqual({e["official_name"] for e in FLEET_ENDPOINTS.values()
                          if e["source_group"] == "vehicle-commands"}, COMMANDS)

    def test_public_inventory_excludes_only_user_bans_and_internal_transport(self):
        public = {e["id"] for e in list_endpoints()}
        self.assertEqual(len(public), 120)
        self.assertEqual(sum(e.get("capability_available") is not False for e in list_endpoints()), 119)
        self.assertEqual({i for i, e in FLEET_ENDPOINTS.items() if not e["enabled"]}, EXCLUDED)
        self.assertEqual({i for i, e in FLEET_ENDPOINTS.items() if e.get("internal_only")}, {
            "vehicle_signed_command", "vehicle_fleet_telemetry_config_jws",
        })
        for endpoint_id in EXCLUDED:
            endpoint = FLEET_ENDPOINTS[endpoint_id]
            self.assertFalse(endpoint["user_facing"])
            self.assertEqual(endpoint["excluded_reason"], "user_explicitly_excluded")
            self.assertNotIn(endpoint_id, public)

    def test_existing_pin_verification_remains_available_with_confirmation(self):
        public = {e["id"] for e in list_endpoints()}
        for endpoint_id in ("vehicle_speed_limit_deactivate", "vehicle_parental_controls_deactivate"):
            endpoint = FLEET_ENDPOINTS[endpoint_id]
            self.assertIn(endpoint_id, public)
            self.assertTrue(endpoint["requires_confirmation"])
            self.assertEqual(endpoint["parameters"]["properties"]["pin"]["pattern"], r"^[0-9]{4}$")
        self.assertIn("vehicle_parental_controls_enable_setting", public)
        self.assertIn("vehicle_parental_controls_set_speed_limit", public)

    def test_each_tool_name_and_metadata_are_usable(self):
        tools = build_tool_definitions()
        self.assertEqual(len(tools), 120)
        names = [t["name"] for t in tools]
        self.assertEqual(len(set(names)), 120)
        for name in names:
            self.assertRegex(name, r"^[a-zA-Z0-9_-]{1,64}$")
        for endpoint_id, endpoint in FLEET_ENDPOINTS.items():
            with self.subTest(endpoint=endpoint_id):
                self.assertEqual(endpoint_id, endpoint["id"])
                self.assertIn(endpoint["category"], ("query", "control", "admin"))
                self.assertIn(endpoint["domain"], ("vehicle", "energy", "charging", "account", "admin"))
                self.assertIn(endpoint["transport"], ("rest", "command_proxy", "signed_transport"))
                self.assertIn(endpoint["token_type"], ("user", "partner", "charging_client"))
                self.assertTrue(endpoint["description_zh"])
                self.assertTrue(endpoint["examples_zh"])
                self.assertNotIn("{{", str(endpoint))
                self.assertNotIn("confirmed", endpoint["parameters"]["properties"])
                self.assertEqual(set(endpoint["parameter_locations"]), set(endpoint["parameters"]["properties"]))

    def test_parameter_schema_and_path_requirements(self):
        def check(schema):
            self.assertIn(schema.get("type"), ("string", "number", "integer", "boolean", "object", "array"))
            if "required" in schema:
                self.assertIsInstance(schema["required"], list)
                self.assertTrue(set(schema["required"]) <= set(schema.get("properties", {})))
            for child in schema.get("properties", {}).values():
                check(child)
            if "items" in schema:
                check(schema["items"])
            if isinstance(schema.get("additionalProperties"), dict):
                check(schema["additionalProperties"])

        for endpoint in FLEET_ENDPOINTS.values():
            with self.subTest(endpoint=endpoint["id"]):
                check(endpoint["parameters"])
                for placeholder in re.findall(r"\{([^{}]+)\}", endpoint["path"]):
                    self.assertEqual(endpoint["parameter_locations"][placeholder], "path")
                    if placeholder != "vin":
                        self.assertIn(placeholder, endpoint["parameters"]["required"])

    def test_fleet_status_is_post_query_without_command_proxy(self):
        endpoint = FLEET_ENDPOINTS["vehicle_fleet_status"]
        self.assertEqual((endpoint["method"], endpoint["category"], endpoint["transport"]), ("POST", "query", "rest"))
        self.assertEqual(endpoint["parameters"]["required"], ["vins"])

    def test_vehicle_management_inventory_is_public_and_uses_correct_vin_location(self):
        expected = {
            "vehicle_options": ("GET", "/api/1/dx/vehicles/options", "query"),
            "vehicle_enterprise_payer": ("POST", "/api/1/dx/enterprise/v1/{vin}/payer", "path"),
            "vehicle_enterprise_roles": ("GET", "/api/1/dx/enterprise/v1/{vin}/roles", "path"),
            "vehicle_pricing": ("POST", "/api/1/dx/vehicles/pricing", None),
            "vehicle_eligible_subscriptions": ("GET", "/api/1/dx/vehicles/subscriptions/eligibility", "query"),
            "vehicle_eligible_upgrades": ("GET", "/api/1/dx/vehicles/upgrades/eligibility", "query"),
            "vehicle_warranty_details": ("GET", "/api/1/dx/warranty/details", "query"),
            "vehicle_specs": ("GET", "/api/1/vehicles/{vin}/specs", "path"),
        }
        public = {e["id"] for e in list_endpoints()}
        self.assertEqual({e["id"] for e in FLEET_ENDPOINTS.values()
                          if e["source_group"] == "vehicle-management"}, set(expected))
        for endpoint_id, (method, path, location) in expected.items():
            with self.subTest(endpoint=endpoint_id):
                endpoint = FLEET_ENDPOINTS[endpoint_id]
                self.assertIn(endpoint_id, public)
                self.assertEqual((endpoint["method"], endpoint["path"], endpoint["transport"]),
                                 (method, path, "rest"))
                if location:
                    self.assertEqual(endpoint["parameter_locations"]["vin"], location)
                    self.assertNotIn("vin", endpoint["parameters"]["required"])
                    self.assertIn("省略时", endpoint["parameters"]["properties"]["vin"]["description"])

    def test_pricing_is_post_query_with_dedicated_partner_scope(self):
        endpoint = FLEET_ENDPOINTS["vehicle_pricing"]
        self.assertEqual((endpoint["category"], endpoint["token_type"], endpoint["requires_confirmation"]),
                         ("query", "partner", False))
        self.assertEqual(endpoint["scopes"], ["vehicle_pricing_info"])
        self.assertEqual(set(endpoint["parameters"]["required"]), {"market", "model", "language"})
        props = endpoint["parameters"]["properties"]
        self.assertEqual(props["model"]["enum"], ["ms", "m3", "mx", "my", "ct"])
        self.assertIn("US", props["market"]["enum"])
        self.assertNotIn("CN", props["market"]["enum"])
        self.assertTrue(all(location == "body" for location in endpoint["parameter_locations"].values()))

    def test_specs_partner_scope_pricing_and_estimate_limits_are_explicit(self):
        endpoint = FLEET_ENDPOINTS["vehicle_specs"]
        self.assertEqual(endpoint["token_type"], "partner")
        self.assertEqual(endpoint["scopes"], ["vehicle_specs"])
        self.assertEqual(endpoint["estimated_cost_usd"], 0.1)
        self.assertIn("估计值", " ".join(endpoint["limitations"]))
        self.assertIn("可为空", " ".join(endpoint["limitations"]))

    def test_enterprise_payer_requires_confirmation_and_exclusive_payer(self):
        endpoint = FLEET_ENDPOINTS["vehicle_enterprise_payer"]
        self.assertEqual((endpoint["category"], endpoint["token_type"]), ("admin", "user"))
        self.assertTrue(endpoint["requires_confirmation"])
        self.assertEqual(endpoint["scopes"], ["enterprise_management"])
        self.assertEqual(endpoint["parameters"]["properties"]["role"]["enum"], ["CHARGING", "SUBSCRIPTION"])
        self.assertEqual(endpoint["parameters"]["oneOf"], [
            {"required": ["account_id"]}, {"required": ["federation_id"]},
        ])
        self.assertEqual(endpoint["parameters"]["required"], ["role"])
        self.assertTrue(endpoint["allow_empty_response"])
        self.assertEqual(endpoint["success_rule"], "http_2xx")
        self.assertEqual(endpoint["expected_http_status"], 204)
        self.assertIn("只表示请求已受理", " ".join(endpoint["limitations"]))
        self.assertEqual(FLEET_ENDPOINTS["vehicle_enterprise_roles"]["scopes"],
                         ["user_data", "enterprise_management"])

    def test_command_transport_does_not_claim_boombox_fallback(self):
        self.assertEqual(FLEET_ENDPOINTS["vehicle_navigation_gps_request"]["transport"], "rest")
        self.assertEqual(FLEET_ENDPOINTS["vehicle_navigation_request"]["transport"], "command_proxy")
        boombox = FLEET_ENDPOINTS["vehicle_remote_boombox"]
        self.assertFalse(boombox["capability_available"])
        self.assertEqual(boombox["transport"], "command_proxy")
        self.assertIn("尚未实现", boombox["unavailable_reason"])
        self.assertEqual(FLEET_ENDPOINTS["vehicle_fleet_telemetry_config_create"]["transport"], "command_proxy")

    def test_partner_and_business_charging_auth_are_separate(self):
        for endpoint in FLEET_ENDPOINTS.values():
            if endpoint["source_group"] == "partner-endpoints":
                self.assertEqual(endpoint["token_type"], "partner")
        for endpoint_id in ("vehicle_data_report", "vehicle_data_report_request"):
            self.assertEqual(FLEET_ENDPOINTS[endpoint_id]["token_type"], "partner")
        self.assertEqual(FLEET_ENDPOINTS["charging_sessions"]["token_type"], "charging_client")
        self.assertEqual(FLEET_ENDPOINTS["charging_sessions"]["authentication"], "business_fleet_api_credentials")
        self.assertEqual(set(REGIONAL_BASE_URLS), {"CN", "NA", "EU"})

    def test_invoice_is_pdf_and_requires_invoice_id(self):
        invoice = FLEET_ENDPOINTS["charging_invoice"]
        self.assertEqual(invoice["response_format"], "pdf")
        self.assertEqual(invoice["path"], "/api/1/dx/charging/invoice/{id}")
        self.assertEqual(invoice["parameters"]["required"], ["id"])

    def test_energy_success_formats_are_explicit(self):
        self.assertEqual(FLEET_ENDPOINTS["energy_backup"]["expected_response"], {"path": "response.code", "equals": 201})
        self.assertEqual(FLEET_ENDPOINTS["energy_grid_import_export"]["expected_response"], {"path": "response.code", "equals": 204})
        self.assertEqual(FLEET_ENDPOINTS["energy_time_of_use_settings"]["expected_response"], {"path": "response.response.code", "equals": 201})
        self.assertTrue(FLEET_ENDPOINTS["energy_tariff_rate"]["allow_empty_response"])

    def test_calendar_history_kinds_remain_separate(self):
        backup = FLEET_ENDPOINTS["energy_backup_history"]
        energy = FLEET_ENDPOINTS["energy_energy_history"]
        self.assertEqual(backup["path"], energy["path"])
        self.assertNotEqual(backup["parameters"]["properties"]["kind"]["default"], energy["parameters"]["properties"]["kind"]["default"])

    def test_explicit_official_ranges_prevent_false_charge_limit_success(self):
        props = FLEET_ENDPOINTS["vehicle_set_charge_limit"]["parameters"]["properties"]
        self.assertEqual((props["percent"]["minimum"], props["percent"]["maximum"]), (50, 100))
        volume = FLEET_ENDPOINTS["vehicle_adjust_volume"]["parameters"]["properties"]["volume"]
        self.assertEqual((volume["minimum"], volume["maximum"]), (0, 11))
        for field, limits in (("lat", (-90, 90)), ("lon", (-180, 180))):
            prop = FLEET_ENDPOINTS["vehicle_navigation_gps_request"]["parameters"]["properties"][field]
            self.assertEqual((prop["minimum"], prop["maximum"]), limits)

    def test_explicit_mode_enums(self):
        expected = {
            ("vehicle_set_climate_keeper_mode", "climate_keeper_mode"): [0, 1, 2, 3],
            ("vehicle_set_cop_temp", "cop_temp"): [0, 1, 2],
            ("vehicle_remote_steering_wheel_heat_level_request", "level"): [0, 1, 3],
            ("energy_operation", "default_real_mode"): ["autonomous", "self_consumption"],
            ("energy_grid_import_export", "customer_preferred_export_rule"): ["battery_ok", "pv_only", "never"],
        }
        for (endpoint_id, arg), values in expected.items():
            self.assertEqual(FLEET_ENDPOINTS[endpoint_id]["parameters"]["properties"][arg]["enum"], values)

    def test_tariff_requires_at_least_one_season_without_claiming_full_validation(self):
        tariff = FLEET_ENDPOINTS["energy_time_of_use_settings"]["parameters"]["properties"]["tou_settings"]["properties"]["tariff_content_v2"]
        self.assertIn("seasons", tariff["required"])
        self.assertEqual(tariff["properties"]["seasons"]["minProperties"], 1)
        self.assertIn("最终由 Tesla 校验", " ".join(FLEET_ENDPOINTS["energy_time_of_use_settings"]["limitations"]))

    def test_lookup_list_and_tool_definitions_do_not_leak_mutation(self):
        endpoint = get_endpoint("fleet_vehicle_set_charge_limit")
        endpoint["parameters"]["properties"]["percent"]["maximum"] = 999
        public = list_endpoints()
        public[0]["parameters"]["properties"].clear()
        tools = build_tool_definitions()
        tools[0]["parameters"]["properties"].clear()
        self.assertEqual(FLEET_ENDPOINTS["vehicle_set_charge_limit"]["parameters"]["properties"]["percent"]["maximum"], 100)
        self.assertTrue(FLEET_ENDPOINTS[public[0]["id"]]["parameters"]["properties"])


if __name__ == "__main__":
    unittest.main()

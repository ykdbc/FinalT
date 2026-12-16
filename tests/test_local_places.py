"""Offline map fixtures for spoken locality disambiguation."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app.services import local_places as places
from app.services.errors import ServiceError


def village(name, *, town="鄣吴镇", district="安吉县", city="湖州市", lat=30.6):
    return {"name": name, "uid": city + district + town + name,
            "province": "浙江省", "city": city, "district": district, "town": town,
            "location": {"lat": lat, "lng": 119.7}, "tag": "行政地标;村庄"}


class LocalPlacesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests = []
        self.regional = []
        self.suggestions = []
        self.current = {"city": "湖州市", "district": "安吉县"}

        async def respond(client, path, **params):
            self.requests.append((path, params))
            if path == "reverse_geocoding/v3/":
                return {"result": {"addressComponent": self.current}}
            if path == "place/v3/region":
                return {"results": self.regional}
            if path == "place/v3/suggestion":
                return {"status": 0, "results": self.suggestions}
            raise AssertionError(path)

        for mock in (patch.object(places, "_get", side_effect=respond),
                     patch.object(places.httpx, "AsyncClient")):
            mock.start()
            self.addCleanup(mock.stop)

    def calls(self, path):
        return [params for route, params in self.requests if route == path]

    async def test_implicit_county_uses_position_and_rejects_outside_suggestions(self):
        self.suggestions = [dict(village("上吴村", district="德清县", lat=30.1), address="安吉县界附近"),
                            village("上吴村", city="杭州市", lat=30.2),
                            village("上吴村")]
        for coord_type, system in ((1, "wgs84ll"), (2, "gcj02ll")):
            with self.subTest(coord_type=coord_type):
                self.requests.clear()
                result = await places.search(places.parse("上吴村"), 30.5, 119.6, coord_type=coord_type)
                reverse, = self.calls("reverse_geocoding/v3/")
                self.assertEqual(reverse["location"], "30.5,119.6")
                self.assertEqual(reverse["coordtype"], system)
                regional = self.calls("place/v3/region")
                self.assertEqual({p["region"] for p in regional}, {"安吉县"})
                self.assertIn("shangwucun", {p["query"] for p in regional})
                suggestion, = self.calls("place/v3/suggestion")
                self.assertEqual(suggestion["query"], "swc")
                self.assertEqual(suggestion["location"], "30.5,119.6")
                self.assertEqual(int(suggestion["coord_type"]), coord_type)
                self.assertEqual(result["region"], "安吉县")
                self.assertTrue(result["locality_confirmed"])
                self.assertEqual([p["lat"] for p in result["pois"]], [30.6])

    async def test_explicit_county_overrides_location_even_for_a_namesake(self):
        self.current = {"city": "杭州市", "district": "西湖区"}
        self.regional = [village("上吴村", city="杭州市", district="西湖区", lat=30.2),
                         village("上吴村")]
        result = await places.search(places.parse("上吴村", "安吉县"), 30.2, 120.1)
        self.assertFalse(self.calls("reverse_geocoding/v3/"))
        self.assertEqual({p["region"] for p in self.calls("place/v3/region")}, {"安吉县"})
        self.assertNotIn("30.2,120.1", [p.get("location") for _, p in self.requests])
        self.assertTrue(result["locality_confirmed"])
        self.assertEqual([p["lat"] for p in result["pois"]], [30.6])

    async def test_spoken_letters_override_bad_transcription_and_match_only_last_name(self):
        self.regional = [village("藏吴村"), village("鄣吴村"), village("上吴村", town="杭垓镇")]
        self.suggestions = [village("横山坞村"), village("白水湾村"), village("上吴村")]
        target = places.parse("鄣吴镇、藏吴村", initials="S W C")
        self.assertEqual((target.town, target.name), ("鄣吴镇", "藏吴村"))
        result = await places.search(target, 30.5, 119.6)
        self.assertEqual({p["query"] for p in self.calls("place/v3/suggestion")}, {"swc"})
        self.assertTrue(result["locality_confirmed"])
        self.assertEqual([(p["town"], p["name"]) for p in result["pois"]], [("鄣吴镇", "上吴村")])

    async def test_explicit_initials_never_relax_to_wrong_letters_or_partial_matches(self):
        self.regional = [village("鄣吴村"), village("上吴新村"), village("新上吴村")]
        self.suggestions = [village("吴村"), village("上吴村委会"), village("上吴村", district="德清县")]
        result = await places.search(places.parse("鄣吴村", initials="sWc"), 30.5, 119.6)
        self.assertFalse(result["locality_confirmed"])
        self.assertEqual(result["pois"], [])

    async def test_letters_with_no_parent_use_current_county_and_real_position(self):
        self.regional = [village("藏吴村")]
        self.suggestions = [dict(village("上吴村", district="德清县", lat=30.1), address="安吉县界附近"), village("上吴村")]
        result = await places.search(places.parse("藏吴村", initials="SWC"), 30.5, 119.6)
        suggestion, = self.calls("place/v3/suggestion")
        self.assertEqual((suggestion["query"], suggestion["location"]), ("swc", "30.5,119.6"))
        self.assertTrue(result["locality_confirmed"])
        self.assertEqual([(p["name"], p["lat"]) for p in result["pois"]], [("上吴村", 30.6)])

    async def test_same_name_in_two_towns_needs_selection_but_duplicate_uid_does_not(self):
        self.regional = [village("上吴村"), village("上吴村", town="杭垓镇", lat=30.7)]
        self.suggestions = [village("上吴村")]
        target = places.parse("上吴村", initials="swc")
        result = await places.search(target, 30.5, 119.6)
        self.assertFalse(result["locality_confirmed"])
        self.assertCountEqual([p["town"] for p in result["pois"]], ["鄣吴镇", "杭垓镇"])
        self.regional.pop()
        result = await places.search(target, 30.5, 119.6)
        self.assertTrue(result["locality_confirmed"])
        self.assertEqual(len(result["pois"]), 1)

    async def test_without_spelled_letters_fuzzy_options_survive_for_selection(self):
        self.regional = [village("吴村", town="杭垓镇"), village("上吴村"),
                         village("上吴村委会"), dict(village("藏吴村"), tag="公交车站")]
        result = await places.search(places.parse("藏吴村"), 30.5, 119.6)
        self.assertFalse(result["locality_confirmed"])
        self.assertCountEqual([p["name"] for p in result["pois"]], ["上吴村", "吴村"])

    async def test_missing_town_can_be_verified_from_administrative_address(self):
        self.suggestions = [dict(village("上吴村", town=""), address="浙江省湖州市安吉县鄣吴镇上吴村"),
                            dict(village("上吴村", town="杭垓镇"), address="安吉县鄣吴镇上吴村")]
        result = await places.search(places.parse("鄣吴镇藏吴村", "安吉县", initials="SWC"), 0, 0)
        self.assertTrue(result["locality_confirmed"])
        self.assertEqual(result["pois"][0]["town"], "鄣吴镇")
        self.assertFalse(self.calls("reverse_geocoding/v3/"))

    async def test_missing_town_checks_coordinates_once_and_keeps_explicit_spelling(self):
        self.suggestions = [village("上吴村", town=""), village("藏吴村", town="")]
        self.regional = self.suggestions
        for actual in ("鄣吴镇", "杭垓镇", ""):
            self.requests.clear()
            self.current["town"] = actual
            result = await places.search(places.parse("鄣吴镇藏吴村", "安吉县", initials="SWC"), 0, 0)
            self.assertEqual([p["name"] for p in result["pois"]], ["上吴村"] if actual == "鄣吴镇" else [])
            reverse, = self.calls("reverse_geocoding/v3/")
            self.assertEqual((reverse["location"], reverse["coordtype"]), ("30.6,119.7", "gcj02ll"))

    async def test_missing_county_cannot_become_an_unbounded_search(self):
        self.current = {"city": "湖州市"}
        with self.assertRaises(ServiceError):
            await places.search(places.parse("上吴村"), 30.5, 119.6)
        self.assertFalse(self.calls("place/v3/region"))
        self.assertFalse(self.calls("place/v3/suggestion"))

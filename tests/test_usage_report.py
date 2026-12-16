"""Offline fixtures for the stdlib-only usage report."""
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts import usage as report


def event(at="2026-12-14T12:00:00+08:00", **overrides):
    row = dict(model="gpt-4.1-mini-2025-04-14", purpose="trip_route", session="deadbeef",
               request="0123456789abcdef", status="completed")
    row.update(overrides)
    return json.dumps({"timestamp": at, "source": "USAGE", "message": "do-not-print", "usage": row})


class UsageReportTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)

    def write(self, *lines, name="events.log"):
        (self.logs / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def cli(self, *args):
        out = io.StringIO()
        with patch.dict(os.environ, {"APP_LOG_DIR": str(self.logs)}), redirect_stdout(out):
            self.assertEqual(report.main(args), 0)
        return out.getvalue()

    def test_totals_and_weighted_cache_exclude_unknowns_without_hiding_known_counts(self):
        self.write(event(input_tokens=100, cached_tokens=80, output_tokens=3, total_tokens=103),
                   event(input_tokens=300, cached_tokens=0, output_tokens=10, total_tokens=310),
                   event(input_tokens=500, output_tokens=0, total_tokens=500, purpose="web_search"),
                   event(status="timeout"), event(model="gpt-other", input_tokens=400, cached_tokens=401))
        groups = report.summarize(report.records(self.logs, report.BEIJING))
        stats = groups["gpt-4.1-mini-2025-04-14", "合计"]
        self.assertEqual((stats["requests"], stats["not_completed"]), (4, 1))
        self.assertEqual([stats[key] for key in report.TOKENS], [900, 80, 320, 13, 913])
        self.assertEqual(report.metric(stats, "uncached_tokens"), "320（未知2条）")
        self.assertEqual(report.metric(stats, "total_tokens"), "913（未知1条）")
        self.assertEqual(report.hit_rate(stats), "20.00%")
        self.assertEqual(report.hit_rate(groups["gpt-other", "合计"]), "未知")
        self.assertEqual(groups["gpt-4.1-mini-2025-04-14", "web_search"]["requests"], 1)

    def test_confirmed_seconds_never_include_an_interrupted_sessions_last_update(self):
        self.write(event(purpose="live_audio", model="gpt-live-1.1", seconds=24),
                   event(purpose="live_audio", model="gpt-live-1.1", seconds=8, status="unconfirmed"),
                   event(purpose="live_audio", model="gpt-live-1.1", status="unconfirmed"),
                   event(purpose="place_audio", model="gpt-transcribe", seconds=2.5))
        groups = report.summarize(report.records(self.logs, timezone.utc))
        live = groups["gpt-live-1.1", "live_audio"]
        self.assertEqual(report.metric(live, "seconds"), "24")
        self.assertEqual(report.metric(live, "unconfirmed_seconds"), "8（未知1条）")
        self.assertEqual(report.metric(live, "total_tokens"), "—")
        self.assertEqual(groups["gpt-transcribe", "合计"]["seconds"], 2.5)

    def test_local_and_utc_dates_are_inclusive_across_rotations(self):
        self.write(event("2026-12-13T15:59:59Z", turn=1), event("2026-12-13T16:00:00Z", turn=2), name="events.log.2")
        self.write(event("2026-12-14T23:59:59.999+08:00", turn=3), name="events.log.1")
        self.write(event("2026-12-15T00:00:00+08:00", turn=4))
        self.write(event(turn=5), name="events.log.old")
        day = date(2026, 12, 14)
        for tz, expected in ((report.BEIJING, [2, 3]), (timezone.utc, [3, 4])):
            rows = report.records(self.logs, tz, day, day)
            self.assertEqual([r["turn"] for r in rows], expected)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            report.main(["--from", "2026-12-15", "--to", "2026-12-14"])

    def test_filters_and_details_never_dump_raw_logs(self):
        self.write(event(turn=7, tool="navigate_place", extra="private prompt", request="secret-key", input_tokens=True),
                   event(session="deafbeef"), event(model="gpt-another"), event(purpose="trip_destination"),
                   event().replace("USAGE", "NAVIGATION"), '{"incomplete":', "null", event(at="bad"))
        output = self.cli("--utc", "--model", "gpt-4.1-mini", "--purpose", "trip_route", "--session", "deadbeef",
                          "--from", "2026-12-14", "--to", "2026-12-14", "--details", "--log-dir", str(self.logs))
        self.assertIn("2026-12-14T04:00:00+00:00", output)
        self.assertIn("deadbeef\t7\tunknown", output)
        self.assertIn("\tnavigate_place\tcompleted", output)
        self.assertIn("合计\t1\t0", output)
        for prohibited in ("secret-key", "do-not-print", "private prompt", "deafbeef", "trip_destination", "another"):
            self.assertNotIn(prohibited, output)
        self.assertIn("没有符合条件", self.cli("--model", "gpt-none"))

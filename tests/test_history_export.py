import asyncio
import gzip
import io
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import history_export as h


NOW = datetime(2026, 12, 12, 10, 30, tzinfo=UTC)
PV = {"entity_id": "sensor.solcast_pv_forecast_tomorrow", "state": "2.53",
      "last_updated": NOW.isoformat(), "attributes": {"unit_of_measurement": "kWh",
      "estimate_1234_abcd_5678_ef90": 1.65, "api_key": "do-not-export",
      "detailedForecast": [{"period_start": NOW.isoformat(), "pv_estimate": 0.1,
                            "pv_estimate10": 0.02, "pv_estimate90": 0.3}]}}


class FakeCore:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        pass
    async def call(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self.fail:
            raise RuntimeError("unavailable")
        if command == "recorder/list_statistic_ids":
            return [{"statistic_id": i, "unit_of_measurement": "kWh", "has_sum": True}
                    for i in ("sensor.inverter_total_production", "sensor.gps_location", "sensor.other")]
        if command == "recorder/statistics_during_period":
            return {i: [{"start": 1760000000000, "end": 1760003600000, "sum": 10, "change": 2}]
                    for i in kwargs["statistic_ids"]}
        if command == "history/history_during_period":
            return {i: [{"s": "2.5", "lu": 1760000000}, {"s": "private text", "lu": 1760000001}]
                    for i in kwargs["entity_ids"]}
        raise AssertionError(command)


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def test_forecast_allowlist(self):
        row = h.forecast_observation([PV], NOW)[0]
        self.assertEqual(row["state"], 2.53)
        self.assertEqual(row["unit"], "kWh")
        self.assertEqual(row["attributes"]["estimate_1234_abcd_5678_ef90"], 1.65)
        self.assertEqual(row["attributes"]["detailedForecast"][0]["pv_estimate90"], 0.3)
        self.assertNotIn("api_key", row["attributes"])
        self.assertFalse(h.safe_id("sensor.gps_location"))
    def test_archive_persistence_and_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            h.save_forecasts([PV], NOW, 1, directory)
            h.save_forecasts([PV], NOW, 1, directory)
            files = list(directory.glob("*.json.gz"))
            self.assertEqual(len(files), 1)
            with gzip.open(files[0], "rt") as handle:
                self.assertEqual(json.load(handle)[0]["state"], 2.53)
            h.save_forecasts([PV], NOW + timedelta(days=2), 1, directory)
            self.assertEqual(len(list(directory.glob("*.json.gz"))), 1)
    def test_priority_and_newest_windows(self):
        patterns = ["sensor.*inverter*", "sensor.custom"]
        self.assertEqual(h.priority_rank("sensor.inverter_total_production", {}, patterns), 0)
        self.assertEqual(h.priority_rank("sensor.custom", {}, patterns), 0)
        self.assertEqual(h.priority_rank("sensor.temperature", {}, patterns), 1)
        self.assertEqual(h.priority_rank("sensor.other", {}, patterns), 2)
        start = NOW - timedelta(days=3)
        groups = [[f"sensor.priority_{i}" for i in range(10)], ["sensor.other"]]
        requests = list(h.statistics_requests(groups, start, NOW, "hour", 1))
        self.assertEqual(requests[0][1:], (NOW - timedelta(days=1), NOW))
        self.assertEqual(requests[1][1:], requests[0][1:])
        self.assertEqual(requests[2][1:], (NOW - timedelta(days=2), NOW - timedelta(days=1)))
        self.assertEqual(requests[-1][0], ["sensor.other"])

    def test_budget(self):
        f = io.StringIO()
        b = h.Budget(12)
        self.assertTrue(b.write(f, {"x": 1}))
        self.assertFalse(b.write(f, {"x": 2}))
        self.assertEqual(f.getvalue(), '{"x":1}\n')
    async def test_standard_no_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCore()
            result = await h.export_history(Path(tmp), lambda: fake, [], {}, NOW)
            self.assertEqual(result["status"], "disabled")
            self.assertEqual(fake.calls, [])
    async def test_energy_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = FakeCore()
            options = {"history_profile": "energy", "history_state_days": 1,
                       "statistics_hourly_days": 1, "statistics_daily_days": 1,
                       "statistics_monthly_days": 1, "statistics_five_minute_days": 1}
            with patch.object(h, "ARCHIVE_DIR", root / "archive"):
                result = await h.export_history(root, lambda: fake, [PV], options, NOW)
            self.assertEqual(result["status"], "complete")
            report = json.loads((root / "statistics/coverage-report.json").read_text())
            self.assertEqual(sum(b["limit_bytes"] for b in report["budgets"].values()), report["budget_uncompressed_bytes"])
            self.assertEqual(sum(b["used_bytes"] for b in report["budgets"].values()), result["bytes"])
            self.assertEqual(list(report["periods"])[0], "hourly")
            meta = json.loads((root / "statistics/metadata.json").read_text())
            self.assertEqual([m["statistic_id"] for m in meta], ["sensor.inverter_total_production"])
            for name in ("hourly", "daily", "monthly", "five-minute"):
                rows = [json.loads(x) for x in (root / f"statistics/{name}.jsonl").read_text().splitlines()]
                self.assertEqual(rows[0]["change"], 2)
            hist = (root / "history/entity-states.jsonl").read_text()
            self.assertNotIn("private text", hist)
            self.assertIn("2.5", hist)
    async def test_partial_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(h, "ARCHIVE_DIR", root / "archive"):
                result = await h.export_history(root, lambda: FakeCore(True), [PV], {"history_profile": "full"}, NOW)
            self.assertEqual(result["status"], "partial")
            self.assertTrue((root / "statistics/coverage-report.json").exists())
            self.assertTrue((root / "forecasts/solcast-current.json").exists())


if __name__ == "__main__":
    unittest.main()

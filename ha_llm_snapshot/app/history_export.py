"""Read-only, bounded Recorder exports and persistent PV forecast observations."""
from __future__ import annotations

import asyncio
import json
import gzip
from fnmatch import fnmatchcase
import logging
import math
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

LOGGER = logging.getLogger(__name__)
ARCHIVE_DIR = Path("/data/forecast_archive")
SAFE_ID = re.compile(r"^(?:sensor\.[a-z0-9_]+|[a-z0-9_]+:[a-z0-9_]+)$")
PRIVATE = re.compile(r"presence|occupancy|motion|location|latitude|longitude|gps|person|tracker|distance|ssid|bssid|phone|password|token|secret|camera|alarm|lock|bedroom|bluetooth", re.I)
ENERGY = re.compile(r"energy|power|voltage|current|battery|solar|solcast|forecast|inverter|deye|nibe|heat_pump|goe|charge|consumption|production|grid|pv|temperature|humidity|irradiance|weather|electric|gas|water|soc|kwh", re.I)
DEFAULT_PRIORITY = "sensor.*inverter*,sensor.*deye*,sensor.*solcast*,sensor.*nibe*,sensor.*goe*,sensor.*solar*,sensor.*pv*,sensor.*battery*"
FORECAST = re.compile(r"solcast|solar_forecast|forecast_solar", re.I)
STAT_FIELDS = {"start", "end", "mean", "min", "max", "state", "sum", "change", "last_reset"}
FORECAST_FIELDS = {"detailedForecast", "detailedHourly", "detailedForecastLow", "detailedForecastHigh", "detailedHourlyLow", "detailedHourlyHigh", "forecast", "forecasts", "estimate", "estimate10", "estimate90", "pv_estimate", "pv_estimate10", "pv_estimate90", "period_start", "period_end", "period", "last_updated", "last_attempt", "forecast_today", "forecast_tomorrow", "estimate_low", "estimate_high", "site", "site_id"}
FORECAST_FIELDS_LOWER = {k.lower() for k in FORECAST_FIELDS}
SITE_FIELD = re.compile(r"^(?:(?:estimate(?:10|90)?|detailedforecast|detailedhourly)_)?[0-9a-f]{4}(?:_[0-9a-f]{4}){3}$", re.I)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def safe_id(identifier):
    return isinstance(identifier, str) and SAFE_ID.fullmatch(identifier) and not PRIVATE.search(identifier)


def energy_id(identifier, attributes=None):
    attributes = attributes or {}
    return bool(ENERGY.search(identifier) or attributes.get("device_class") in {
        "energy", "power", "voltage", "current", "battery", "temperature",
        "humidity", "irradiance", "power_factor", "frequency", "gas", "water",
    })


def priority_rank(identifier, attributes, patterns):
    if any(fnmatchcase(identifier, pattern) for pattern in patterns):
        return 0
    return 1 if energy_id(identifier, attributes) else 2


def statistics_windows(start, end, period, batch_days):
    if period in ("month", "day"):
        yield start, end
        return
    stop = end
    while stop > start:
        cursor = max(start, stop - timedelta(days=batch_days))
        yield cursor, stop
        stop = cursor


def statistics_requests(groups, start, end, period, batch_days):
    # Within each priority tier, give every batch the newest window first.
    for group in groups:
        for cursor, stop in statistics_windows(start, end, period, batch_days):
            for batch in chunks(group, 8):
                yield batch, cursor, stop


def chunks(items, size):
    for index in range(0, len(items), size):
        yield items[index:index + size]


def clean_forecast(value):
    # Only numbers, ISO-like timestamps, and known forecast keys. No free text.
    if number(value) or value is None:
        return value
    if isinstance(value, str):
        if re.fullmatch(r"[0-9TtZz:+. -]{10,40}|PT[0-9]+[MH]", value):
            return value
        try:
            parsed = float(value)
            return parsed if math.isfinite(parsed) else None
        except ValueError:
            return None
    if isinstance(value, list):
        return [clean_forecast(v) for v in value[:4000]]
    if isinstance(value, dict):
        return {k: clean_forecast(v) for k, v in value.items()
                if k.lower() in FORECAST_FIELDS_LOWER or SITE_FIELD.fullmatch(k)}
    return None


def forecast_observation(states, now):
    rows = []
    for state in states:
        identifier = state.get("entity_id", "")
        if not safe_id(identifier) or not FORECAST.search(identifier):
            continue
        attributes = state.get("attributes") or {}
        rows.append({"entity_id": identifier, "observed_at": now.isoformat(),
                     "source_last_updated": clean_forecast(state.get("last_updated")),
                     "unit": attributes.get("unit_of_measurement") if attributes.get("unit_of_measurement") in ("kWh", "Wh", "kW", "W") else None,
                     "state": clean_forecast(state.get("state")),
                     "attributes": clean_forecast(attributes)})
    return rows


def save_forecasts(states, now, retention_days=365, directory=ARCHIVE_DIR):
    rows = forecast_observation(states, now)
    directory.mkdir(parents=True, exist_ok=True)
    # First successful observation per UTC hour; atomic replacement, survives restart.
    path = directory / (now.strftime("%Y%m%dT%HZ") + ".json.gz")
    if any(row["state"] is not None or row["attributes"] for row in rows) and not path.exists():
        temp = path.with_suffix(".tmp")
        with gzip.open(temp, "wt", encoding="utf-8") as handle:
            json.dump(rows, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        temp.replace(path)
    cutoff = (now - timedelta(days=retention_days)).strftime("%Y%m%dT%HZ")
    for old in directory.glob("*.json.gz"):
        stamp = old.name.removesuffix(".json.gz")
        if re.fullmatch(r"\d{8}T\d{2}Z", stamp) and stamp < cutoff:
            old.unlink(missing_ok=True)
    return rows


async def forecast_loop(client_factory, options_loader):
    while True:
        try:
            options = options_loader()
            if options.get("archive_pv_forecasts", False):
                async with client_factory() as client:
                    states = await asyncio.wait_for(client.call("get_states"), 45)
                save_forecasts(states, datetime.now(UTC), int(options.get("forecast_retention_days", 365)))
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.warning("Forecast observation unavailable; will retry next hour")
        now = datetime.now(UTC)
        next_hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        await asyncio.sleep(max(1, (next_hour - now).total_seconds()))


class Budget:
    def __init__(self, maximum):
        self.maximum = maximum
        self.used = 0

    def write(self, handle, row):
        data = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        size = len(data.encode("utf-8"))
        if self.used + size > self.maximum:
            return False
        handle.write(data)
        self.used += size
        return True


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


async def export_history(root, client_factory, states, options, now):
    profile = options.get("history_profile", "standard")
    if profile == "standard":
        return {"profile": profile, "status": "disabled"}
    out = root / "statistics"
    out.mkdir(parents=True, exist_ok=True)
    total_budget = int(options.get("history_max_mb", 200)) * 1024 * 1024
    budgets = {name: Budget(total_budget * share // 100) for name, share in {
        "hourly": 50, "daily": 15, "monthly": 5, "five-minute": 15,
        "states": 10, "forecasts": 5,
    }.items()}
    patterns = [p.strip() for p in options.get("history_priority_entities", DEFAULT_PRIORITY).split(",") if p.strip()]
    def rank(identifier):
        return priority_rank(identifier, state_map.get(identifier, {}).get("attributes"), patterns)
    state_map = {s.get("entity_id"): s for s in states}
    report = {"profile": profile, "status": "complete", "errors": [], "periods": {},
              "budget_uncompressed_bytes": total_budget, "metadata_discovered": 0,
              "priority_patterns": patterns, "budgets": {} }
    errors = report["errors"]
    max_seconds = int(options.get("history_timeout_minutes", 20)) * 60
    deadline = asyncio.get_running_loop().time() + max_seconds
    phase_deadline = deadline

    async def call(client, command, **kwargs):
        remaining = min(deadline, phase_deadline) - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError("export time limit")
        return await asyncio.wait_for(client.call(command, **kwargs), min(45, remaining))

    def selected(identifier):
        return safe_id(identifier) and (profile == "full" or energy_id(identifier, state_map.get(identifier, {}).get("attributes")))

    try:
        async with client_factory() as client:
            metadata = await call(client, "recorder/list_statistic_ids")
            if not isinstance(metadata, list):
                raise ValueError("unexpected metadata response")
            report["metadata_discovered"] = len(metadata)
            entries = []
            for item in metadata:
                identifier = item.get("statistic_id", "")
                if not selected(identifier):
                    continue
                row = {k: item[k] for k in ("statistic_id", "has_mean", "has_sum", "mean_type",
                                            "unit_of_measurement", "statistics_unit_of_measurement",
                                            "unit_class") if k in item}
                # Unit of returned statistics can be the current entity display unit.
                row["display_unit"] = state_map.get(identifier, {}).get("attributes", {}).get("unit_of_measurement")
                entries.append(row)
            entries.sort(key=lambda r: (rank(r["statistic_id"]), r["statistic_id"]))
            dump(out / "metadata.json", entries)
            ids = [r["statistic_id"] for r in entries]
            end = now.replace(minute=0, second=0, microsecond=0)
            groups = [[i for i in ids if rank(i) == tier] for tier in range(3)]
            periods = [
                ("hour", "hourly", int(options.get("statistics_hourly_days", 365)), 31, 45),
                ("day", "daily", int(options.get("statistics_daily_days", 1095)), 366, 15),
                ("month", "monthly", int(options.get("statistics_monthly_days", 3650)), 366, 5),
                ("5minute", "five-minute", int(options.get("statistics_five_minute_days", 7)), 1, 15),
            ]
            for period, name, days, batch_days, time_share in periods:
                budget = budgets[name]
                phase_deadline = min(deadline, asyncio.get_running_loop().time() + max_seconds * time_share / 100)
                coverage = {i: {"rows": 0, "first": None, "last": None, "successful_requests": 0, "failed_requests": 0} for i in ids}
                # Keep month/day requests as a single interval per batch to avoid
                # splitting local calendar buckets and duplicating partial sums.
                start = end - timedelta(days=days)
                info = {"requested_start": start.isoformat(), "requested_end": end.isoformat(),
                        "coverage": coverage, "truncated": False}
                report["periods"][name] = info
                with (out / (name + ".jsonl")).open("w", encoding="utf-8") as handle:
                    for batch, cursor, stop in statistics_requests(groups, start, end, period, batch_days):
                        if info["truncated"]:
                            break
                        if asyncio.get_running_loop().time() >= phase_deadline:
                            info["truncated"] = True
                            info["limit"] = "time"
                            break
                        try:
                            result = await call(client, "recorder/statistics_during_period",
                                start_time=cursor.isoformat(), end_time=stop.isoformat(),
                                statistic_ids=batch, period=period,
                                types=["mean", "min", "max", "state", "sum", "change"])
                            if not isinstance(result, dict):
                                raise ValueError("unexpected statistics response")
                        except Exception as exc:
                            errors.append({"period": name, "start": cursor.isoformat(), "ids": batch, "error": type(exc).__name__})
                            for i in batch:
                                coverage[i]["failed_requests"] += 1
                            if isinstance(exc, (TimeoutError, ConnectionError)):
                                info["truncated"] = True
                                info["limit"] = "request"
                                break
                            continue
                        for identifier in batch:
                            cov = coverage[identifier]
                            cov["successful_requests"] += 1
                            rows = result.get(identifier, [])
                            # Core returns rows in chronological order; keep the latest first
                            # when a size cap is reached mid-response.
                            for raw in reversed(rows):
                                row = {k: v for k, v in raw.items() if k in STAT_FIELDS and
                                       (v is None or number(v) or (k in {"start", "end", "last_reset"} and isinstance(v, str) and clean_forecast(v) is not None))}
                                if row.get("start") is None:
                                    continue
                                if not budget.write(handle, {"statistic_id": identifier, **row}):
                                    info["truncated"] = True
                                    info["limit"] = "bytes"
                                    break
                                cov["rows"] += 1
                                cov["first"] = row["start"] if cov["first"] is None else min(cov["first"], row["start"])
                                cov["last"] = row["start"] if cov["last"] is None else max(cov["last"], row["start"])
                            if info["truncated"]:
                                break
            budget = budgets["states"]
            phase_deadline = deadline
            # Numeric sensor states plus automation timestamps, no attributes/free text.
            days = int(options.get("history_state_days", 7))
            history_ids = sorted((i for i in state_map if isinstance(i, str) and
                (selected(i) or (profile == "full" and re.fullmatch(r"automation\.[a-z0-9_]+", i) and not PRIVATE.search(i)))),
                key=lambda i: (rank(i), not FORECAST.search(i), i))
            history_out = root / "history"
            history_out.mkdir(exist_ok=True)
            hist = {"requested_days": days, "rows": 0, "truncated": False, "entities": {}}
            report["state_history"] = hist
            with (history_out / "entity-states.jsonl").open("w", encoding="utf-8") as handle:
                for batch in chunks(history_ids, 4):
                    if hist["truncated"]:
                        break
                    for day in range(1, days + 1):
                        start = now - timedelta(days=day)
                        stop = min(now, start + timedelta(days=1))
                        if asyncio.get_running_loop().time() >= deadline:
                            hist["truncated"] = True
                            break
                        try:
                            result = await call(client, "history/history_during_period",
                                start_time=start.isoformat(), end_time=stop.isoformat(), entity_ids=batch,
                                include_start_time_state=False, significant_changes_only=False,
                                minimal_response=True, no_attributes=True)
                            if not isinstance(result, dict):
                                raise ValueError("unexpected history response")
                        except Exception as exc:
                            errors.append({"period": "states", "ids": batch, "error": type(exc).__name__})
                            if isinstance(exc, (TimeoutError, ConnectionError)):
                                hist["truncated"] = True
                                break
                            continue
                        for identifier in batch:
                            hist["entities"].setdefault(identifier, 0)
                            for raw in result.get(identifier, []):
                                value = raw.get("s", raw.get("state"))
                                if value not in ("unknown", "unavailable") and not (identifier.startswith("automation.") and value in ("on", "off")):
                                    value = clean_forecast(value)
                                    if not number(value):
                                        continue
                                row = {"entity_id": identifier, "state": value}
                                for k in ("lu", "lc", "last_updated", "last_changed"):
                                    if k in raw:
                                        row[k] = clean_forecast(raw[k])
                                if not any(row.get(k) is not None for k in ("lu", "lc", "last_updated", "last_changed")):
                                    continue
                                if not budget.write(handle, row):
                                    hist["truncated"] = True
                                    break
                                hist["rows"] += 1
                                hist["entities"][identifier] += 1
                            if hist["truncated"]:
                                break
    except Exception as exc:
        errors.append({"period": "collection", "error": type(exc).__name__})
    budget = budgets["forecasts"]
    forecast_dir = root / "forecasts"
    forecast_dir.mkdir(exist_ok=True)
    dump(forecast_dir / "solcast-current.json", forecast_observation(states, now))
    forecast_count = 0
    forecast_truncated = False
    with (forecast_dir / "solcast-archive.jsonl").open("w", encoding="utf-8") as handle:
        for path in sorted(ARCHIVE_DIR.glob("*.json.gz"), reverse=True):
            try:
                with gzip.open(path, "rt", encoding="utf-8") as archive_handle:
                    rows = json.load(archive_handle)
                for row in rows:
                    if not budget.write(handle, row):
                        forecast_truncated = True
                        break
                    forecast_count += 1
            except (OSError, EOFError, ValueError, TypeError):
                errors.append({"period": "forecast_archive", "error": "invalid archive file"})
            if forecast_truncated:
                break
    report["forecast_archive"] = {"observations": forecast_count, "truncated": forecast_truncated,
        "enabled": bool(options.get("archive_pv_forecasts", False)),
        "note": "Observations begin when archive is enabled; no reconstruction of past forecast vintages."}
    report["budgets"] = {name: {"limit_bytes": b.maximum, "used_bytes": b.used} for name, b in budgets.items()}
    report["data_bytes"] = sum(b.used for b in budgets.values())
    if errors or forecast_truncated or any(p["truncated"] for p in report["periods"].values()) or report.get("state_history", {}).get("truncated"):
        report["status"] = "partial"
    dump(out / "coverage-report.json", report)
    (out / "README.md").write_text(
        "# Historical data\n\nRead metadata.json and coverage-report.json first. "
        "Recorder timestamps are preserved as returned (normally Unix milliseconds for statistics, seconds for compact history). "
        "Daily/monthly buckets use Home Assistant's calendar timezone. "
        "Missing rows are not zero; changes may span gaps; sort rows by timestamp before analysis. "
        "Forecast observations are timestamped retrievals, not necessarily fresh provider forecasts. "
        "Numeric history excludes private identifiers heuristically and all free text. "
        "Automation on/off history does not prove execution. No raw database is copied.\n",
        encoding="utf-8")
    return {"profile": profile, "status": report["status"], "bytes": report["data_bytes"],
            "forecast_observations": forecast_count, "errors": len(errors)}

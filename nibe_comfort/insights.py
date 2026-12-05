"""Read-only weather, history and pump telemetry from Home Assistant."""

import copy
import json
import logging
import math
import re
import threading
import time
from concurrent.futures import Future, TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

from controller import SOURCE_ENTITIES, ControlError, alarm_code, atomic_json, alarm_sources, changed_at, control_rooms, current_readings, device_peers, entity_base, fresh_entity, next_step, number, price_contribution, pump_alarm, series_rank, short_date, temperature, text_status, clean_state, decimal, operation_sensors
from learning import (LearningStore, hourly_means, learn, lead_hours, planned_preheat_windows, predict, preheat_windows,
                      shift_at)
from energy import CALIBRATION_DAYS, ENERGY_UNITS, ESTIMATE_BASE_KW, ESTIMATE_COMPRESSOR_KW, ESTIMATE_ID, POWER_UNITS, calibrate_compressor, consumption_report, discover_estimate, discover_meter, estimated_power_rows, hourly_energy, meter_error, price_intervals, produced_energy, pump_sources, split_sources
from auxiliary import heater_entities, heater_report
from alarm_codes import alarm_info, alarm_label
from savings import PERIOD_DAYS, action_periods, energy_periods, period_bounds
from fireplace_savings import fireplace_savings


def discover_tibber(states, registry):
    by_id = {s["entity_id"]: s for s in states}
    candidates = []
    for item in registry:
        entity = by_id.get(item["entity_id"])
        if item.get("platform") != "tibber" or not entity or not item["entity_id"].startswith("sensor."):
            continue
        unit = entity["attributes"].get("unit_of_measurement", "").lower()
        if "/kwh" in unit or "/mwh" in unit:
            candidates.append(item["entity_id"])
    candidates = sorted(set(candidates))
    return {
        "price_entity": candidates[0] if len(candidates) == 1 else "",
        "price_message": (
            "Tibbers aktuella elpris hittades automatiskt."
            if len(candidates) == 1 else
            "Flera Tibber-prisgivare finns. Välj rätt hem manuellt."
            if candidates else "Ingen Tibber-prisgivare hittades. Välj prisgivare manuellt."
        ),
    }


def nordpool_sensor(entity):
    return entity["entity_id"].startswith(("sensor.nord_pool_", "sensor.nordpool_"))


def discover_prices(states, registry, provider="tibber"):
    if provider == "tibber":
        return discover_tibber(states, registry)
    candidates = {s["entity_id"] for s in states if nordpool_sensor(s)
                  and (s["entity_id"].endswith(("_aktuellt_pris", "_current_price"))
                       or "raw_today" in s["attributes"])
                  and re.fullmatch(r"[^\s/]+/(?:kWh|MWh)", s["attributes"].get("unit_of_measurement", ""), re.I)}
    if len(candidates) == 1:
        selected = next(iter(candidates))
        return {
            "price_entity": selected, "price_message": "Nord Pools aktuella elpris hittades automatiskt."}
    return {"price_entity": "", "price_message": (
        "Flera Nord Pool-prisgivare finns. Välj rätt elområde manuellt." if candidates else
        "Ingen Nord Pool-prisgivare hittades. Välj prisgivare manuellt.")}


LABELS = {
    "_status_compressor": ("compressor", "Kompressor"),
    "_current_compressor_frequency": ("frequency", "Kompressorfrekvens"),
    "_alarm": ("alarm", "Pumplarm"),
    "_status": ("operation", "Driftläge"),
    "_int_elec_add_heat": ("additional_heat", "Eltillsats"),
    "_supply_line_bt2": ("supply", "Framledning"),
    "_return_line_bt3": ("return", "Returledning"),
    "_hot_water_top_bt7": ("hot_water", "Varmvatten"),
    "_current_outd_temp_bt1": ("outdoor", "Utomhus · NIBE BT1"),
}
TRANSLATIONS = {
    "Operating": "I drift", "Stopped": "Stoppad", "Off": "Av",
    "Heating": "Värme", "Hot water": "Varmvatten", "Blocked": "Blockerad",
    "Idle": "Vilar", "Standby": "Viloläge", "Transfer": "Överföring", "Cooling": "Kyla",
}


def sv_number(value, sign=False):
    """A number as Swedish text: decimal comma and a real minus sign (−2,3, +1,4)."""
    text = f"{round(value, 2):+g}" if sign else f"{round(value, 2):g}"
    return text.replace(".", ",").replace("-", "−")


def reading(entity, label, max_age, now, peers=()):
    result = {
        "entity_id": entity["entity_id"], "label": label, "value": None,
        "unit": entity["attributes"].get("unit_of_measurement", ""),
        "reported_at": entity.get("last_reported") or entity.get("last_updated"),
        "error": None,
    }
    try:
        fresh_entity(peers_states(entity, peers), entity["entity_id"], max_age, now, [p["entity_id"] for p in peers])
        result["value"] = entity["state"]
    except ControlError as exc:
        result["error"] = str(exc)
    return result


def alarm_reading(pump_states, label, max_age, now, peers):
    """Pump alarm from a status entity, or from the alarm number when the model has none."""
    alarms, codes = alarm_sources([s["entity_id"] for s in pump_states])
    by_id = {s["entity_id"]: s for s in pump_states}
    if len(alarms) == 1:
        item = reading(by_id[alarms[0]], label, max_age, now, peers)
        item["active"] = {"on": True, "off": False}.get(item["value"])
        if item["value"] is not None and item["active"] is None:
            item.update(value=None, error="Pumpens larmstatus kan inte tolkas.")
        item["value"] = {"on": "Larm aktivt", "off": "Inget aktivt larm"}.get(item["value"], item["value"])
    elif not alarms and len(codes) == 1:
        item = reading(by_id[codes[0]], label, max_age, now, peers)
        item["unit"] = ""
        item["active"] = None
        if item["value"] is not None:
            try:
                code = alarm_code(by_id[codes[0]])
                since = changed_at(by_id[codes[0]]) if code else None
                item["since"] = since
                item["code"] = code
                item["code_name"] = (alarm_info(code) or {}).get("name")
                item["value"] = f"Senaste larmkod {alarm_label(code)}{f' (åtminstone sedan {short_date(since)})' if since else ''} · aktiv status saknas"
            except ControlError as exc:
                item.update(value=None, error=str(exc))
    else:
        item = {"label": label, "value": None, "active": None, "error": "Ingen entydig givare hittades."}
    item["key"] = "alarm"
    return item


def peers_states(entity, peers):
    states = {p["entity_id"]: p for p in peers}
    states[entity["entity_id"]] = entity
    return states


def overview(states, registry, config, now):
    by_id = {s["entity_id"]: s for s in states}
    selected = next((r for r in registry if r["entity_id"] == config["offset_entity"]
                     and r.get("platform") == "myuplink"), None)
    pump_ids = {
        r["entity_id"] for r in registry if selected and selected["device_id"]
        and r.get("platform") == "myuplink" and r["device_id"] == selected["device_id"]
        and r.get("config_entry_id") == selected.get("config_entry_id")
    }
    pump = []
    pump_states = [by_id[e] for e in sorted(pump_ids) if e in by_id]
    for suffix, (key, label) in LABELS.items():
        if key == "alarm":
            pump.append(alarm_reading([by_id[e] for e in pump_ids if e in by_id], label, config["max_age_minutes"], now, pump_states))
            continue
        matches = operation_sensors(pump_states) if key == "operation" else [
            by_id[e] for e in pump_ids if e in by_id and entity_base(e).endswith(suffix)
            and e.startswith(("sensor.", "binary_sensor."))]
        if not matches:
            continue  # The pump does not report this value at all (e.g. no frequency on a fixed-speed compressor).
        if len(matches) != 1:
            pump.append({"key": key, "label": label, "value": None, "error": "Flera möjliga givare hittades."})
            continue
        # myUplink only reports changed values; other values from the same pump prove it is still online.
        item = reading(matches[0], label, config["max_age_minutes"], now, pump_states)
        item["key"] = key
        item["active"] = None
        if item["value"] is not None:
            value = clean_state(item["value"])
            item["value"] = TRANSLATIONS.get(value, value)
        pump.append(item)
    pump_electricity = []
    for eid in sorted(pump_ids):
        entity = by_id.get(eid)
        if not entity:
            continue
        attrs = entity["attributes"]
        text = (eid + " " + attrs.get("friendly_name", "")).lower()
        if not produced_energy(entity) and attrs.get("device_class") in ("power", "energy") and any(
            word in text for word in ("consumption", "consumed", "electrical", "electricity", "electric power", "energy_spent")
        ):
            pump_electricity.append(reading(entity, attrs.get("friendly_name", eid), config["max_age_minutes"], now, pump_states))
    tibber_ids = {r["entity_id"] for r in registry
                  if config["price_provider"] == "tibber" and r.get("platform") == "tibber"}
    house = []
    for device_class, label in (("power", "Husets effekt just nu"), ("energy", "Husets förbrukning i dag")):
        candidates = []
        for eid in tibber_ids:
            entity = by_id.get(eid)
            if not entity or entity["attributes"].get("device_class") != device_class:
                continue
            # Exclude production, averages, meter totals and current-hour estimates.
            if (device_class == "power" and eid.startswith("sensor.power_") and not eid.startswith("sensor.power_production_")
                    or device_class == "energy" and eid.startswith("sensor.accumulated_consumption_")
                    and not eid.startswith("sensor.accumulated_consumption_current_hour_")):
                candidates.append(entity)
        if len(candidates) == 1:
            house.append(reading(candidates[0], label, config["max_age_minutes"], now))
        else:
            house.append({"label": label, "value": None, "error": (
                "Ingen förbrukningsmätare vald. Nord Pool ger elpris, inte husets förbrukning."
                if config["price_provider"] == "nordpool" else "Saknad eller flertydig Tibber-mätare."
            )})
    price = None
    price_id = config["price_entity"] or discover_prices(states, registry, config["price_provider"])["price_entity"]
    if price_id in by_id:
        provider = "Nord Pool" if config["price_provider"] == "nordpool" else "Tibber"
        price = reading(by_id[price_id], f"Aktuellt elpris · {provider}", config["max_age_minutes"], now)
    return {
        "checked_at": now, "pump": pump, "pump_electricity": pump_electricity,
        "house": house, "price": price,
        "electricity_note": (
            "Elpriset kommer från Nord Pool. Husets förbrukning från exempelvis Enegic är separat och hämtas inte automatiskt här. "
            if config["price_provider"] == "nordpool" else
            "Husets Tibber-värden gäller hela huset, inte bara pumpen. "
        ) + "Pumpens elförbrukning kräver en separat mätare eller en tydlig förbrukningsgivare från myUplink.",
    }


HOT_WATER = {
    "top": ("sensor.", "_hot_water_top_bt7"),
    "charge": ("sensor.", "_hot_water_charging_bt6"),
    "minutes": ("sensor.", "_hot_water_amount"),
    "demand": ("select.", "_hot_water_amount"),
    "status": ("sensor.", "_status"),
}
DEMAND = {"Small": "Liten", "Normal": "Normal", "Large": "Stor", "Smart control": "Smart styrning"}


def pump_device_entities(registry, offset_entity):
    selected = next((r for r in registry if r["entity_id"] == offset_entity and r.get("platform") == "myuplink"), None)
    if not selected or not selected.get("device_id"):
        return set()
    return {r["entity_id"] for r in registry if r.get("platform") == "myuplink"
            and r.get("device_id") == selected["device_id"]
            and r.get("config_entry_id") == selected.get("config_entry_id")}


def hot_water_entities(registry, offset_entity, states=None):
    ids = pump_device_entities(registry, offset_entity)
    by_id = {s["entity_id"]: s for s in states or ()}
    found = {}
    for key, (prefix, suffix) in HOT_WATER.items():
        matches = [e for e in ids if e.startswith(prefix) and entity_base(e).endswith(suffix)
                   and (key != "status" or e not in by_id or text_status(by_id[e]))]
        if len(matches) == 1:
            found[key] = matches[0]
    return found


def draw_offs(points, now):
    """Hot water use: fast drops in the lower tank sensor (BT6) as cold water flows in.

    Standby losses move the 0.5 °C-resolution sensor by single half-degree steps over hours,
    while taps drop it by a degree or more between reports. Close drops are one event."""
    valid = [(t, v) for t, v in points if v is not None]
    steps = []
    for (t0, v0), (t1, v1) in zip(valid, valid[1:]):
        drop = v0 - v1
        if drop >= 1.0 and (t1 - t0 <= 3600 or drop >= 1.5):
            steps.append([max(t0, t1 - 900), t1, v0, v1])
    events = []
    for step in steps:
        if events and step[0] - events[-1][1] <= 1800:
            events[-1][1], events[-1][3] = step[1], step[3]
        else:
            events.append(step)
    result = []
    for start, end, before, after in events:
        drop = round(before - after, 1)
        if drop < 1.5:
            continue
        size = "stor" if drop >= 10 else "mellan" if drop >= 4 else "liten"
        result.append({"start": start, "end": end, "from": before, "to": after, "drop": drop, "size": size})
    return result


HABIT_DAYS = 28
HABIT_MIN_DAYS = 14
# A shower moves the lower tank sensor (BT6) 2–4 °C on an F370; standby and small taps move it less.
HABIT_MIN_DROP = 2.5
# Hourly forecast conditions that let the sun warm the house through the windows.
SUN_WEIGHT = {"sunny": 1.0, "partlycloudy": 0.5}


def day_type(day):
    """'wd' Monday–Friday, 'we' Saturday–Sunday: habits per weekday would need months of history."""
    return "we" if day.weekday() >= 5 else "wd"


def merge_habits(saved, draws, points, now, days=HABIT_DAYS):
    """Add newly read days and draws to the stored ones; Home Assistant keeps only about ten days."""
    cutoff = now - days * 86400
    first = datetime.fromtimestamp(cutoff).date().isoformat()
    seen = set(saved.get("days") or []) | {datetime.fromtimestamp(t).date().isoformat() for t, v in points if v is not None}
    found = {round(start): drop for start, drop in saved.get("draws") or []}
    found.update({round(draw["start"]): draw["drop"] for draw in draws})
    return {"days": sorted(day for day in seen if day >= first),
            "draws": sorted([start, drop] for start, drop in found.items() if start >= cutoff)}


def habit_profile(store):
    """Share of weekdays (or weekend days) with a shower-sized draw starting in each hour.

    Only days with readings count, so a gap in the history does not look like a day without use."""
    days = [datetime.fromisoformat(day).date() for day in store.get("days") or []]
    result = {"profile": {}, "days": len(days), "draws": 0, "note": None}
    if len(days) < HABIT_MIN_DAYS:
        result["note"] = f"Lär sig: {len(days)} av {HABIT_MIN_DAYS} dygn med varmvattenmätningar."
        return result
    observed = {}
    for day in days:
        observed[day_type(day)] = observed.get(day_type(day), 0) + 1
    hits = {}
    for start, drop in store.get("draws") or []:
        if drop < HABIT_MIN_DROP:
            continue
        stamp = datetime.fromtimestamp(start)
        hits.setdefault(f"{day_type(stamp)}-{stamp.hour}", set()).add(stamp.date())
        result["draws"] += 1
    result["profile"] = {key: round(len(dates) / observed[key.split("-")[0]], 3)
                         for key, dates in hits.items() if observed.get(key.split("-")[0])}
    return result


# Sun through the windows on a clear day counts as this many degrees warmer outdoors.
SUN_FEEL_DEGREES = 2.0
WIND_SHARE = 0.5
WIND_UNITS = {"km/h": 1.0, "m/s": 3.6, "mph": 1.609344, "kn": 1.852, "ft/s": 1.09728}


def felt_temperature(point):
    """Temperature as the house feels it: half the wind chill (SMHI's formula, from 10 °C and 4.8 km/h; the
    formula is made for skin, a house loses less to wind) and sun through the windows. Night conditions are
    named clear-night, so they add nothing."""
    temp = point["temperature"]
    felt = temp
    wind = point.get("wind_speed")
    if wind is not None and temp <= 10 and wind >= 4.8:
        v = wind ** 0.16
        chill = 13.12 + 0.6215 * temp - 11.37 * v + 0.3965 * temp * v
        felt += WIND_SHARE * min(0.0, chill - temp)
    return felt + SUN_FEEL_DEGREES * SUN_WEIGHT.get(point.get("condition"), 0.0)


def sunny_hours(points, now, hours=12):
    """Weighted sunny forecast hours within the coming hours; None without an hourly forecast."""
    rows = [p for p in points if now - 3600 < p["timestamp"] <= now + hours * 3600]
    if len(rows) < hours // 2:
        return None
    return round(sum(SUN_WEIGHT.get(p.get("condition"), 0.0) for p in rows), 1)


def charge_periods(rows, now):
    periods = []
    for index, (stamp, state) in enumerate(rows):
        if state == "Hot water":
            end = rows[index + 1][0] if index + 1 < len(rows) else now
            if periods and stamp - periods[-1][1] <= 60:
                periods[-1][1] = end
            else:
                periods.append([stamp, end])
    return [{"start": a, "end": b} for a, b in periods]


def hot_water(states, registry, config, groups, now, days=7):
    by_id = {s["entity_id"]: s for s in states}
    ids = hot_water_entities(registry, config["offset_entity"], states)
    start = now - days * 86400
    result = {
        "now": now, "start": start, "days": days, "entities": ids,
        "top": None, "charge": None, "minutes": None, "demand": None, "charging": None,
        "level": None, "level_source": None, "max_minutes": None,
        "series": {"top": [], "charge": [], "minutes": []},
        "draw_offs": [], "charges": [], "error": None,
    }
    if "top" not in ids and "charge" not in ids:
        result["error"] = ("Inga varmvattengivare hittades. Välj pumpens kurvförskjutning först; "
                           "varmvattnet läses från samma myUplink-enhet (BT6/BT7).")
        return result
    peers = [by_id[e] for e in pump_device_entities(registry, config["offset_entity"]) if e in by_id]
    for key in ("top", "charge", "minutes", "demand"):
        if key in ids and ids[key] in by_id:
            item = reading(by_id[ids[key]], key, config["max_age_minutes"], now, peers)
            if key == "demand":
                result[key] = DEMAND.get(item["value"], item["value"])
                continue
            try:
                result[key] = number(item["value"], ids[key]) if item["value"] is not None else None
            except ControlError:
                result[key] = None
    if "status" in ids and ids["status"] in by_id:
        item = reading(by_id[ids["status"]], "status", config["max_age_minutes"], now, peers)
        result["charging"] = None if item["value"] is None else item["value"] == "Hot water"
    for key in ("top", "charge", "minutes"):
        if key in ids and ids[key] in groups:
            unit = by_id.get(ids[key], {}).get("attributes", {}).get("unit_of_measurement")
            result["series"][key] = numeric_steps(groups[ids[key]], ids[key], start, unit == "°F")
    if result["series"]["charge"]:
        result["draw_offs"] = draw_offs(result["series"]["charge"], now)
    if "status" in ids and ids["status"] in groups:
        rows = sorted(([max(start, parse_time(r.get("last_changed") or r.get("last_updated"), ids["status"])), r.get("state")]
                       for r in groups[ids["status"]] if r.get("state") not in ("unavailable", "unknown", None)),
                      key=lambda row: row[0])
        result["charges"] = charge_periods(rows, now)
    minutes = [v for _, v in result["series"]["minutes"] if v is not None]
    if result["minutes"] is not None and minutes and max(minutes) > 0:
        result["max_minutes"] = max(minutes)
        result["level"] = max(0.0, min(1.0, result["minutes"] / max(minutes)))
        result["level_source"] = "minutes"
    else:
        temps = [v for _, v in result["series"]["charge"] if v is not None]
        if result["charge"] is not None and temps and max(temps) > 30:
            result["level"] = max(0.0, min(1.0, (result["charge"] - 25) / (max(temps) - 25)))
            result["level_source"] = "charge"
    return result


def history_series(histories, config, states, unit, start, end):
    if not isinstance(histories, list) or any(
        not isinstance(group, list) or any(not isinstance(item, dict) for item in group)
        for group in histories
    ):
        raise ControlError("Home Assistant returnerade ogiltig temperaturhistorik.")
    names = {s["entity_id"]: s["attributes"].get("friendly_name", s["entity_id"]) for s in states}
    allowed = set(config["room_sensors"])
    if config["outdoor_entity"].startswith("sensor."):
        allowed.add(config["outdoor_entity"])
    groups = {}
    for group in histories:
        for item in group:
            eid = item.get("entity_id")
            if eid not in allowed:
                continue
            groups.setdefault(eid, []).append(item)
    series = []
    for eid in sorted(allowed):
        points = []
        setpoints = []
        for item in groups.get(eid, []):
            try:
                stamp = datetime.fromisoformat(item["last_updated"].replace("Z", "+00:00")).timestamp()
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ControlError(f"{eid}: historiken innehåller en ogiltig tidsstämpel.") from exc
            item = copy.deepcopy(item)
            if eid.startswith("climate."):
                item.setdefault("attributes", {})["temperature_unit"] = unit
            try:
                if item.get("state") in ("unknown", "unavailable"):
                    raise ControlError("Otillgängligt historikvärde.")
                value = temperature(item)
            except ControlError:
                value = None
            points.append([max(start, stamp), value])
            if eid.startswith("climate."):
                setpoint = None
                raw = item.get("attributes", {}).get("temperature")
                if item.get("state") not in ("unknown", "unavailable", "off") and raw is not None:
                    try:
                        setpoint = temperature({"entity_id": eid, "attributes": {"current_temperature": raw, "temperature_unit": unit}})
                    except ControlError:
                        setpoint = None
                if not setpoints or setpoints[-1][1] != setpoint:
                    setpoints.append([max(start, stamp), setpoint])
        # Keep all availability transitions, plus the first/last reading per five-minute bin.
        reduced = []
        for point in sorted(points, key=lambda point: point[0]):
            if reduced and point[0] // 300 == reduced[-1][0] // 300 and point[1] is not None and reduced[-1][1] is not None:
                if len(reduced) > 1 and reduced[-2][0] // 300 == point[0] // 300 and reduced[-2][1] is not None:
                    reduced[-1] = point
                else:
                    reduced.append(point)
            else:
                reduced.append(point)
        line = {"entity_id": eid, "name": names.get(eid, eid), "outdoor": eid == config["outdoor_entity"],
                "kind": "climate" if eid.startswith("climate.") else "sensor", "points": reduced}
        if eid.startswith("climate."):
            line["setpoints"] = sorted(setpoints, key=lambda point: point[0])
        series.append(line)
    return {"start": start, "end": end, "target": config["target_temperature"], "series": series}


def parse_time(value, what):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, AttributeError) as exc:
        raise ControlError(f"{what}: ogiltig tidsstämpel.") from exc


def history_groups(histories):
    """Map entity_id to its rows; minimal_response rows after the first omit entity_id."""
    if not isinstance(histories, list) or any(not isinstance(group, list) for group in histories):
        raise ControlError("Home Assistant returnerade ogiltig historik.")
    groups = {}
    for group in histories:
        if not group:
            continue
        if any(not isinstance(item, dict) for item in group) or not isinstance(group[0].get("entity_id"), str):
            raise ControlError("Home Assistant returnerade ogiltig historik.")
        groups.setdefault(group[0]["entity_id"], []).extend(group)
    return groups


def numeric_steps(rows, entity_id, start, fahrenheit=False):
    """Value changes of one entity as [time, value|None]; values hold until the next change."""
    steps = []
    for item in rows:
        stamp = parse_time(item.get("last_changed") or item.get("last_updated"), entity_id)
        value = None
        if item.get("state") not in ("unknown", "unavailable", None):
            try:
                value = number(item["state"], entity_id)
                if fahrenheit:
                    value = (value - 32) * 5 / 9
            except ControlError:
                value = None
        steps.append([max(start, stamp), value])
    steps.sort(key=lambda row: row[0])
    return steps


def value_at(steps, stamp):
    value = None
    for time_, step_value in steps:
        if time_ > stamp:
            break
        value = step_value
    return value


def curve_points(supply, outdoor, offset):
    """Pair the pump's calculated supply with outdoor temperature and offset at the same moment."""
    events = sorted([(t, 0, v) for t, v in outdoor] + [(t, 1, v) for t, v in supply] + [(t, 2, v) for t, v in offset],
                    key=lambda row: (row[0], row[1]))
    current = [None, None, None]
    bins = {}
    for index, (stamp, kind, value) in enumerate(events):
        current[kind] = value
        if index + 1 < len(events) and events[index + 1][0] == stamp:
            continue
        if None not in current:
            bins[int(stamp // 1800)] = [round(current[0], 2), round(current[1], 2), current[2]]
    return [bins[key] for key in sorted(bins)]


def fit_curve(points, offset):
    """Least-squares line through points recorded at the given offset."""
    selected = [(o, s) for o, s, off in points if offset is not None and abs(off - offset) < 1e-6]
    if len(selected) < 6:
        return None
    xs = [o for o, _ in selected]
    if max(xs) - min(xs) < 3:
        return None
    mean_x = sum(xs) / len(xs)
    mean_y = sum(s for _, s in selected) / len(selected)
    variance = sum((x - mean_x) ** 2 for x in xs)
    slope = sum((o - mean_x) * (s - mean_y) for o, s in selected) / variance
    return {
        "slope": round(slope, 4), "intercept": round(mean_y - slope * mean_x, 3),
        "min_outdoor": min(xs), "max_outdoor": max(xs), "count": len(selected), "offset": offset,
    }


def supply_entity(registry, offset_entity):
    """The pump's own calculated supply temperature for the same climate system as the offset."""
    selected = next((r for r in registry if r["entity_id"] == offset_entity and r.get("platform") == "myuplink"), None)
    if not selected or not selected.get("device_id") or "climate_system_" not in offset_entity:
        return None
    system = offset_entity.rsplit("climate_system_", 1)[1]
    matches = [
        r["entity_id"] for r in registry if r.get("platform") == "myuplink" and r.get("device_id") == selected["device_id"]
        and r["entity_id"].startswith("sensor.") and r["entity_id"].endswith("_calculated_supply_climate_system_" + system)
    ]
    return matches[0] if len(matches) == 1 else None


def tibber_prices(response):
    try:
        homes = response["service_response"]["prices"]
    except (KeyError, TypeError) as exc:
        raise ControlError("Tibber returnerade inga priser.") from exc
    if not isinstance(homes, dict) or len(homes) != 1:
        raise ControlError("Tibber har flera hem eller inga hem; priser kan inte väljas entydigt.")
    rows = next(iter(homes.values()))
    if not isinstance(rows, list):
        raise ControlError("Tibber returnerade ogiltiga priser.")
    prices = []
    for row in rows:
        if not isinstance(row, dict):
            raise ControlError("Tibber returnerade ogiltiga priser.")
        prices.append([parse_time(row.get("start_time"), "Tibber-pris"), number(row.get("price"), "Tibber-pris")])
    return sorted(prices)


def nordpool_prices(rows, value_key="value", factor=1):
    if not isinstance(rows, list) or len(rows) > 300:
        raise ControlError("Nord Pool returnerade ogiltig eller för stor prislista.")
    intervals = []
    for row in rows:
        if not isinstance(row, dict):
            raise ControlError("Nord Pool returnerade en ogiltig prisperiod.")
        bounds = []
        for key in ("start", "end"):
            try:
                stamp = datetime.fromisoformat(row[key].replace("Z", "+00:00"))
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ControlError("Nord Pool: ogiltig tidsstämpel.") from exc
            if stamp.tzinfo is None:
                raise ControlError("Nord Pools prisperioder måste ha tidszon.")
            bounds.append(stamp.timestamp())
        start, end = bounds
        if end - start not in (900, 3600):
            raise ControlError("Nord Pools prisperiod måste vara 15 eller 60 minuter.")
        intervals.append((start, end, number(row.get(value_key), "Nord Pool-pris") * factor))
    intervals.sort()
    if any(a[1] != b[0] for a, b in zip(intervals, intervals[1:])):
        raise ControlError("Nord Pools prisperioder överlappar eller har luckor.")
    resolution = min((end - start for start, end, _ in intervals), default=900)
    return [[start + i * resolution, value] for start, end, value in intervals
            for i in range(int((end - start) / resolution))]


def price_end(prices):
    if not prices:
        return None
    slot = min((b[0] - a[0] for a, b in zip(prices, prices[1:]) if b[0] > a[0]), default=900)
    return prices[-1][0] + slot


def relative_limits(prices, now, config):
    """Today's price levels that the relative rule treats as cheap and expensive (for the chart)."""
    day = datetime.fromtimestamp(now).date()
    values = sorted(value for stamp, value in prices if datetime.fromtimestamp(stamp).date() == day)
    if len(values) < 2:
        return {}
    pick = lambda percent: values[round(percent / 100 * (len(values) - 1))]
    return {"low": pick(config["price_low_percent"]), "high": pick(config["price_high_percent"]), "relative": True}


def planned_offsets(config, status, forecast, prices, now, end, use_prices, windows=None):
    """Simulate what the controller would write later, if the room stays as it is now.

    Uses the controller's own rules: room deviation, weather rule on the forecast, price rule on
    future prices, the pump's step grid, max_step and the minimum interval between writes.
    """
    plan = {"planned": [], "desired": [], "changes": [], "notes": []}
    if status.get("error_message") or "contributions" not in status or status.get("error") is None:
        plan["notes"].append("Ingen plan: styrningen saknar aktuella värden just nu.")
        return plan
    weather_on = bool(config["weather_gain"])
    price_configured = bool(config["cheap_boost"] or config["expensive_reduction"])
    price_on = price_configured and use_prices
    prices_until = price_end(prices)
    preheat_on = bool(config.get("preheat_enabled")) and bool(windows)
    fireplace_active = (status.get("fireplace") or {}).get("phase") == "active"
    fireplace = status["contributions"].get("fireplace", 0) if config["fireplace_enabled"] and fireplace_active else 0
    base_error = status["error"] - (status.get("target_shift") or 0)
    base_correction = status["contributions"].get("base_correction", 0) or 0

    def desired_at(stamp):
        outdoor = price = None
        weather = price_adjustment = 0
        room = status["contributions"]["room"]
        window = shift_at(windows, stamp) if preheat_on else None
        error = base_error + (window["shift"] if window else 0)
        if preheat_on:
            room = 0 if abs(error) <= config["deadband"] else error * config["room_gain"]
        if weather_on:
            future = [row for row in forecast if row[0] <= stamp]
            outdoor = (future[-1] if future else forecast[0])[1] if forecast else None
            if outdoor is None:
                return None, []
            weather = (config["weather_reference"] - outdoor) * config["weather_gain"]
        if price_on:
            price = value_at(prices, stamp) if prices_until is not None and stamp < prices_until else None
            if price is not None:
                rank = series_rank(prices, stamp, price) if config.get("price_mode") == "relative" else None
                price_adjustment = price_contribution(config, price, error, rank)
        value = config["base_offset"] + base_correction + room + weather + price_adjustment + fireplace
        reasons = []
        if window and window["kind"] == "preheat":
            reasons.append(f"förvärmer +{window['shift']:g}° före dyrt elpris")
        elif window:
            reasons.append(f"dyrt elpris, får bli {-window['shift']:g}° svalare")
        if price_adjustment > 0:
            reasons.append(f"billigt elpris ({decimal(price)} per kWh)")
        elif price_adjustment < 0:
            reasons.append(f"dyrt elpris ({decimal(price)} per kWh)")
        if weather:
            reasons.append(f"utetemperatur {sv_number(round(outdoor, 1))} °C")
        if room:
            reasons.append("rumstemperatur " + ("under" if room > 0 else "över") + " målet")
        if fireplace:
            reasons.append("misstänkt extravärme: kaminbidrag −1 steg")
        return round(max(config["min_offset"], min(config["max_offset"], value)), 2), reasons

    slots = [now]
    if price_on:
        slots += [t for t, _ in prices if now < t <= end]
        if prices_until is not None and now < prices_until <= end:
            slots.append(prices_until)
    if weather_on:
        slots += [t for t, _ in forecast if now < t <= end]
    if preheat_on:
        slots += [t for w in windows for t in (w["start"], w["end"]) if now < t <= end]
    slots = sorted(set(slots))
    for stamp in slots:
        value, _ = desired_at(stamp)
        if value is not None and (not plan["desired"] or plan["desired"][-1][1] != value):
            plan["desired"].append([stamp, value])

    if not weather_on and not price_on and not preheat_on:
        plan["notes"].append("Väder- och elprispåverkan är 0, så planen följer bara rumstemperaturen.")
    if price_configured and not use_prices:
        provider = "Nord Pool" if config["price_provider"] == "nordpool" else "Tibber"
        plan["notes"].append(f"Prisplanen kräver kommande priser från vald {provider}-givare, i samma enhet som givaren.")
    if price_on and prices_until is not None and prices_until < end:
        plan["notes"].append("Prislistan täcker inte hela planen. Efter sista prisperioden antas ingen extra kurvpåverkan från priset; framtida priser gissas inte.")
    if not config["enabled"]:
        plan["notes"].append("Automatiken är avstängd: planen visar vad som skulle ske, men inget skickas till pumpen.")
    limits = status.get("offset_limits")
    current = status.get("current_offset")
    if not limits or current is None:
        plan["planned"] = copy.deepcopy(plan["desired"])
        plan["notes"].append("Pumpens steglängd är okänd, så planen visar bara beräknat mål.")
        return plan
    interval = config["min_interval_minutes"] * 60
    next_allowed = now + max(0, status.get("wait_seconds") or 0)
    plan["planned"].append([now, current])
    stamp = now
    for _ in range(500):
        if stamp > end:
            break
        value, reasons = desired_at(stamp)
        pending = False
        if value is not None:
            target = next_step(config, current, value, limits["min"], limits["step"])
            if abs(target - current) > 1e-6:
                pending = True
                if stamp >= next_allowed:
                    plan["changes"].append({"timestamp": stamp, "previous": current, "offset": target,
                                            "desired": value, "reasons": reasons or ["fortsätter mot målet"]})
                    plan["planned"].append([stamp, target])
                    current = target
                    next_allowed = stamp + interval
                    pending = abs(next_step(config, current, value, limits["min"], limits["step"]) - current) > 1e-6
        candidates = [t for t in slots if t > stamp][:1]
        if pending:
            candidates.append(max(next_allowed, stamp + 60))
        if not candidates:
            break
        stamp = min(candidates)
    plan["notes"].append("Planen antar att rumstemperaturen ligger kvar där den är nu. Automatiken räknar om varje minut, "
                         "följer pumpens steglängd och väntar minst " + f"{config['min_interval_minutes']:g} minuter mellan ändringar.")
    return plan


def actual_changes(history, events, start):
    """Offset changes read back from Home Assistant, attributed to this add-on only when a matching write was logged."""
    attempts = [e for e in events if e.get("kind") == "write_attempt"]
    changes, previous = [], None
    for stamp, value in history:
        if value is None:
            continue
        if previous is not None and abs(value - previous) > 1e-6 and stamp > start:
            match = next((e for e in attempts if abs(e["details"].get("value", float("nan")) - value) < 1e-6
                          and stamp - 3600 <= e["timestamp"] <= stamp + 300), None)
            item = {"timestamp": stamp, "previous": previous, "offset": value,
                    "source": "automatik" if match else "manuell eller annan automation", "reasons": []}
            if match:
                c = match["details"].get("contributions", {})
                item["reasons"] = [f"{label} {sv_number(c[key], sign=True)}" for key, label in (
                    ("room", "rum"), ("weather", "väder"), ("price", "elpris"), ("fireplace", "kamin"))
                                   if c.get(key)]
                kind = match["details"].get("preheat")
                if kind:
                    item["reasons"].append("förvärmning" if kind == "preheat" else "sparläge vid dyrt elpris")
            changes.append(item)
        previous = value
    return changes


def control_history(events, config, start, end):
    """One entry per logged request, with its latest outcome; never infer physical changes."""
    attempts = {e["id"]: e for e in events if e["kind"] in ("write_attempt", "thermostat_attempt")}
    outcomes = {}
    for event in sorted(events, key=lambda e: (e["timestamp"], e["id"])):
        if event["kind"] in ("write_sent", "write_observed", "write_failed", "write_unconfirmed",
                             "thermostat_sent", "thermostat_observed", "thermostat_failed", "thermostat_unconfirmed"):
            outcomes[event["details"].get("request_id")] = event
    result = []
    for event in events:
        d = event["details"]
        if (event["kind"] == "offset_observed" and d.get("entity_id") == config["offset_entity"]
                and start <= event["timestamp"] <= end):
            result.append({"id": event["id"], "timestamp": event["timestamp"], "kind": "offset",
                           "entity_id": d["entity_id"], "status": "observed", "previous": d.get("previous"),
                           "value": d.get("value"), "unit": ""})
    for attempt in attempts.values():
        details = attempt["details"]
        thermostat = attempt["kind"] == "thermostat_attempt"
        entity_id = details.get("entity_id")
        if entity_id not in (config["room_sensors"] if thermostat else [config["offset_entity"]]):
            continue
        outcome = outcomes.get(attempt["id"])
        stamp = attempt["timestamp"]
        if not start <= stamp <= end:
            if not outcome or not start <= outcome["timestamp"] <= end:
                continue
            stamp = outcome["timestamp"]
        status = "attempt"
        if outcome:
            status = {"observed": "confirmed", "unconfirmed": "unconfirmed",
                      "failed": "failed", "sent": "sent"}[outcome["kind"].split("_")[-1]]
        result.append({"id": attempt["id"], "timestamp": stamp, "requested_at": attempt["timestamp"],
                       "outcome_at": outcome["timestamp"] if outcome else None,
                       "kind": "thermostat" if thermostat else "offset", "entity_id": entity_id,
                       "status": status, "previous": details.get("previous"), "value": details.get("value"),
                       "unit": details.get("unit", ""), "contributions": details.get("contributions"),
                       "indoor": details.get("indoor", details.get("current")), "outdoor": details.get("outdoor"),
                       "price": details.get("price"), "price_unit": details.get("price_unit"),
                       "target": details.get("target_temperature"),
                       "preheat": details.get("preheat"), "error": outcome["details"].get("error") if outcome else None})
    return sorted(result, key=lambda e: (e["timestamp"], e["id"]))


# A myUplink alarm list older than this is not used to decide whether the latest code is still active.
CLOUD_ALARM_MAX_AGE = 300


def cloud_alarm_status(cloud, identifiers, now):
    """Active alarm codes straight from myUplink, only for the pump that owns the offset entity and only when fresh."""
    if not isinstance(cloud, dict) or cloud.get("configured") is not True:
        return None
    device, checked, alarms = cloud.get("device_id"), cloud.get("checked_at"), cloud.get("alarms")
    if (not isinstance(device, str) or not device or not isinstance(alarms, list)
            or type(checked) not in (int, float) or not 0 <= now - checked <= CLOUD_ALARM_MAX_AGE
            or ["myuplink", device] not in identifiers):
        return None
    if any(not isinstance(a, dict) or type(a.get("code")) is not int for a in alarms):
        return None
    # The list comes from /notifications/active, so every listed alarm counts as active.
    return {"codes": sorted({a["code"] for a in alarms}), "checked_at": checked}


def with_cloud_alarm(alarm, status):
    """Decide active/inactive for pumps without an alarm status entity (F370); an HA status entity still decides."""
    if status is None or alarm.get("active") is not None:
        return alarm
    alarm["source_checked_at"] = status["checked_at"]
    latest = alarm.get("latest_code", alarm.get("code"))
    if status["codes"]:
        code = latest if latest in status["codes"] else status["codes"][0]
        alarm.update(active=True, code=code, error=None, source="myUplink")
        if "latest_code" in alarm:
            alarm["info"] = alarm_info(code)
        else:
            alarm.update(code_name=(alarm_info(code) or {}).get("name"), value=f"Larm aktivt · {alarm_label(code)}")
    else:
        alarm.update(active=False, error=None, source="myUplink")
        if "latest_code" in alarm:
            alarm["code"] = None
        else:
            alarm["value"] = "Inget aktivt larm"
    return alarm


def alarm_explanation(code, active, source="larmstatusgivaren"):
    """What a known alarm number means and what to do; the display remains the authority."""
    info = alarm_info(code)
    if active is False:
        return (f"Inget aktivt larm enligt {source}. Senaste larmkod: {alarm_label(code)}. Kodnamnet är en möjlig F-serietolkning; kontrollera din pumps handbok."
                if code else "Inget aktivt pumplarm.")
    if info is None:
        return (f"Larmkod {code} finns inte i Comforts lista. Följ pumpens instruktion." if code
                else "Inget aktuellt larm 229 är bekräftat. Följ pumpens instruktion för andra larm.")
    lead = f"Larm {code} {info['name']}" if active is True else f"Senaste larmkod {code} är {info['name']}"
    tail = "" if active is True else " Om larmet fortfarande är aktivt syns på pumpens display."
    return (f"Möjlig tolkning för F-serien, inte verifierad för din modell. Kontrollera pumpens display "
            f"och handbok: {lead}: {info['meaning']} Föreslagen åtgärd: {info['action']}{tail}")


class Insights:
    def __init__(self, ha, data_dir=None):
        self.ha = ha
        self.cache = {}
        self.lock = threading.Lock()
        self.loading = {}
        self.history_lock = threading.Lock()
        self.store = LearningStore(f"{data_dir}/learning.sqlite" if data_dir else None)
        # Hot water draws outlive Home Assistant's recorder here; without a data directory only in memory.
        self.habit_path = Path(data_dir) / "hot-water-habits.json" if data_dir else None
        self.habit_memory = {}
        self.fireplace_provider = None
        self.control_schedule = None
        self.control_loading = False

    def control_preheat(self, config):
        """Never let optional historical analysis delay current control readings."""
        key = json.dumps(config, sort_keys=True), self.fireplace_intervals()
        with self.lock:
            entry = self.control_schedule
            matching = entry is not None and entry[0] == key
            age = time.monotonic() - entry[1] if matching else float("inf")
            if not self.control_loading and age >= 60:
                self.control_loading = True
                threading.Thread(target=self._load_control_preheat, args=(key, copy.deepcopy(config)),
                                 daemon=True).start()
            if matching and age < 900:
                if isinstance(entry[2], str):
                    raise ControlError(entry[2])
                return copy.deepcopy(entry[2])
        raise ControlError("Förvärmningsplanen hämtas i bakgrunden. Vanligt temperaturmål används tills den är klar.")

    def _load_control_preheat(self, key, config):
        result = "Förvärmningshämtningen avbröts. Vanligt temperaturmål används."
        try:
            result = self.preheat(config)
        except ControlError as exc:
            result = str(exc)
            logging.getLogger("nibe_comfort").warning("Förvärmningsplanen kunde inte hämtas: %s", exc)
        except Exception as exc:
            logging.getLogger("nibe_comfort").exception("Internt fel vid hämtning av förvärmningsplan")
            result = f"Internt fel i förvärmningsplaneringen: {type(exc).__name__}. Kontrollera tilläggsloggen."
        else:
            result = copy.deepcopy(result)
        finally:
            with self.lock:
                self.control_schedule = (key, time.monotonic(), result)
                self.control_loading = False

    def fireplace_intervals(self):
        return self.fireplace_provider() if self.fireplace_provider else []

    def cached(self, key, seconds, loader):
        with self.lock:
            now = time.time()
            entry = self.cache.get(key)
            if entry and now - entry[0] < seconds:
                return copy.deepcopy(entry[1])
            pending = self.loading.get(key)
            owner = pending is None
            if owner:
                pending = self.loading[key] = Future()
        if not owner:
            try:
                return copy.deepcopy(pending.result(timeout=15))
            except FutureTimeout as exc:
                if pending.done():
                    raise
                raise ControlError("Underlaget håller redan på att hämtas. Försök igen när hämtningen är klar.") from exc
        try:
            value = loader()
            with self.lock:
                self.cache[key] = (time.time(), value)
                for old in [k for k, (stamp, _) in self.cache.items() if time.time() - stamp > 3600]:
                    del self.cache[old]
                while len(self.cache) > 24:
                    del self.cache[min(self.cache, key=lambda k: self.cache[k][0])]
            pending.set_result(value)
        except BaseException as exc:
            pending.set_exception(exc)
            raise
        finally:
            with self.lock:
                del self.loading[key]
        return copy.deepcopy(value)

    def history_request(self, path):
        # Different dashboards must not allocate large Recorder responses concurrently.
        if not self.history_lock.acquire(timeout=15):
            raise ControlError("Historikhämtningen är upptagen. Försök igen om en stund.")
        try:
            return self.ha.request(path)
        finally:
            self.history_lock.release()

    def registry(self):
        return self.cached("registry", 300, self.ha.integration_registry)

    def cloud_alarm_status(self, config, cloud, now):
        """myUplink's own active list, used only when it is for the same device as the HA offset entity."""
        if not isinstance(cloud, dict) or cloud.get("configured") is not True:
            return None
        try:
            if not any(item["entity_id"] == config["offset_entity"] and item.get("platform") == "myuplink"
                       for item in self.registry()):
                return None
            identifiers = self.cached(("identifiers", config["offset_entity"]), 300,
                                      lambda: self.ha.device_identifiers(config["offset_entity"]))
        except ControlError as exc:
            logging.getLogger("nibe_comfort").warning("Pumpens enhetsidentitet kunde inte läsas: %s", exc)
            return None
        return cloud_alarm_status(cloud, identifiers, now)

    def overview(self, config, cloud=None):
        key = ("overview", config["offset_entity"], config["price_entity"], config["price_provider"], config["max_age_minutes"])
        result = self.cached(key, 60, lambda: overview(self.ha.states(), self.registry(), config, time.time()))
        status = self.cloud_alarm_status(config, cloud, time.time())
        if status is not None:
            peers = device_peers(self.registry())
            alarms, _ = alarm_sources(peers.get(config["offset_entity"], ()))
            for item in result.get("pump", []):
                if item.get("key") == "alarm" and not alarms:
                    with_cloud_alarm(item, status)
        return result

    def alarms(self, config, cloud=None):
        states = self.ha.states()
        now = time.time()
        peers = device_peers(self.registry())
        alarm = pump_alarm(states, config, peers, now)
        alarms, _ = alarm_sources(peers.get(config["offset_entity"], ()))
        if not alarms:
            alarm = with_cloud_alarm(alarm, self.cloud_alarm_status(config, cloud, now))
        readings = current_readings(config, states, now, peers)
        pump_ids = set(peers.get(config["offset_entity"], ()))
        pump_states = [s for s in states if s["entity_id"] in pump_ids]
        observations = []
        for suffix, label in (
                ("_status", "Driftläge"), ("_status_compressor", "Kompressor"), ("_current_compressor_frequency", "Kompressorfrekvens"),
                ("_degree_minutes", "Gradminuter"), ("_supply_line_bt2", "Framledning"),
                ("_return_line_bt3", "Returledning"), ("_heating_medium_pump_speed_gp1", "Värmebärarpump GP1")):
            matches = operation_sensors(pump_states) if suffix == "_status" else [
                s for s in pump_states if s["entity_id"].startswith("sensor.") and entity_base(s["entity_id"]).endswith(suffix)]
            if len(matches) == 1:
                item = reading(matches[0], label, config["max_age_minutes"], now, pump_states)
                if item["value"] is not None:
                    value = clean_state(item["value"])
                    item["value"] = TRANSLATIONS.get(value, value)
                observations.append(item)
            elif matches:
                observations.append({"label": label, "value": None, "error": "Flera möjliga givare hittades."})
        rooms = [{"entity_id": r["entity_id"], "name": r["name"], "temperature": r["temperature"],
                  "setpoint": r["setpoint"], "error": r["error"] or r["thermostat_error"]}
                 for r in readings["rooms"]]
        alarm.update(
            checked_at=now, rooms=rooms, observations=observations,
            thermostat_control_enabled=config["thermostat_control_enabled"],
            # Pausing still requires the pump's own status entity in HA; the myUplink list only informs the view.
            can_pause=alarm["active"] is True and alarm["code"] == 229 and not alarm["error"]
                      and alarm.get("source") is None and config["thermostat_control_enabled"],
            reset_supported=False,
            explanation=("Möjlig F-serietolkning av 229: kompressorn har blockerats efter tre korta körningar. "
                         "Kontrollera pumpens handbok. Lågt flöde eller låg värmeöverföring är möjliga orsaker, inte en fastställd diagnos."
                         + (" Molnlistan pausar inte automatiken; kontrollera pumpen." if alarm.get("source") else "")
                         if alarm["active"] is True and alarm["code"] == 229 else
                         alarm_explanation(alarm.get("code") or alarm.get("latest_code"), alarm["active"],
                                           alarm.get("source") or "larmstatusgivaren")),
        )
        return alarm

    def energy(self, config, days=None):
        if days is not None and (type(days) is not int or days not in PERIOD_DAYS):
            raise ControlError("Välj en period på 7, 30 eller 90 dagar.")
        key = ("energy", config["offset_entity"], config["energy_entity"], config.get("house_power_entity"), config["price_entity"], config["price_provider"],
               config["max_age_minutes"], days)

        def load():
            now = time.time()
            if days is None:
                end = int(now // 3600) * 3600
                start = end - 86400
            else:
                start, end = period_bounds(now, days)
            states = {s["entity_id"]: s for s in self.ha.states()}
            automatic = not config["energy_entity"]
            estimate = None
            if automatic:
                try:
                    meter = discover_meter(states.values(), self.registry(), config["offset_entity"])
                except ControlError:
                    # No meter on the pump (e.g. F370): estimate from compressor status and auxiliary power.
                    estimate = discover_estimate(states.values(), pump_device_entities(self.registry(), config["offset_entity"]))
                    if not estimate:
                        raise
                    meter = None
            else:
                meter = states.get(config["energy_entity"])
                if not meter:
                    raise ControlError("Den valda elmätaren saknas i Home Assistant.")
            if meter is not None:
                error = meter_error(meter)
                if error:
                    raise ControlError(error)
            meter_id = ESTIMATE_ID if estimate else meter["entity_id"]
            history_ids = [s["entity_id"] for s in estimate] if estimate else [meter_id]
            price_id = config["price_entity"]
            price_problem = None
            if price_id:
                platform = next((r.get("platform") for r in self.registry() if r["entity_id"] == price_id), None)
                if (config["price_provider"] == "tibber" and platform != "tibber"
                        or config["price_provider"] == "nordpool" and platform == "tibber"):
                    price_problem = "Prisgivaren hör inte till din sparade elpriskälla. Välj rätt källa och givare i inställningarna."
            query = urlencode({
                "filter_entity_id": ",".join(filter(None, (*history_ids, price_id))),
                "end_time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                "significant_changes_only": "0",
            })
            stamp = datetime.fromtimestamp(start - 3600, timezone.utc).isoformat()
            groups = history_groups(self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query))
            calibration = None
            if estimate:
                compressor, heater = estimate
                calibration = self.compressor_calibration(config, compressor, heater)
                meter_rows = estimated_power_rows(groups.get(compressor["entity_id"], []), groups.get(heater["entity_id"], []),
                                                  heater["entity_id"], end,
                                                  calibration["kw"] if calibration and calibration.get("kw") else ESTIMATE_COMPRESSOR_KW)
            else:
                meter_rows = groups.get(meter_id, [])
            report = consumption_report(meter_rows,
                                        [] if price_problem else groups.get(price_id, []),
                                        meter_id, price_id, start, end,
                                        min(config["max_age_minutes"] * 60, 7200),
                                        power=bool(estimate) or meter["attributes"].get("device_class") == "power")
            if estimate:
                report["method"] = "estimate"
            if price_problem:
                report["price_error"] = price_problem
            segments, _, _ = price_intervals(
                [] if price_problem else groups.get(price_id, []), price_id, end,
                min(config["max_age_minutes"] * 60, 7200))
            report.update(energy_periods(report["hours"], segments))
            if estimate:
                compressor, heater = estimate
                report["meter"] = {
                    "entity_id": meter_id, "automatic": True,
                    "name": "Uppskattning – pumpen saknar elmätare",
                    "estimate": {"compressor_entity": compressor["entity_id"], "heater_entity": heater["entity_id"],
                                 "compressor_kw": calibration["kw"] if calibration and calibration.get("kw") else ESTIMATE_COMPRESSOR_KW,
                                 "base_kw": ESTIMATE_BASE_KW, "calibration": calibration},
                }
            else:
                report["meter"] = {"entity_id": meter_id, "name": meter["attributes"].get("friendly_name", meter_id),
                                   "automatic": automatic}
            report["price_entity"] = price_id
            report["price_provider"] = config["price_provider"]
            report["checked_at"] = time.time()
            return report
        return self.cached(key, 300, load)

    def compressor_calibration(self, config, compressor, heater):
        """The compressor's power measured against the chosen whole-house sensor, cached for an hour.

        None without a house sensor. A failure (missing sensor, busy history) is reported, never
        raised: the estimate then uses the default compressor power.
        """
        house_id = config.get("house_power_entity")
        if not house_id:
            return None
        key = ("calibration", house_id, compressor["entity_id"], heater["entity_id"])

        def load():
            now = time.time()
            state = next((s for s in self.ha.states() if s["entity_id"] == house_id), None)
            if not state:
                raise ControlError(f"{house_id} saknas i Home Assistant.")
            if state["attributes"].get("unit_of_measurement") not in POWER_UNITS:
                raise ControlError(f"{house_id}: välj en effektgivare i W eller kW för husets förbrukning.")
            query = urlencode({
                "filter_entity_id": ",".join((compressor["entity_id"], heater["entity_id"], house_id)),
                "end_time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                "minimal_response": "1",
            })
            stamp = datetime.fromtimestamp(now - CALIBRATION_DAYS * 86400, timezone.utc).isoformat()
            groups = history_groups(self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query))
            result = calibrate_compressor(groups.get(compressor["entity_id"], []), groups.get(heater["entity_id"], []),
                                          heater["entity_id"], groups.get(house_id, []), house_id)
            return {"entity_id": house_id, "name": state["attributes"].get("friendly_name", house_id), "days": CALIBRATION_DAYS,
                    **(result or {"kw": None, "starts": 0, "samples": 0})}

        try:
            return self.cached(key, 3600, load)
        except ControlError as exc:
            return {"entity_id": house_id, "kw": None, "error": str(exc)}

    def sources(self, config):
        """Where the house's electricity came from per hour over the last day, and the pump's estimated share."""
        key = ("sources", *(config[name] for name in SOURCE_ENTITIES), config["offset_entity"], config["energy_entity"],
               config["price_entity"], config["price_provider"], config["max_age_minutes"])

        def load():
            if not config["grid_import_entity"]:
                raise ControlError("Välj husets elflöden under inställningarna: minst köpt el, och sol eller batteri.")
            now = time.time()
            end = int(now // 3600) * 3600
            start = end - 86400
            states = {s["entity_id"]: s for s in self.ha.states()}
            chosen = {name[:-len("_entity")]: config[name] for name in SOURCE_ENTITIES if config[name]}
            power = {}
            for flow, entity_id in chosen.items():
                if entity_id not in states:
                    raise ControlError(f"{entity_id} saknas i Home Assistant.")
                unit = states[entity_id]["attributes"].get("unit_of_measurement")
                if unit not in ENERGY_UNITS and unit not in POWER_UNITS:
                    raise ControlError(f"{entity_id}: välj en energi- (kWh) eller effektgivare (W).")
                power[flow] = unit in POWER_UNITS
            query = urlencode({
                "filter_entity_id": ",".join(chosen.values()),
                "end_time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                "significant_changes_only": "0",
            })
            stamp = datetime.fromtimestamp(start - 3600, timezone.utc).isoformat()
            groups = history_groups(self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query))
            flows = {flow: hourly_energy(groups.get(entity_id, []), entity_id, start, end, power[flow])
                     for flow, entity_id in chosen.items()}
            house = split_sources(flows, start, end)
            known = [hour for hour in house if hour["house_kwh"] is not None]
            totals = {name: sum(hour[name] for hour in known) if known else None
                      for name in ("house_kwh", "grid_kwh", "solar_kwh", "battery_kwh")}
            result = {"start": start, "end": end, "house": house, "house_totals": totals,
                      "house_complete": len(known) == len(house), "flows": chosen,
                      "pump": None, "pump_totals": None, "pump_error": None, "currency": None, "checked_at": time.time()}
            try:
                report = self.energy(config)
                result["pump"], result["pump_totals"] = pump_sources(report["hours"], house)
                result["currency"] = report["currency"]
                result["meter"] = report["meter"]
            except ControlError as exc:
                result["pump_error"] = str(exc)
            return result
        return self.cached(key, 300, load)

    def auxiliary(self, config, days=None):
        if days is not None and (type(days) is not int or days not in PERIOD_DAYS):
            raise ControlError("Välj en period på 7, 30 eller 90 dagar.")
        key = ("auxiliary", config["offset_entity"], config["price_entity"], config["price_provider"],
               config["max_age_minutes"], days)

        def load():
            now = time.time()
            if days is None:
                end = int(now // 3600) * 3600
                start = end - 86400
            else:
                start, end = period_bounds(now, days)
            states = self.ha.states()
            registry = self.registry()
            power, contexts = heater_entities(states, pump_device_entities(registry, config["offset_entity"]))
            power_id = power["entity_id"]
            price_id = config["price_entity"]
            price_problem = None
            if price_id:
                platform = next((r.get("platform") for r in registry if r["entity_id"] == price_id), None)
                if (config["price_provider"] == "tibber" and platform != "tibber"
                        or config["price_provider"] == "nordpool" and platform == "tibber"):
                    price_problem = "Prisgivaren hör inte till din sparade elpriskälla. Välj rätt källa och givare."
            ids = [power_id, *[s["entity_id"] for s in contexts.values()]]
            if price_id and not price_problem:
                ids.append(price_id)
            query = urlencode({
                "filter_entity_id": ",".join(ids),
                "end_time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                "significant_changes_only": "0",
            })
            stamp = datetime.fromtimestamp(start - 900, timezone.utc).isoformat()
            groups = history_groups(self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query))
            report = heater_report(groups.get(power_id, []),
                                   [] if price_problem else groups.get(price_id, []),
                                   power_id, price_id,
                                   {key: groups.get(s["entity_id"], []) for key, s in contexts.items()},
                                   start, end, min(config["max_age_minutes"] * 60, 7200))
            if price_problem:
                report["price_error"] = price_problem
            segments, _, _ = price_intervals(
                [] if price_problem else groups.get(price_id, []), price_id, end,
                min(config["max_age_minutes"] * 60, 7200))
            report.update(energy_periods(report["hours"], segments))
            current = {"kw": None, "active": None, "error": None, "reported_at": power.get("last_updated")}
            try:
                fresh_entity({s["entity_id"]: s for s in states}, power_id, config["max_age_minutes"], now,
                             device_peers(registry).get(power_id, ()))
                value = number(power["state"], power_id)
                if value < 0:
                    raise ControlError("Elpatronens rapporterade effekt är negativ.")
                current["kw"] = value * POWER_UNITS[power["attributes"]["unit_of_measurement"]]
                if not math.isfinite(current["kw"]):
                    raise ControlError("Elpatronens rapporterade effekt är för stor.")
                current["active"] = current["kw"] > 0
            except ControlError as exc:
                current.update(kw=None, error=str(exc))
            report.update(current=current, checked_at=now, price_entity=price_id,
                          price_provider=config["price_provider"],
                          meter={"entity_id": power_id, "name": power["attributes"].get("friendly_name", power_id)},
                          context_entities={key: s["entity_id"] for key, s in contexts.items()})
            return report
        return self.cached(key, 120, load)

    def hot_water(self, config):
        key = ("hot_water", config["offset_entity"], config["max_age_minutes"])

        def load():
            now = time.time()
            registry = self.registry()
            states = self.ha.states()
            ids = [e for k, e in hot_water_entities(registry, config["offset_entity"], states).items() if k != "demand"]
            groups = {}
            if ids:
                query = urlencode({
                    "filter_entity_id": ",".join(ids),
                    "end_time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                    "minimal_response": "", "no_attributes": "", "significant_changes_only": "0",
                })
                stamp = datetime.fromtimestamp(now - 7 * 86400, timezone.utc).isoformat()
                groups = history_groups(self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query))
            return hot_water(states, registry, config, groups, now)
        return self.cached(key, 120, load)

    def hot_water_habits(self, config, days=HABIT_DAYS):
        """Draw habits per weekday and hour from the lower tank sensor's history. Cached for six hours."""
        def load():
            now = time.time()
            registry = self.registry()
            states = self.ha.states()
            eid = hot_water_entities(registry, config["offset_entity"], states).get("charge")
            if not eid:
                raise ControlError("Pumpens varmvattengivare (BT6) hittades inte på samma enhet som kurvförskjutningen.")
            fahrenheit = next((s for s in states if s["entity_id"] == eid), {}).get("attributes", {}).get("unit_of_measurement") == "°F"
            points, start = [], now - days * 86400
            while start < now:
                end = min(start + 7 * 86400, now)
                query = urlencode({"filter_entity_id": eid, "end_time": datetime.fromtimestamp(end, timezone.utc).isoformat(),
                                   "minimal_response": "", "no_attributes": "", "significant_changes_only": "0"})
                stamp = quote(datetime.fromtimestamp(start, timezone.utc).isoformat(), safe="")
                rows = history_groups(self.history_request("/history/period/" + stamp + "?" + query)).get(eid, [])
                points += numeric_steps(rows, eid, start, fahrenheit)
                start = end
            points.sort(key=lambda row: row[0])
            saved = self.habit_memory
            if self.habit_path and self.habit_path.exists():
                try:
                    saved = json.loads(self.habit_path.read_text())
                except (OSError, ValueError):
                    logging.getLogger("nibe_comfort").warning("Sparade varmvattenvanor kunde inte läsas; börjar om.")
                    saved = {}
            store = merge_habits(saved if isinstance(saved, dict) else {}, draw_offs(points, now), points, now, days)
            self.habit_memory = store
            if self.habit_path:
                atomic_json(self.habit_path, store)
            return habit_profile(store)
        return self.cached(("habits", config["offset_entity"], days), 6 * 3600, load)

    def control_habits(self, config):
        """Like control_preheat: never let the history read delay a control round."""
        key = config["offset_entity"]
        with self.lock:
            entry = getattr(self, "_habit_entry", None)
            matching = entry is not None and entry[0] == key
            age = time.monotonic() - entry[1] if matching else float("inf")
            if not getattr(self, "habit_loading", False) and age >= 6 * 3600:
                self.habit_loading = True
                threading.Thread(target=self._load_control_habits, args=(key, copy.deepcopy(config)), daemon=True).start()
            if matching and age < 12 * 3600:
                if isinstance(entry[2], str):
                    raise ControlError(entry[2])
                return copy.deepcopy(entry[2])
        raise ControlError("Varmvattenvanorna hämtas i bakgrunden.")

    def _load_control_habits(self, key, config):
        result = "Hämtningen av varmvattenvanor avbröts."
        try:
            result = self.hot_water_habits(config)
        except ControlError as exc:
            result = str(exc)
        except Exception as exc:
            logging.getLogger("nibe_comfort").exception("Internt fel vid hämtning av varmvattenvanor")
            result = f"Internt fel: {type(exc).__name__}."
        finally:
            with self.lock:
                # A failed read is retried within the hour rather than after six.
                stamp = time.monotonic() - (0 if not isinstance(result, str) else 5 * 3600)
                self._habit_entry = (key, stamp, result)
                self.habit_loading = False

    def history(self, config):
        key = ("history", tuple(config["room_sensors"]), config["outdoor_entity"], config["target_temperature"])

        def load():
            end = time.time()
            start = end - 86400
            ids = list(config["room_sensors"])
            if config["outdoor_entity"].startswith("sensor."):
                ids.append(config["outdoor_entity"])
            if not ids:
                return {"start": start, "end": end, "target": config["target_temperature"], "series": []}
            stamp = datetime.fromtimestamp(start, timezone.utc).isoformat()
            query = urlencode({
                "filter_entity_id": ",".join(ids),
                "end_time": datetime.fromtimestamp(end, timezone.utc).isoformat(),
            })
            histories = self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query)
            states = self.ha.states()
            return history_series(histories, config, states, self.ha._temperature_unit, start, end)
        return self.cached(key, 300, load)

    def forecast(self, configured):
        def load():
            states = self.ha.states()
            supported = [
                s for s in states if s["entity_id"].startswith("weather.")
                and int(s["attributes"].get("supported_features", 0)) & 3
            ]
            if configured:
                candidates = [s for s in supported if s["entity_id"] == configured]
            else:
                smhi = {r["entity_id"] for r in self.registry() if r.get("platform") == "smhi"}
                candidates = [s for s in supported if s["entity_id"] in smhi]
                if not candidates:
                    candidates = supported
            if len(candidates) != 1:
                raise ControlError("Välj en väderentitet för prognosen; ingen entydig väderkälla hittades.")
            weather = candidates[0]
            eid = weather["entity_id"]
            if weather["state"] in ("unknown", "unavailable"):
                raise ControlError("Väderkällan är otillgänglig.")
            forecast_type = "hourly" if int(weather["attributes"]["supported_features"]) & 2 else "daily"
            response = self.ha.request("/services/weather/get_forecasts?return_response", {"entity_id": eid, "type": forecast_type})
            try:
                rows = response["service_response"][eid]["forecast"]
            except (KeyError, TypeError) as exc:
                raise ControlError("Väderkällan returnerade ingen prognos.") from exc
            if not isinstance(rows, list) or not rows:
                raise ControlError("Väderprognosen är tom.")
            points = []
            now = time.time()
            unit = weather["attributes"].get("temperature_unit")
            wind_factor = WIND_UNITS.get(weather["attributes"].get("wind_speed_unit") or "km/h")
            for row in rows[:72]:
                try:
                    stamp = datetime.fromisoformat(row["datetime"].replace("Z", "+00:00")).timestamp()
                except (KeyError, TypeError, ValueError, AttributeError) as exc:
                    raise ControlError("Väderprognosen innehåller en ogiltig tidpunkt.") from exc
                if stamp < now - (3600 if forecast_type == "hourly" else 86400):
                    continue
                temp = temperature({"entity_id": eid, "attributes": {"temperature": row.get("temperature"), "temperature_unit": unit}})
                wind = row.get("wind_speed")
                wind = (float(wind) * wind_factor if wind_factor and isinstance(wind, (int, float))
                        and not isinstance(wind, bool) and 0 <= wind < 500 else None)
                points.append({"timestamp": stamp, "temperature": temp, "condition": row.get("condition", ""),
                               "wind_speed": wind})
            if not points:
                raise ControlError("Väderprognosen innehåller bara gamla tidpunkter.")
            return {
                "entity_id": eid, "name": weather["attributes"].get("friendly_name", eid),
                "type": forecast_type, "points": points, "fetched_at": now,
                "note": "Prognosen visas som beslutsstöd. Den styr bara värmen om väderframförhållningen är påslagen.",
            }
        return self.cached(("forecast", configured), 1800, load)

    def prices(self, config):
        price_id = config["price_entity"]
        if not price_id:
            provider = "Nord Pool" if config["price_provider"] == "nordpool" else "Tibber"
            raise ControlError(f"Välj en elprisgivare för kommande priser från {provider}.")

        def load():
            registry = self.registry()
            states = {s["entity_id"]: s for s in self.ha.states()}
            entity = fresh_entity(states, price_id, config["max_age_minutes"], time.time())
            number(entity["state"], "Aktuellt elpris")
            platform = next((r.get("platform") for r in registry if r["entity_id"] == price_id), None)
            if config["price_provider"] == "tibber" and platform != "tibber":
                raise ControlError("Tibber är vald elpriskälla. Välj en Tibber-prisgivare eller byt källa till Nord Pool och spara.")
            if config["price_provider"] == "nordpool" and platform == "tibber":
                raise ControlError("Nord Pool är vald elpriskälla men givaren tillhör Tibber. Välj rätt prisgivare och spara.")
            if config["price_provider"] == "nordpool" and "raw_today" in entity["attributes"]:
                attrs = entity["attributes"]
                if not re.fullmatch(r"[^\s/]+/(?:kWh|MWh)", attrs.get("unit_of_measurement", ""), re.I):
                    raise ControlError("Nord Pool-givarens prisenhet måste vara valuta/kWh eller valuta/MWh.")
                tomorrow = attrs.get("raw_tomorrow", []) if attrs.get("tomorrow_valid") is True else []
                if not isinstance(attrs["raw_today"], list) or not isinstance(tomorrow, list):
                    raise ControlError("Nord Pool-givaren har ogiltiga prisattribut.")
                return nordpool_prices(attrs["raw_today"] + tomorrow)
            if config["price_provider"] == "nordpool" and platform == "nordpool":
                return self.nordpool_service_prices(entity, states, registry)
            if config["price_provider"] == "nordpool":
                raise ControlError("Vald Nord Pool-givare saknar kommande priser. Nord Pool med raw_today/raw_tomorrow eller Nord Pools prisåtgärd behövs.")
            now = time.time()
            local = datetime.fromtimestamp(now).astimezone()
            midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
            body = {
                "start": (midnight - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
                "end": (midnight + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
            }
            return tibber_prices(self.ha.request("/services/tibber/get_prices?return_response", body))
        return self.cached(("prices", config["price_provider"], price_id, config["max_age_minutes"]), 900, load)

    def nordpool_service_prices(self, entity, states, registry):
        selected = next(r for r in registry if r["entity_id"] == entity["entity_id"])
        entry = selected.get("config_entry_id")
        area = entity["attributes"].get("region")
        if area not in ("SE1", "SE2", "SE3", "SE4"):
            match = re.search(r"(?:^|_)(se[1-4])(?:_|$)", entity["entity_id"], re.I)
            area = match[1].upper() if match else None
        unit = entity["attributes"].get("unit_of_measurement", "")
        match = re.fullmatch(r"([A-Z]{3})/(kWh|MWh)", unit)
        if not isinstance(entry, str) or not entry or not area or not match:
            raise ControlError("Nord Pool: kan inte identifiera konfiguration, valuta eller elområde. Behåll SE1–SE4 i givarens entitets-id och använd valuta/kWh eller valuta/MWh.")
        local_date = self.ha.request("/template", {"template": "{{ now().date().isoformat() | to_json }}"})
        try:
            today = datetime.strptime(local_date, "%Y-%m-%d").date()
        except (TypeError, ValueError) as exc:
            raise ControlError("Home Assistant returnerade ett ogiltigt lokalt datum för Nord Pool.") from exc
        days = [today]
        # The official integration has one tomorrow-availability sensor per area/device.
        availability = [states[r["entity_id"]] for r in registry if r.get("platform") == "nordpool"
                        and r.get("device_id") and r.get("device_id") == selected.get("device_id")
                        and r["entity_id"].startswith("binary_sensor.") and r["entity_id"] in states]
        if len(availability) == 1 and availability[0]["state"] == "on":
            fresh_entity(states, availability[0]["entity_id"], 24 * 60, time.time())
            days.append(today + timedelta(days=1))
        rows = []
        for day in days:
            response = self.ha.request("/services/nordpool/get_prices_for_date?return_response", {
                "config_entry": entry, "date": day.isoformat(), "areas": [area], "currency": match[1]})
            try:
                values = response["service_response"][area]
            except (KeyError, TypeError) as exc:
                raise ControlError(f"Nord Pool saknar priser för {area} {day}.") from exc
            if not isinstance(values, list) or not values:
                raise ControlError(f"Nord Pool saknar priser för {area} {day}.")
            rows.extend(values)
        return nordpool_prices(rows, "price", 0.001 if match[2] == "kWh" else 1)

    def plan(self, config, status, events=None):
        key = ("plan", json.dumps(config, sort_keys=True))

        def load():
            now = time.time()
            start, end = now - 86400, now + 36 * 3600
            notes = []
            result = {
                "start": start, "end": end, "now": now,
                "outdoor": {"history": [], "forecast": [], "error": None},
                "prices": {"points": [], "low": config["price_low"], "high": config["price_high"], "unit": "", "error": None},
                "offset": {"history": [], "planned": [], "desired": [], "changes": [], "done": [], "min": config["min_offset"],
                           "max": config["max_offset"], "base": config["base_offset"], "error": None},
                "curve": {"points": [], "fit": None, "current": None, "forecast_range": None, "supply_entity": None, "error": None},
                "notes": notes,
            }
            states = {s["entity_id"]: s for s in self.ha.states()}
            registry = self.registry()
            supply_id = supply_entity(registry, config["offset_entity"])
            result["curve"]["supply_entity"] = supply_id
            ids = [e for e in (config["outdoor_entity"], config["offset_entity"], supply_id) if e and e.startswith(("sensor.", "number."))]
            groups = {}
            if ids:
                curve_start = now - 7 * 86400
                query = urlencode({
                    "filter_entity_id": ",".join(ids),
                    "end_time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                    "minimal_response": "", "no_attributes": "", "significant_changes_only": "0",
                })
                stamp = datetime.fromtimestamp(curve_start, timezone.utc).isoformat()
                groups = history_groups(self.history_request("/history/period/" + quote(stamp, safe="") + "?" + query))

            def steps(eid, since):
                unit = states.get(eid, {}).get("attributes", {}).get("unit_of_measurement")
                return numeric_steps(groups.get(eid, []), eid, since, unit == "°F")

            outdoor_all = steps(config["outdoor_entity"], now - 7 * 86400) if config["outdoor_entity"] in groups else []
            offset_all = steps(config["offset_entity"], now - 7 * 86400) if config["offset_entity"] in groups else []
            recent = lambda rows: [[max(start, t), v] for i, (t, v) in enumerate(rows)
                                   if t >= start or i + 1 == len(rows) or rows[i + 1][0] > start]
            result["outdoor"]["history"] = recent(outdoor_all)
            result["offset"]["history"] = recent(offset_all)
            if not outdoor_all:
                result["outdoor"]["error"] = "Ingen historik för utomhusgivaren."
            if not offset_all:
                result["offset"]["error"] = "Ingen historik för kurvförskjutningen."

            forecast = []
            try:
                forecast = [[p["timestamp"], p["temperature"]] for p in self.forecast(config["forecast_entity"])["points"]]
            except ControlError as exc:
                result["outdoor"]["error"] = str(exc)
            result["outdoor"]["forecast"] = [p for p in forecast if p[0] <= end]

            prices = []
            try:
                prices = self.prices(config)
            except ControlError as exc:
                result["prices"]["error"] = str(exc)
            result["prices"]["points"] = [p for p in prices if start - 3600 <= p[0] <= end]
            if config.get("price_mode") == "relative":
                result["prices"].update(relative_limits(prices, now, config))
            result["prices"]["end"] = price_end(prices)
            price_id = config["price_entity"]
            if price_id in states:
                result["prices"]["unit"] = states[price_id]["attributes"].get("unit_of_measurement", "")
            use_prices = bool(prices)

            result["_forecast"], result["_prices"], result["_use_prices"] = forecast, prices, use_prices

            if not supply_id:
                result["curve"]["error"] = "Pumpens beräknade framledning hittades inte; värmekurvan kan inte visas."
            elif supply_id not in groups or not outdoor_all or not offset_all:
                result["curve"]["error"] = "För lite historik för att visa värmekurvan ännu."
            else:
                points = curve_points(steps(supply_id, now - 7 * 86400), outdoor_all, offset_all)
                current_offset = offset_all[-1][1]
                result["curve"]["points"] = points
                result["curve"]["fit"] = fit_curve(points, current_offset)
                if points:
                    result["curve"]["current"] = {"outdoor": points[-1][0], "supply": points[-1][1], "offset": points[-1][2]}
                if result["curve"]["fit"] is None:
                    result["curve"]["error"] = "För få punkter med nuvarande förskjutning för att rita en kurva ännu."
            future = [t for s, t in forecast if now <= s <= end]
            if future:
                result["curve"]["forecast_range"] = [min(future), max(future)]
            return result
        result = self.cached(key, 300, load)
        now = time.time()
        forecast, prices, use_prices = result.pop("_forecast"), result.pop("_prices"), result.pop("_use_prices")
        result["now"] = now
        end = result["end"] = max(result["end"], now + 36 * 3600)
        windows = []
        if config["preheat_enabled"]:
            try:
                windows = self.preheat(config)["windows"]
            except ControlError as exc:
                result["notes"].append(f"Förvärmning: {exc}")
        plan = planned_offsets(config, status, forecast, prices, now, end, use_prices, windows)
        result["offset"].update(planned=plan["planned"], desired=plan["desired"], changes=plan["changes"])
        result["offset"]["done"] = actual_changes(result["offset"]["history"], events or [], result["start"])
        result["notes"].extend(plan["notes"])
        if (status.get("fireplace") or {}).get("active_since") is not None:
            result["notes"].append("Misstänkt extravärme: planen antar nuvarande rumstemperatur och fortsatt kaminläge. Varaktigheten är okänd; planen räknas om vid nästa avläsning.")
        return result

    def fireplace_savings(self, config, days=30):
        """Estimated pump electricity saved by each finished fire in the period."""
        if type(days) is not int or days not in PERIOD_DAYS:
            raise ControlError("Välj en period på 7, 30 eller 90 dagar.")
        if not config["fireplace_enabled"]:
            raise ControlError("Kaminobservationen är av. Slå på den för att se vad brasorna sparar.")
        report = self.energy(config, days)
        outdoor_id = config["outdoor_entity"]
        outdoor = self.store.load([outdoor_id]).get(outdoor_id, {}) if outdoor_id else {}
        result = fireplace_savings(report["hours"], outdoor, self.fireplace_intervals(), time.time())
        result.update(days=days, start=report["start"], end=report["end"], currency=report["currency"],
                      method=report["method"], has_outdoor=bool(outdoor))
        return result

    def house_model(self, config):
        """Learn from Home Assistant history (7 days) plus everything stored earlier. Cached for an hour."""
        episodes = self.fireplace_intervals()
        key = ("model", tuple(control_rooms(config)), config["outdoor_entity"], config["offset_entity"],
               tuple((e["start"], e["end"]) for e in episodes))

        def load():
            now = time.time()
            rooms = list(control_rooms(config))
            result = {"model": None, "indoor": {}, "outdoor": {}, "offset": {}, "now": now, "error": None}
            if not rooms or not config["offset_entity"]:
                result["error"] = "Välj rum och pumpens kurvförskjutning först."
                return result
            ids = rooms + ([config["outdoor_entity"]] if config["outdoor_entity"].startswith("sensor.") else [])
            states = self.ha.states()
            stored = self.store.load(ids + [config["offset_entity"]])
            latest = [max(stored[e]) for e in ids + [config["offset_entity"]] if stored[e]]
            # Backfill once, then refresh only recent hours, retaining a two-day overlap.
            start = max(now - 7 * 86400, min(latest) - 2 * 86400) if len(latest) == len(ids) + 1 else now - 7 * 86400
            start = math.floor(start / 3600) * 3600
            while start < now:
                end = min(start + 86400, now)
                stamp = quote(datetime.fromtimestamp(start, timezone.utc).isoformat(), safe="")
                end_time = datetime.fromtimestamp(end, timezone.utc).isoformat()
                histories = self.history_request("/history/period/" + stamp + "?" + urlencode({
                    "filter_entity_id": ",".join(ids), "end_time": end_time, "significant_changes_only": "0"}))
                series = history_series(histories, config, states, self.ha._temperature_unit, start, end)["series"]
                rows = [(line["entity_id"], h, v) for line in series
                        for h, v in hourly_means(line["points"], start, end).items()]
                del histories, series
                offset_rows = history_groups(self.history_request("/history/period/" + stamp + "?" + urlencode({
                    "filter_entity_id": config["offset_entity"], "end_time": end_time,
                    "minimal_response": "", "no_attributes": "", "significant_changes_only": "0"})))
                offset_steps = numeric_steps(offset_rows.get(config["offset_entity"], []), config["offset_entity"], start)
                rows += [(config["offset_entity"], h, v) for h, v in hourly_means(offset_steps, start, end).items()]
                self.store.add(rows, now)
                del offset_rows, offset_steps, rows
                start = end
            stored = self.store.load(rooms + [config["outdoor_entity"], config["offset_entity"]])
            hours = set.intersection(*(set(stored[e]) for e in rooms))
            indoor = {h: sum(stored[e][h] for e in rooms) / len(rooms) for h in hours}
            result.update(indoor=indoor, outdoor=stored.get(config["outdoor_entity"], {}), offset=stored[config["offset_entity"]])
            training = {h: value for h, value in indoor.items() if not any(
                e["start"] - 3600 <= h <= (e["end"] + 6 * 3600 if e["end"] is not None else now)
                for e in episodes)}
            result["excluded_hours"] = len(indoor) - len(training)
            result["model"] = learn(training, result["outdoor"], result["offset"], now)
            if result["excluded_hours"]:
                result["model"]["message"] += (
                    f" {result['excluded_hours']} timmar kring misstänkt extravärme undantas från pumpinlärningen."
                )
            return result
        return self.cached(key, 3600, load)

    def preheat(self, config):
        """Pre-heating windows from the selected price source and learned lead time."""
        if config["preheat_enabled"]:
            entity = fresh_entity({s["entity_id"]: s for s in self.ha.states()}, config["price_entity"],
                                  config["max_age_minutes"], time.time())
            number(entity["state"], "Aktuellt elpris")
        key = ("preheat", tuple(control_rooms(config)), config["offset_entity"], config["preheat_degrees"],
               config["price_provider"], config["price_entity"], config["max_age_minutes"],
               config["solar_mode"], config["forecast_entity"], config["forecast_mode"], config.get("forecast_feel"),
               config["preheat_plan_mode"],
               tuple((e["start"], e["end"]) for e in self.fireplace_intervals()))

        def load():
            # Solar rules alone need no prices; everything else that asks for this schedule does.
            prices = self.prices(config) if config["price_entity"] or config["solar_mode"] == "off" else []
            model = None
            try:
                model = self.house_model(config)["model"]
            except Exception:  # the model only tunes the lead time; defaults work without it
                model = None
            lead = lead_hours(model, config["preheat_degrees"])
            tau = ((model or {}).get("facts") or {}).get("time_constant_hours") if model and model["status"] == "good" else None
            fixed = preheat_windows(prices, time.time(), lead, config["preheat_degrees"])
            planned = (planned_preheat_windows(prices, time.time(), lead, config["preheat_degrees"], tau)
                       if config["preheat_plan_mode"] != "off" else fixed)
            result = planned if config["preheat_plan_mode"] == "on" else fixed
            result["planned_windows"] = planned["windows"] if config["preheat_plan_mode"] == "shadow" else None
            result["lead_hours"] = lead
            result["lead_source"] = "learned" if model and model["status"] == "good" else "default"
            result["prices"] = [[t, p] for t, p in prices]
            result["model"] = {key: model.get(key) for key in ("status", "beta", "lag", "normal_rise")} if model else None
            result["sunny_hours"] = None
            result["forecast"] = []
            if config["solar_mode"] != "off" or config["forecast_mode"] != "off":
                try:
                    forecast = self.forecast(config["forecast_entity"])
                    if forecast["type"] == "hourly":
                        if config["solar_mode"] != "off":
                            result["sunny_hours"] = sunny_hours(forecast["points"], time.time())
                        if config["forecast_mode"] != "off":
                            feel = felt_temperature if config.get("forecast_feel") else (lambda p: p["temperature"])
                            result["forecast"] = [[p["timestamp"], feel(p)] for p in forecast["points"]]
                            result["forecast_feel"] = bool(config.get("forecast_feel"))
                except Exception:  # the forecast only trims pre-heating and looks ahead; control works without it
                    result["sunny_hours"], result["forecast"] = None, []
            return result
        return self.cached(key, 900, load)

    def learning(self, config, status, events=None):
        """Model summary, recent indoor temperature and a 24-hour prediction along the current plan."""
        data = self.house_model(config)
        now = time.time()
        model = data["model"]
        result = {"now": now, "error": data["error"], "model": model, "history": [], "prediction": [],
                  "fireplace_periods": [{"start": e["start"], "end": e["end"] if e["end"] is not None else now}
                                       for e in self.fireplace_intervals()
                                       if e["end"] is None or e["end"] >= now - 86400],
                  "target": config["target_temperature"], "preheat": {"enabled": config["preheat_enabled"],
                  "degrees": config["preheat_degrees"], "windows": [], "lead_hours": None, "lead_source": None, "note": None}}
        result["history"] = [[h + 1800, round(v, 2)] for h, v in sorted(data["indoor"].items()) if h >= now - 36 * 3600]
        try:
            schedule = self.preheat(config)
            result["preheat"].update(windows=schedule["windows"], lead_hours=schedule["lead_hours"],
                                     lead_source=schedule["lead_source"], note=schedule["note"] or None)
        except ControlError as exc:
            result["preheat"]["note"] = str(exc)
        if (status.get("fireplace") or {}).get("active_since") is not None:
            result["prediction_note"] = "Temperaturprognosen väntar: misstänkt extravärme har okänd fortsatt effekt."
            return result
        if not model or not model.get("beta") or status.get("indoor") is None:
            return result
        plan = self.plan(config, status, events)
        steps = sorted([[h, v] for h, v in data["offset"].items()] + [list(p) for p in plan["offset"]["planned"]])
        current = status.get("current_offset")
        offset_at = lambda t: (value_at(steps, t) if value_at(steps, t) is not None else current if current is not None else config["base_offset"])
        forecast = plan["outdoor"]["forecast"]
        outdoor_now = next((v for _, v in reversed(plan["outdoor"]["history"]) if v is not None), None)
        fallback = outdoor_now if outdoor_now is not None else (sum(data["outdoor"].values()) / len(data["outdoor"]) if data["outdoor"] else 0)
        outdoor_at = lambda t: (value_at(forecast, t) if forecast and value_at(forecast, t) is not None else fallback)
        result["prediction"] = predict(model, status["indoor"], now, offset_at, outdoor_at)
        return result

"""Calendar-period summaries for measured costs and observed control changes."""

from collections import defaultdict
from datetime import datetime, timedelta

from controller import ControlError
from energy import price_shift


PERIOD_DAYS = (7, 30, 90)


def period_bounds(now, days):
    if type(days) is not int or days not in PERIOD_DAYS:
        raise ControlError("Välj en period på 7, 30 eller 90 dagar.")
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - timedelta(days=days)).timestamp(), midnight.timestamp()


def energy_periods(hours, price_segments):
    daily = defaultdict(list)
    monthly = defaultdict(list)
    for hour in hours:
        local = datetime.fromtimestamp(hour["start"]).astimezone()
        daily[local.date().isoformat()].append(hour)
        monthly[local.strftime("%Y-%m")].append(hour)
    return {
        "daily": [summarize(key, entries, price_segments) for key, entries in sorted(daily.items())],
        "monthly": [summarize(key, entries, price_segments) for key, entries in sorted(monthly.items())],
    }


def summarize(period, hours, price_segments):
    measured = [hour for hour in hours if hour["kwh"] is not None]
    priced = [hour for hour in hours if hour["cost"] is not None]
    return {
        "period": period,
        "kwh": sum(hour["kwh"] for hour in measured) if measured else None,
        "cost": sum(hour["cost"] for hour in priced) if priced else None,
        "coverage_hours": sum(hour["coverage_seconds"] for hour in hours) / 3600,
        "priced_hours": sum(hour["priced_seconds"] for hour in hours) / 3600,
        "complete_hours": len(measured),
        "priced_complete_hours": len(priced),
        "total_hours": len(hours),
        "price_shift": price_shift(hours, price_segments),
    }


def action_periods(comparisons):
    all_actions = defaultdict(lambda: {"kind": "", "observations": 0, "estimated_savings": 0.0,
                                       "estimated_kwh_change": 0.0})
    daily = defaultdict(lambda: {"observations": 0, "estimated_savings": 0.0})
    monthly = defaultdict(lambda: {"observations": 0, "estimated_savings": 0.0})
    items = []
    labels = {"offset": "Kurvförskjutning", "thermostat": "Termostat"}
    for change in comparisons:
        if change.get("kind") not in labels:
            continue
        before, after = change.get("before"), change.get("after")
        if not before or not after or before.get("cost") is None or after.get("cost") is None:
            continue
        savings = before["cost"] - after["cost"]
        kwh_change = (before["kwh"] - after["kwh"]
                      if before.get("kwh") is not None and after.get("kwh") is not None else None)
        items.append({
            "timestamp": change["timestamp"], "kind": change["kind"], "label": labels[change["kind"]],
            "entity_id": change.get("entity_id"), "previous": change.get("previous"),
            "value": change.get("value"), "unit": change.get("unit", ""),
            "contributions": change.get("contributions"), "price": change.get("price"),
            "price_unit": change.get("price_unit"), "target": change.get("target"),
            "preheat": change.get("preheat"), "before": before, "after": after,
            "estimated_savings": savings, "estimated_kwh_change": kwh_change,
        })
        local = datetime.fromtimestamp(change["timestamp"]).astimezone()
        groups = (
            all_actions[change["kind"]],
            daily[local.date().isoformat()],
            monthly[local.strftime("%Y-%m")],
        )
        for group in groups:
            group["observations"] += 1
            group["estimated_savings"] += savings
        all_actions[change["kind"]]["kind"] = change["kind"]
        if kwh_change is not None:
            all_actions[change["kind"]]["estimated_kwh_change"] += kwh_change
    by_kind = sorted(
        [{**value, "label": labels[key]} for key, value in all_actions.items()],
        key=lambda item: item["estimated_savings"], reverse=True,
    )
    return {
        "by_kind": by_kind,
        "daily": [{"period": key, **value} for key, value in sorted(daily.items())],
        "monthly": [{"period": key, **value} for key, value in sorted(monthly.items())],
        "items": items,
        "observations": sum(item["observations"] for item in by_kind),
    }


def degree_cost(daily, indoor, outdoor, fires=(), month_days=30):
    """What one degree warmer indoors costs per month, from the pump's own measured days.

    Daily energy is fitted against the day's indoor-minus-outdoor difference (E = slope * diff + base);
    the slope is the extra kWh per day for every degree, the base is mostly hot water. With too little
    spread in outdoor temperature the plain ratio E / diff is used instead, an upper bound because it
    also counts hot water. Days with fireplace heat are left out: free heat would make degrees look cheap.
    """
    fire_days = set()
    for fire in fires:
        start = datetime.fromtimestamp(fire["start"]).astimezone().date()
        end = datetime.fromtimestamp(fire["end"]).astimezone().date() if fire.get("end") else None
        day = start
        while end is None and day == start or end is not None and day <= end:
            fire_days.add(day.isoformat())
            day += timedelta(days=1)
    pairs = defaultdict(list)
    for hour, value in indoor.items():
        if outdoor.get(hour) is not None:
            pairs[datetime.fromtimestamp(hour).astimezone().date().isoformat()].append(value - outdoor[hour])
    days = []
    for item in daily:
        diffs = pairs.get(item["period"], [])
        if item.get("kwh") is None or item.get("complete_hours", 0) < 20 or len(diffs) < 12 or item["period"] in fire_days:
            continue
        diff = sum(diffs) / len(diffs)
        if diff < 5:  # mild days: hot water dominates and the house barely needs heat
            continue
        price = item["cost"] / item["kwh"] if item["cost"] is not None and item["kwh"] > 0 else None
        days.append((diff, item["kwh"], price))
    if len(days) < 3:
        return None
    mean_diff = sum(d for d, _, _ in days) / len(days)
    mean_kwh = sum(k for _, k, _ in days) / len(days)
    spread = max(d for d, _, _ in days) - min(d for d, _, _ in days)
    slope, method = None, "ratio"
    if len(days) >= 7 and spread >= 4:
        variance = sum((d - mean_diff) ** 2 for d, _, _ in days)
        fitted = sum((d - mean_diff) * (k - mean_kwh) for d, k, _ in days) / variance
        if 0 < fitted <= mean_kwh / mean_diff:
            slope, method = fitted, "fit"
    if slope is None:
        slope = mean_kwh / mean_diff
    prices = [p for _, _, p in days if p is not None]
    price = sum(prices) / len(prices) if len(prices) >= 3 else None
    kwh = slope * month_days
    return {"method": method, "days": len(days), "mean_difference": round(mean_diff, 1),
            "kwh_per_month": round(kwh, 1), "price": round(price, 3) if price is not None else None,
            "cost_per_month": round(kwh * price, 1) if price is not None else None}

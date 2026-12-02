"""Door-to-door trip planner for the Pink Line.

All money, time and CO2 numbers are ESTIMATES from simple rules below,
good enough for a demo. Tune the constants once real data is available.
"""

import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = json.loads((Path(__file__).parent / "data" / "pink_line.json").read_text(encoding="utf-8"))
LINE = DATA["line"]
STATIONS = DATA["stations"]
STATION_BY_ID = {s["id"]: s for s in STATIONS}
PLACES = DATA["places"]
SHOPS = DATA["shops"]
IST = ZoneInfo("Asia/Kolkata")

ROAD_FACTOR = 1.3          # roads are longer than straight lines
WALK_KMPH = 4.8
AUTO_KMPH, AUTO_WAIT = 20, 4
CAB_KMPH, CAB_WAIT = 18, 6  # peak-hour city speed
BIKE_KMPH, BIKE_PARK = 22, 3
MAX_WALK_MIN = 15
CO2_KG_PER_KM = {"cab": 0.17, "auto": 0.10, "bike": 0.06, "metro": 0.025, "walk": 0.0}


def km_between(a, b):
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def auto_fare(km):
    return round(25 + max(0.0, km - 1.5) * 17)


def cab_fare(km):
    return round(60 + km * 16)


def nearest_station(point):
    return min(STATIONS, key=lambda s: km_between(point, s))


def road_leg(frm, to, label_from, label_to):
    """Walk if short, otherwise auto."""
    km = km_between(frm, to) * ROAD_FACTOR
    walk_min = km / WALK_KMPH * 60
    if walk_min <= MAX_WALK_MIN:
        mode, minutes, cost = "walk", walk_min, 0
    else:
        mode, minutes, cost = "auto", km / AUTO_KMPH * 60 + AUTO_WAIT, auto_fare(km)
    return {
        "type": mode,
        "from": label_from,
        "to": label_to,
        "km": round(km, 1),
        "min": max(1, round(minutes)),
        "cost": cost,
        "co2": round(km * CO2_KG_PER_KM[mode], 2),
        "path": [[frm["lat"], frm["lng"]], [to["lat"], to["lng"]]],
    }


def metro_fare(stops):
    for slab in DATA["fare_slabs"]:
        if stops <= slab["max_stops"]:
            return slab["fare"]
    return DATA["fare_slabs"][-1]["fare"]


def pick_exit(station, dest_name):
    words = {w for w in dest_name.lower().replace(",", " ").split() if len(w) > 2}
    best, best_score = station["exits"][0], 0
    for ex in station["exits"]:
        score = len(words & set(ex["to"].lower().replace(",", " ").split()))
        if score > best_score:
            best, best_score = ex, score
    return best


def parse_hhmm(value):
    if not value:
        return None
    try:
        h, m = value.split(":")
        return int(h), int(m)
    except ValueError:
        return None


def plan_trip(origin, dest, arrive_by=None, now=None):
    """origin/dest: {"name", "lat", "lng"}. arrive_by: "HH:MM" (24h) or None."""
    now = now or datetime.now(IST)
    board, alight = nearest_station(origin), nearest_station(dest)
    i, j = STATIONS.index(board), STATIONS.index(alight)
    stops = abs(i - j)
    direct_km = km_between(origin, dest) * ROAD_FACTOR

    legs, metro_useful = [], stops >= 1 and direct_km > 3
    if metro_useful:
        step = 1 if j > i else -1
        seq = [STATIONS[k] for k in range(i, j + step, step)]
        metro_km = sum(km_between(a, b) for a, b in zip(seq, seq[1:])) * 1.05
        access = road_leg(origin, board, origin["name"], board["name"])
        egress = road_leg(alight, dest, alight["name"], dest["name"])
        exit_ = pick_exit(alight, dest["name"])
        egress["exit"] = exit_
        egress["feeder"] = alight.get("feeder")
        metro = {
            "type": "metro",
            "from": board["name"],
            "to": alight["name"],
            "towards": STATIONS[-1]["name"] if j > i else STATIONS[0]["name"],
            "stops": stops,
            "km": round(metro_km, 1),
            "wait": LINE["headway_min"] // 2,
            "min": round(LINE["headway_min"] / 2 + stops * LINE["min_per_stop"]),
            "cost": metro_fare(stops),
            "co2": round(metro_km * CO2_KG_PER_KM["metro"], 2),
            "station_ids": [s["id"] for s in seq],
            "path": [[s["lat"], s["lng"]] for s in seq],
        }
        legs = [access, metro, egress]
    else:
        exit_ = None
        legs = [road_leg(origin, dest, origin["name"], dest["name"])]

    total_min = sum(l["min"] for l in legs)
    total_cost = sum(l["cost"] for l in legs)
    total_co2 = round(sum(l["co2"] for l in legs), 2)

    cab = {"mode": "cab", "min": round(direct_km / CAB_KMPH * 60 + CAB_WAIT), "cost": cab_fare(direct_km),
           "co2": round(direct_km * CO2_KG_PER_KM["cab"], 2)}
    bike = {"mode": "bike", "min": round(direct_km / BIKE_KMPH * 60 + BIKE_PARK), "cost": round(direct_km * 3),
            "co2": round(direct_km * CO2_KG_PER_KM["bike"], 2)}
    mine = {"mode": "metro" if metro_useful else legs[0]["type"], "min": total_min, "cost": total_cost, "co2": total_co2}

    hhmm = parse_hhmm(arrive_by)
    if hhmm:
        arrive = now.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        if arrive < now:
            arrive += timedelta(days=1)
        leave = arrive - timedelta(minutes=total_min + 5)  # 5 min buffer
    else:
        leave = now
        arrive = now + timedelta(minutes=total_min)

    return {
        "origin": origin,
        "destination": dest,
        "metro_useful": metro_useful,
        "legs": legs,
        "exit": exit_,
        "totals": {"min": total_min, "cost": total_cost, "co2": total_co2, "km": round(direct_km, 1)},
        "compare": [mine, cab, bike],
        "savings": {
            "money_vs_cab": cab["cost"] - total_cost,
            "co2_vs_cab": round(cab["co2"] - total_co2, 2),
            "minutes_vs_cab": total_min - cab["min"],
        },
        "leave_by": leave.strftime("%H:%M"),
        "arrive_at": arrive.strftime("%H:%M"),
        "arrive_by": arrive_by,
        "points": (10 + round(legs[1]["km"])) if metro_useful else 0,
        "estimated": True,
    }

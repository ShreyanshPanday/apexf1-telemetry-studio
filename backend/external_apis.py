"""OpenF1 (Team Radio & Live Telemetry) and Jolpica/Ergast (Standings & Driver Career) clients."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from backend.config import CACHE_DIR, JOLPICA_BASE_URL, OPENF1_BASE_URL

_HTTP_TIMEOUT = 15.0
_DRIVER_INDEX_CACHE = CACHE_DIR / "jolpica_drivers_all.json"
_MEMORY_CACHE: dict[str, tuple[float, Any]] = {}


def _cache_get(key: str, ttl: float = 300.0) -> Optional[Any]:
    entry = _MEMORY_CACHE.get(key)
    if entry and (time.time() - entry[0]) < ttl:
        return entry[1]
    return None


def _cache_set(key: str, value: Any) -> Any:
    _MEMORY_CACHE[key] = (time.time(), value)
    return value


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


async def fetch_openf1_team_radio(
    year: int,
    country_name: str,
    event_name: str,
    session_name: str,
    session_start_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    """Fetch team radio audio clips & transcripts metadata from OpenF1 for 2023+ sessions."""
    if year < 2023:
        return {
            "available": False,
            "reason": "OpenF1 team radio audio archives are available from the 2023 season onward.",
            "messages": [],
        }

    cache_key = f"openf1_radio:{year}:{event_name}:{session_name}"
    cached = _cache_get(cache_key, ttl=3600.0)
    if cached is not None:
        return cached

    # Map FastF1 session names to OpenF1 session_name
    sname_map = {
        "race": "Race",
        "qualifying": "Qualifying",
        "sprint": "Sprint",
        "sprint qualifying": "Sprint Qualifying",
        "sprint shootout": "Sprint Shootout",
        "practice 1": "Practice 1",
        "practice 2": "Practice 2",
        "practice 3": "Practice 3",
    }
    openf1_sname = sname_map.get(session_name.lower(), session_name)

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(
                f"{OPENF1_BASE_URL}/sessions",
                params={"year": year, "session_name": openf1_sname},
            )
            if resp.status_code != 200:
                return {"available": False, "reason": f"OpenF1 returned HTTP {resp.status_code}", "messages": []}

            sessions = resp.json()
            if not sessions:
                return {"available": False, "reason": "No matching OpenF1 session found.", "messages": []}

            # Match best session by country or event substring or date
            target = None
            country_low = (country_name or "").lower()
            event_low = (event_name or "").lower()
            for s in sessions:
                sc = (s.get("country_name") or "").lower()
                sloc = (s.get("location") or "").lower()
                scirc = (s.get("circuit_short_name") or "").lower()
                if (country_low and (country_low in sc or sc in country_low)) or (
                    sloc and sloc in event_low
                ) or (scirc and scirc in event_low):
                    target = s
                    break

            if target is None and session_start_utc is not None:
                best_diff = float("inf")
                for s in sessions:
                    dt = _parse_iso(s.get("date_start", ""))
                    if dt:
                        diff = abs((dt.replace(tzinfo=None) - session_start_utc.replace(tzinfo=None)).total_seconds())
                        if diff < best_diff:
                            best_diff = diff
                            target = s

            if target is None:
                return {"available": False, "reason": "Could not match OpenF1 session.", "messages": []}

            skey = target["session_key"]
            s_start = _parse_iso(target.get("date_start", ""))

            radio_resp = await client.get(f"{OPENF1_BASE_URL}/team_radio", params={"session_key": skey})
            drv_resp = await client.get(f"{OPENF1_BASE_URL}/drivers", params={"session_key": skey})

            drivers_by_num: dict[int, dict[str, Any]] = {}
            if drv_resp.status_code == 200:
                for d in drv_resp.json():
                    num = d.get("driver_number")
                    if num is not None:
                        drivers_by_num[int(num)] = d

            messages = []
            if radio_resp.status_code == 200:
                for r in radio_resp.json():
                    num = r.get("driver_number")
                    d_info = drivers_by_num.get(int(num), {}) if num is not None else {}
                    dt = _parse_iso(r.get("date", ""))
                    rel_sec = None
                    if dt and s_start:
                        rel_sec = round((dt - s_start).total_seconds(), 2)
                    t_color = d_info.get("team_colour") or "94A3B8"
                    if not str(t_color).startswith("#"):
                        t_color = f"#{t_color}"
                    messages.append(
                        {
                            "timestamp": r.get("date"),
                            "relative_sec": rel_sec,
                            "driver_number": str(num) if num is not None else "",
                            "driver_code": d_info.get("name_acronym") or f"#{num}",
                            "driver_name": d_info.get("full_name") or f"Driver #{num}",
                            "team_name": d_info.get("team_name") or "",
                            "team_color": t_color,
                            "recording_url": r.get("recording_url"),
                        }
                    )

            messages.sort(key=lambda m: m["timestamp"] or "")
            result = {
                "available": True,
                "session_key": skey,
                "count": len(messages),
                "messages": messages,
            }
            return _cache_set(cache_key, result)
    except Exception as exc:
        return {"available": False, "reason": f"OpenF1 lookup failed: {exc}", "messages": []}


async def fetch_openf1_live_snapshot() -> dict[str, Any]:
    """Fetch the latest live/recent session snapshot from OpenF1."""
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            sess_r = await client.get(f"{OPENF1_BASE_URL}/sessions", params={"session_key": "latest"})
            if sess_r.status_code != 200 or not sess_r.json():
                return {"live": False, "error": "OpenF1 latest session unavailable"}

            session_info = sess_r.json()[0]
            skey = session_info["session_key"]

            # Fetch endpoints with bounded concurrency & 429 retry so OpenF1 never throttles
            import asyncio
            from datetime import timedelta

            sem = asyncio.Semaphore(3)

            async def _fetch_openf1(path_or_url: str, params: Optional[dict[str, Any]] = None) -> list[Any]:
                url = path_or_url if path_or_url.startswith("http") else f"{OPENF1_BASE_URL}/{path_or_url}"
                for attempt in range(4):
                    async with sem:
                        res = await client.get(url, params=params)
                        await asyncio.sleep(0.15)
                    if res.status_code == 200:
                        j = res.json()
                        return j if isinstance(j, list) else []
                    if res.status_code == 429:
                        await asyncio.sleep(0.6 * (attempt + 1))
                        continue
                    return []
                return []

            keys = ["drivers", "positions", "intervals", "stints", "weather", "race_control", "team_radio", "laps"]
            paths = ["drivers", "position", "intervals", "stints", "weather", "race_control", "team_radio", "laps"]
            results = await asyncio.gather(*[_fetch_openf1(p, {"session_key": skey}) for p in paths])
            data: dict[str, list[Any]] = dict(zip(keys, results))

            # Fetch recent window of live location (X, Y) & car_data (speed, rpm, gear, throttle, brake, drs)
            lap_times = [_parse_iso(lrow.get("date_start", "")) for lrow in data["laps"] if lrow.get("date_start")]
            lap_times = [t for t in lap_times if t is not None]
            latest_lap_ts = max(lap_times) if lap_times else (_parse_iso(session_info.get("date_end", "")) or _parse_iso(session_info.get("date_start", "")))

            loc_rows: list[dict[str, Any]] = []
            car_rows: list[dict[str, Any]] = []
            if latest_lap_ts is not None:
                win_start = (latest_lap_ts - timedelta(seconds=15)).strftime("%Y-%m-%dT%H:%M:%S")
                loc_rows, car_rows = await asyncio.gather(
                    _fetch_openf1(f"{OPENF1_BASE_URL}/location?session_key={skey}&date>={win_start}"),
                    _fetch_openf1(f"{OPENF1_BASE_URL}/car_data?session_key={skey}&date>={win_start}"),
                )

            # Build/cache track outline for this live session_key from one clean lap
            track_cache_key = f"live_track:{skey}"
            track_geom = _cache_get(track_cache_key, ttl=86400.0)
            if track_geom is None:
                track_geom = {"x": [], "y": [], "corners": [], "drs_segments": [], "rotation": 0.0}
                clean_lap = next((l for l in data["laps"] if l.get("lap_duration") and l.get("date_start") and not l.get("is_pit_out_lap")), None)
                if clean_lap:
                    ls = _parse_iso(clean_lap["date_start"])
                    if ls:
                        le = ls + timedelta(seconds=float(clean_lap["lap_duration"]))
                        ls_s = ls.strftime("%Y-%m-%dT%H:%M:%S")
                        le_s = le.strftime("%Y-%m-%dT%H:%M:%S")
                        dn_ref = clean_lap["driver_number"]
                        tr_pts = await _fetch_openf1(
                            f"{OPENF1_BASE_URL}/location?session_key={skey}&driver_number={dn_ref}&date>={ls_s}&date<={le_s}"
                        )
                        pts = [p for p in tr_pts if p.get("x") != 0 or p.get("y") != 0]
                        if len(pts) >= 20:
                            step = max(1, len(pts) // 280)
                            sub = pts[::step]
                            track_geom = {
                                "x": [round(float(p["x"]), 1) for p in sub],
                                "y": [round(float(p["y"]), 1) for p in sub],
                                "corners": [],
                                "drs_segments": [],
                                "rotation": 0.0,
                            }
                            _cache_set(track_cache_key, track_geom)

            # Latest per driver helper
            def latest_by_driver(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
                out: dict[int, dict[str, Any]] = {}
                for row in rows:
                    dn = row.get("driver_number")
                    if dn is not None:
                        out[int(dn)] = row
                return out

            drivers_map = latest_by_driver(data["drivers"])
            pos_map = latest_by_driver(data["positions"])
            int_map = latest_by_driver(data["intervals"])
            stint_map = latest_by_driver(data["stints"])
            loc_map = latest_by_driver(loc_rows)
            car_map = latest_by_driver(car_rows)

            latest_lap_map: dict[int, dict[str, Any]] = {}
            best_lap_map: dict[int, float] = {}
            for lap in data["laps"]:
                dn = lap.get("driver_number")
                if dn is None:
                    continue
                dn = int(dn)
                latest_lap_map[dn] = lap
                dur = _safe_float(lap.get("lap_duration"))
                if dur and (dn not in best_lap_map or dur < best_lap_map[dn]):
                    best_lap_map[dn] = dur

            standings = []
            for dn, d in drivers_map.items():
                pos_row = pos_map.get(dn, {})
                int_row = int_map.get(dn, {})
                stint_row = stint_map.get(dn, {})
                lap_row = latest_lap_map.get(dn, {})
                loc_row = loc_map.get(dn, {})
                car_row = car_map.get(dn, {})
                t_col = d.get("team_colour") or "94A3B8"
                if not str(t_col).startswith("#"):
                    t_col = f"#{t_col}"
                standings.append(
                    {
                        "driver_number": str(dn),
                        "code": d.get("name_acronym") or f"#{dn}",
                        "name": d.get("full_name") or f"Driver {dn}",
                        "team": d.get("team_name") or "",
                        "team_color": t_col,
                        "position": pos_row.get("position") or 99,
                        "gap_to_leader": int_row.get("gap_to_leader"),
                        "interval": int_row.get("interval"),
                        "compound": stint_row.get("compound") or "UNKNOWN",
                        "tyre_age": (
                            (lap_row.get("lap_number") or 0)
                            - (stint_row.get("lap_start") or 0)
                            + (stint_row.get("tyre_age_at_start") or 0)
                            if stint_row
                            else None
                        ),
                        "lap": lap_row.get("lap_number"),
                        "last_lap": _safe_float(lap_row.get("lap_duration")),
                        "best_lap": best_lap_map.get(dn),
                        "s1": _safe_float(lap_row.get("duration_sector_1")),
                        "s2": _safe_float(lap_row.get("duration_sector_2")),
                        "s3": _safe_float(lap_row.get("duration_sector_3")),
                        "speed_trap": lap_row.get("st_speed"),
                        "x": loc_row.get("x"),
                        "y": loc_row.get("y"),
                        "speed": car_row.get("speed"),
                        "rpm": car_row.get("rpm"),
                        "gear": car_row.get("n_gear"),
                        "throttle": car_row.get("throttle") if (car_row.get("throttle") or 0) <= 100 else 0,
                        "brake": car_row.get("brake") if (car_row.get("brake") or 0) <= 100 else 0,
                        "drs": car_row.get("drs"),
                    }
                )
            standings.sort(key=lambda x: x["position"])

            weather_latest = data["weather"][-1] if data["weather"] else {}
            rc_msgs = data["race_control"][-25:] if data["race_control"] else []
            radios = []
            for r in data["team_radio"][-30:]:
                dn = r.get("driver_number")
                d = drivers_map.get(int(dn), {}) if dn is not None else {}
                t_col = d.get("team_colour") or "94A3B8"
                if not str(t_col).startswith("#"):
                    t_col = f"#{t_col}"
                radios.append(
                    {
                        "timestamp": r.get("date"),
                        "driver_number": str(dn) if dn is not None else "",
                        "driver_code": d.get("name_acronym") or f"#{dn}",
                        "driver_name": d.get("full_name") or "",
                        "team_color": t_col,
                        "recording_url": r.get("recording_url"),
                    }
                )

            date_end = _parse_iso(session_info.get("date_end", ""))
            date_start = _parse_iso(session_info.get("date_start", ""))
            now = datetime.now(date_start.tzinfo) if date_start and date_start.tzinfo else datetime.utcnow()
            is_live_now = bool(date_start and date_end and date_start <= now <= date_end)

            return {
                "live": True,
                "is_live_now": is_live_now,
                "session": session_info,
                "track": track_geom,
                "standings": standings,
                "weather": weather_latest,
                "race_control": list(reversed(rc_msgs)),
                "team_radio": list(reversed(radios)),
            }
    except Exception as exc:
        return {"live": False, "error": str(exc)}


async def _get_all_jolpica_drivers() -> list[dict[str, Any]]:
    """Fetch and disk-cache the complete F1 driver directory from Jolpica."""
    cached = _cache_get("jolpica_all_drivers", ttl=86400.0)
    if cached is not None:
        return cached

    if _DRIVER_INDEX_CACHE.exists():
        age = time.time() - _DRIVER_INDEX_CACHE.stat().st_mtime
        if age < 86400 * 7:
            try:
                data = json.loads(_DRIVER_INDEX_CACHE.read_text(encoding="utf-8"))
                return _cache_set("jolpica_all_drivers", data)
            except Exception:
                pass

    all_drivers: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=20.0) as client:
        offset = 0
        limit = 100
        while True:
            r = await client.get(
                f"{JOLPICA_BASE_URL}/drivers.json",
                params={"limit": limit, "offset": offset},
            )
            if r.status_code != 200:
                break
            mr = r.json().get("MRData", {})
            total = int(mr.get("total", 0))
            drivers = mr.get("DriverTable", {}).get("Drivers", [])
            if not drivers:
                break
            all_drivers.extend(drivers)
            offset += len(drivers)
            if offset >= total:
                break

    if all_drivers:
        try:
            _DRIVER_INDEX_CACHE.write_text(json.dumps(all_drivers), encoding="utf-8")
        except Exception:
            pass
    return _cache_set("jolpica_all_drivers", all_drivers)


async def search_drivers(query: str = "", year: Optional[int] = None) -> list[dict[str, Any]]:
    """Search drivers across F1 history, or list drivers from a specific season."""
    if year is not None:
        cache_key = f"jolpica_drivers_year:{year}"
        cached = _cache_get(cache_key, ttl=3600.0)
        if cached is not None:
            drivers = cached
        else:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                r = await client.get(f"{JOLPICA_BASE_URL}/{year}/drivers.json", params={"limit": 100})
                drivers = (
                    r.json().get("MRData", {}).get("DriverTable", {}).get("Drivers", [])
                    if r.status_code == 200
                    else []
                )
            _cache_set(cache_key, drivers)
    else:
        drivers = await _get_all_jolpica_drivers()

    q = (query or "").strip().lower()
    out = []
    for d in drivers:
        full_name = f"{d.get('givenName', '')} {d.get('familyName', '')}".strip()
        code = d.get("code") or ""
        nat = d.get("nationality") or ""
        did = d.get("driverId") or ""
        if q:
            hay = f"{full_name} {code} {nat} {did}".lower()
            if q not in hay:
                continue
        out.append(
            {
                "driver_id": did,
                "code": code,
                "number": d.get("permanentNumber") or "",
                "name": full_name,
                "given_name": d.get("givenName", ""),
                "family_name": d.get("familyName", ""),
                "dob": d.get("dateOfBirth", ""),
                "nationality": nat,
                "url": d.get("url", ""),
            }
        )
    # Sort modern/numbered drivers first when browsing without query
    if not q and year is None:
        out.sort(key=lambda x: (0 if x["code"] else 1, x["family_name"]))
    return out[:150]


async def fetch_driver_races(driver_id: str) -> dict[str, Any]:
    """Fetch complete race-by-race history and career stats for a specific F1 driver."""
    cache_key = f"driver_races:{driver_id}"
    cached = _cache_get(cache_key, ttl=3600.0)
    if cached is not None:
        return cached

    races: list[dict[str, Any]] = []
    driver_info: dict[str, Any] = {}

    async with httpx.AsyncClient(timeout=20.0) as client:
        # Driver bio
        d_resp = await client.get(f"{JOLPICA_BASE_URL}/drivers/{driver_id}.json")
        if d_resp.status_code == 200:
            d_list = d_resp.json().get("MRData", {}).get("DriverTable", {}).get("Drivers", [])
            if d_list:
                driver_info = d_list[0]

        offset = 0
        limit = 100
        while True:
            r = await client.get(
                f"{JOLPICA_BASE_URL}/drivers/{driver_id}/results.json",
                params={"limit": limit, "offset": offset},
            )
            if r.status_code != 200:
                break
            mr = r.json().get("MRData", {})
            total = int(mr.get("total", 0))
            race_list = mr.get("RaceTable", {}).get("Races", [])
            if not race_list:
                break
            for race in race_list:
                res = (race.get("Results") or [{}])[0]
                if not driver_info and res.get("Driver"):
                    driver_info = res["Driver"]
                yr = int(race.get("season", 0))
                pos_text = res.get("positionText", "")
                pos_num = int(res["position"]) if str(res.get("position", "")).isdigit() else None
                races.append(
                    {
                        "year": yr,
                        "round": int(race.get("round", 0)),
                        "race_name": race.get("raceName", ""),
                        "date": race.get("date", ""),
                        "circuit": race.get("Circuit", {}).get("circuitName", ""),
                        "country": race.get("Circuit", {}).get("Location", {}).get("country", ""),
                        "locality": race.get("Circuit", {}).get("Location", {}).get("locality", ""),
                        "constructor": res.get("Constructor", {}).get("name", ""),
                        "grid": int(res["grid"]) if str(res.get("grid", "")).isdigit() else None,
                        "position": pos_num,
                        "position_text": pos_text,
                        "points": float(res.get("points", 0) or 0),
                        "laps": int(res.get("laps", 0) or 0),
                        "status": res.get("status", ""),
                        "time": (res.get("Time") or {}).get("time"),
                        "fastest_lap": (res.get("FastestLap") or {}).get("Time", {}).get("time"),
                        "fastest_lap_rank": (res.get("FastestLap") or {}).get("rank"),
                        "can_replay": yr >= 2018,
                    }
                )
            offset += len(race_list)
            if offset >= total:
                break

    # Newest races first
    races.sort(key=lambda x: (x["year"], x["round"]), reverse=True)

    wins = sum(1 for r in races if r["position"] == 1)
    podiums = sum(1 for r in races if r["position"] in (1, 2, 3))
    poles = sum(1 for r in races if r["grid"] == 1)
    total_pts = round(sum(r["points"] for r in races), 1)
    teams = []
    for r in reversed(races):
        if r["constructor"] and r["constructor"] not in teams:
            teams.append(r["constructor"])
    years_active = sorted({r["year"] for r in races})

    result = {
        "driver": {
            "driver_id": driver_id,
            "code": driver_info.get("code", ""),
            "number": driver_info.get("permanentNumber", ""),
            "name": f"{driver_info.get('givenName', '')} {driver_info.get('familyName', '')}".strip() or driver_id,
            "dob": driver_info.get("dateOfBirth", ""),
            "nationality": driver_info.get("nationality", ""),
            "url": driver_info.get("url", ""),
        },
        "stats": {
            "starts": len(races),
            "wins": wins,
            "podiums": podiums,
            "poles": poles,
            "total_points": total_pts,
            "seasons_count": len(years_active),
            "first_year": years_active[0] if years_active else None,
            "last_year": years_active[-1] if years_active else None,
            "teams": teams,
        },
        "races": races,
    }
    return _cache_set(cache_key, result)


async def fetch_season_standings(year: int, round_num: Optional[int] = None) -> dict[str, Any]:
    """Fetch WDC and WCC championship standings for a given year (and optional round)."""
    cache_key = f"standings:{year}:{round_num or 'latest'}"
    cached = _cache_get(cache_key, ttl=1800.0)
    if cached is not None:
        return cached

    prefix = f"{JOLPICA_BASE_URL}/{year}/{round_num}" if round_num else f"{JOLPICA_BASE_URL}/{year}"
    driver_standings = []
    constructor_standings = []

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            dr_resp = await client.get(f"{prefix}/driverStandings.json")
            if dr_resp.status_code == 200:
                lists = (
                    dr_resp.json()
                    .get("MRData", {})
                    .get("StandingsTable", {})
                    .get("StandingsLists", [])
                )
                if lists:
                    for row in lists[0].get("DriverStandings", []):
                        drv = row.get("Driver", {})
                        cons = (row.get("Constructors") or [{}])[0]
                        driver_standings.append(
                            {
                                "position": int(row.get("position", 0) or 0),
                                "points": float(row.get("points", 0) or 0),
                                "wins": int(row.get("wins", 0) or 0),
                                "driver_id": drv.get("driverId", ""),
                                "code": drv.get("code", ""),
                                "name": f"{drv.get('givenName', '')} {drv.get('familyName', '')}".strip(),
                                "nationality": drv.get("nationality", ""),
                                "constructor": cons.get("name", ""),
                            }
                        )

            cr_resp = await client.get(f"{prefix}/constructorStandings.json")
            if cr_resp.status_code == 200:
                lists = (
                    cr_resp.json()
                    .get("MRData", {})
                    .get("StandingsTable", {})
                    .get("StandingsLists", [])
                )
                if lists:
                    for row in lists[0].get("ConstructorStandings", []):
                        cons = row.get("Constructor", {})
                        constructor_standings.append(
                            {
                                "position": int(row.get("position", 0) or 0),
                                "points": float(row.get("points", 0) or 0),
                                "wins": int(row.get("wins", 0) or 0),
                                "constructor_id": cons.get("constructorId", ""),
                                "name": cons.get("name", ""),
                                "nationality": cons.get("nationality", ""),
                            }
                        )

            rounds_total = 0
            sched_resp = await client.get(f"{JOLPICA_BASE_URL}/{year}.json", params={"limit": 50})
            if sched_resp.status_code == 200:
                rounds_total = int(sched_resp.json().get("MRData", {}).get("total", 0) or 0)
    except Exception:
        rounds_total = 0

    note = ""
    if year < 1958:
        note = "Constructors' Championship was first awarded in 1958."

    result = {
        "year": year,
        "round": round_num,
        "rounds_total": rounds_total,
        "note": note,
        "driver_standings": driver_standings,
        "constructor_standings": constructor_standings,
    }
    return _cache_set(cache_key, result)


async def _yt_search_videos(client: httpx.AsyncClient, query: str, category: str, max_items: int = 5) -> list[dict[str, Any]]:
    import json as _json
    import re

    resp = await client.get("https://www.youtube.com/results", params={"search_query": query})
    if resp.status_code != 200:
        return []
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", resp.text)
    if not m:
        return []
    data = _json.loads(m.group(1))
    sections = (
        data.get("contents", {})
        .get("twoColumnSearchResultsRenderer", {})
        .get("primaryContents", {})
        .get("sectionListRenderer", {})
        .get("contents", [])
    )
    out = []
    for sec in sections:
        items = sec.get("itemSectionRenderer", {}).get("contents", [])
        for item in items:
            vr = item.get("videoRenderer")
            if not vr:
                continue
            vid = vr.get("videoId")
            if not vid:
                continue
            title = "".join(r.get("text", "") for r in vr.get("title", {}).get("runs", []))
            channel = "".join(r.get("text", "") for r in vr.get("ownerText", {}).get("runs", []))
            duration = vr.get("lengthText", {}).get("simpleText", "")
            is_live = bool(vr.get("badges", []) and any("LIVE" in str(b).upper() for b in vr["badges"])) or not duration
            is_official = "formula 1" in channel.lower()
            out.append(
                {
                    "video_id": vid,
                    "title": title,
                    "channel": channel,
                    "duration": duration or ("LIVE" if is_live else ""),
                    "category": category,
                    "is_live": is_live,
                    "is_official": is_official,
                    "embed_url": f"https://www.youtube-nocookie.com/embed/{vid}?rel=0",
                    "watch_url": f"https://www.youtube.com/watch?v={vid}",
                }
            )
            if len(out) >= max_items:
                return out
    return out


async def fetch_race_footage(
    year: int,
    event_name: str,
    session_name: str = "Race",
) -> dict[str, Any]:
    """Find official F1 full race replays, live streams, highlights, and onboard laps."""
    cache_key = f"footage_v2:{year}:{event_name}:{session_name}"
    cached = _cache_get(cache_key, ttl=3600.0)
    if cached is not None:
        return cached

    queries = [
        (f"Formula 1 {year} {event_name} Full Race", "FULL RACE"),
        (f"Formula 1 {year} {event_name} {session_name} Highlights", "HIGHLIGHTS"),
        (f"Formula 1 {year} {event_name} Pole Lap Onboard", "ONBOARD"),
        (f"Formula 1 {year} {event_name} Live Race", "LIVE / FULL"),
    ]
    seen_ids: set[str] = set()
    videos: list[dict[str, Any]] = []

    try:
        async with httpx.AsyncClient(
            timeout=15.0,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as client:
            import asyncio

            batches = await asyncio.gather(
                *[_yt_search_videos(client, q, cat, max_items=5) for q, cat in queries],
                return_exceptions=True,
            )
            for batch in batches:
                if not isinstance(batch, list):
                    continue
                for v in batch:
                    if v["video_id"] in seen_ids:
                        continue
                    t_low = v["title"].lower()
                    if str(year) not in t_low and not v["is_official"]:
                        continue
                    # Refine category based on title keywords
                    if "full race" in t_low or "full replay" in t_low:
                        v["category"] = "FULL RACE"
                    elif "onboard" in t_low or "pole lap" in t_low:
                        v["category"] = "ONBOARD"
                    elif "highlights" in t_low:
                        v["category"] = "HIGHLIGHTS"
                    seen_ids.add(v["video_id"])
                    videos.append(v)
    except Exception:
        pass

    cat_rank = {"FULL RACE": 0, "LIVE / FULL": 1, "HIGHLIGHTS": 2, "ONBOARD": 3}
    videos.sort(key=lambda v: (0 if v["is_official"] else 1, cat_rank.get(v["category"], 4)))
    result = {
        "year": year,
        "event_name": event_name,
        "session_name": session_name,
        "videos": videos[:12],
        "f1tv_url": f"https://f1tv.formula1.com/search?q={year}%20{event_name.replace(' ', '%20')}",
        "youtube_search_url": f"https://www.youtube.com/results?search_query=Formula+1+{year}+{event_name.replace(' ', '+')}+Full+Race",
    }
    return _cache_set(cache_key, result)


async def search_youtube_footage(query: str) -> dict[str, Any]:
    """Search YouTube for any F1 full race, live stream, onboard, or highlight video."""
    q = (query or "").strip()
    if not q:
        return {"query": q, "videos": []}
    try:
        async with httpx.AsyncClient(
            timeout=15.0,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as client:
            videos = await _yt_search_videos(client, f"Formula 1 {q}" if "f1" not in q.lower() and "formula" not in q.lower() else q, "SEARCH", max_items=10)
            videos.sort(key=lambda v: (0 if v["is_official"] else 1))
            return {"query": q, "videos": videos}
    except Exception as exc:
        return {"query": q, "videos": [], "error": str(exc)}

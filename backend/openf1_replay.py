"""OpenF1-powered full telemetry, track replay, tyre deg, fuel & Alpha/Beta/Delta builder (2023+)."""
from __future__ import annotations

import asyncio
import gzip
import json
import math
from datetime import datetime
from typing import Any, Optional

import httpx
import numpy as np

from backend.config import (
    CACHE_DIR,
    COMPOUND_COLORS,
    OPENF1_BASE_URL,
    get_engine_supplier,
    get_max_fuel_kg,
)

_COMPOUND_SHORT = {
    "SOFT": "S",
    "MEDIUM": "M",
    "HARD": "H",
    "INTERMEDIATE": "I",
    "WET": "W",
    "UNKNOWN": "U",
}

_MEM_REPLAY: dict[tuple[int, str, str], dict[str, Any]] = {}
_MEM_AUX: dict[tuple[int, str, str], dict[str, Any]] = {}


def _parse_ts(ts: Optional[str]) -> Optional[float]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _clean_float(val: Any, digits: int = 3) -> Optional[float]:
    try:
        if val is None or val == "":
            return None
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


async def _get_json(client: httpx.AsyncClient, path: str, params: dict[str, Any]) -> list[Any]:
    for attempt in range(4):
        resp = await client.get(f"{OPENF1_BASE_URL}/{path}", params=params)
        if resp.status_code == 200:
            data = resp.json()
            return data if isinstance(data, list) else []
        if resp.status_code == 429:
            await asyncio.sleep(0.8 * (attempt + 1))
            continue
        return []
    return []


async def resolve_openf1_session(
    year: int, event_name: str, country: str, location: str, session_type: str
) -> Optional[dict[str, Any]]:
    sname_map = {
        "r": "Race",
        "race": "Race",
        "q": "Qualifying",
        "qualifying": "Qualifying",
        "s": "Sprint",
        "sprint": "Sprint",
        "sq": "Sprint Qualifying",
        "ss": "Sprint Shootout",
        "sprint qualifying": "Sprint Qualifying",
        "sprint shootout": "Sprint Shootout",
        "fp1": "Practice 1",
        "practice 1": "Practice 1",
        "fp2": "Practice 2",
        "practice 2": "Practice 2",
        "fp3": "Practice 3",
        "practice 3": "Practice 3",
    }
    target_sname = sname_map.get(session_type.strip().lower(), session_type)

    async with httpx.AsyncClient(timeout=20.0) as client:
        sessions = await _get_json(client, "sessions", {"year": year, "session_name": target_sname})
        if not sessions and target_sname == "Sprint Qualifying":
            sessions = await _get_json(client, "sessions", {"year": year, "session_name": "Sprint Shootout"})
        if not sessions:
            return None

        ev_l = (event_name or "").lower()
        ct_l = (country or "").lower()
        loc_l = (location or "").lower()
        for s in sessions:
            sc = (s.get("country_name") or "").lower()
            sl = (s.get("location") or "").lower()
            scirc = (s.get("circuit_short_name") or "").lower()
            if (
                (ct_l and (ct_l in sc or sc in ct_l))
                or (loc_l and (loc_l in sl or sl in loc_l))
                or (scirc and scirc in ev_l)
            ):
                return s
        return None


async def _fetch_driver_telemetry_cached(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, session_key: int, driver_number: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cache_file = CACHE_DIR / f"openf1_drv_{session_key}_{driver_number}.json.gz"
    if cache_file.exists():
        try:
            data = json.loads(gzip.decompress(cache_file.read_bytes()).decode("utf-8"))
            return data.get("loc", []), data.get("car", [])
        except Exception:
            pass

    async with sem:
        loc_task = _get_json(client, "location", {"session_key": session_key, "driver_number": driver_number})
        car_task = _get_json(client, "car_data", {"session_key": session_key, "driver_number": driver_number})
        loc, car = await asyncio.gather(loc_task, car_task)
        await asyncio.sleep(0.15)

    try:
        payload = json.dumps({"loc": loc, "car": car}).encode("utf-8")
        cache_file.write_bytes(gzip.compress(payload))
    except Exception:
        pass
    return loc, car


async def build_openf1_replay(
    year: int,
    gp_key: str,
    event_info: dict[str, Any],
    session_type: str,
) -> dict[str, Any]:
    cache_key = (year, gp_key, session_type.strip().lower())
    if cache_key in _MEM_REPLAY:
        return _MEM_REPLAY[cache_key]

    s_info = await resolve_openf1_session(
        year=year,
        event_name=event_info.get("event_name", gp_key),
        country=event_info.get("country", ""),
        location=event_info.get("location", ""),
        session_type=session_type,
    )
    if not s_info:
        raise ValueError(f"OpenF1 session not found for {year} {gp_key} {session_type}")

    skey = int(s_info["session_key"])
    replay_cache_file = CACHE_DIR / f"openf1_replay_{skey}.json.gz"
    aux_cache_file = CACHE_DIR / f"openf1_aux_{skey}.json.gz"
    if replay_cache_file.exists() and aux_cache_file.exists():
        try:
            payload = json.loads(gzip.decompress(replay_cache_file.read_bytes()).decode("utf-8"))
            aux = json.loads(gzip.decompress(aux_cache_file.read_bytes()).decode("utf-8"))
            _MEM_REPLAY[cache_key] = payload
            _MEM_AUX[cache_key] = aux
            return payload
        except Exception:
            pass

    async with httpx.AsyncClient(timeout=35.0) as client:
        drivers_raw, laps_raw, stints_raw, intervals_raw, pos_raw, pit_raw, weather_raw, rc_raw = await asyncio.gather(
            _get_json(client, "drivers", {"session_key": skey}),
            _get_json(client, "laps", {"session_key": skey}),
            _get_json(client, "stints", {"session_key": skey}),
            _get_json(client, "intervals", {"session_key": skey}),
            _get_json(client, "position", {"session_key": skey}),
            _get_json(client, "pit", {"session_key": skey}),
            _get_json(client, "weather", {"session_key": skey}),
            _get_json(client, "race_control", {"session_key": skey}),
        )

        # Deduplicate drivers
        drv_by_num: dict[int, dict[str, Any]] = {}
        for d in drivers_raw:
            dn = d.get("driver_number")
            if dn is not None:
                drv_by_num[int(dn)] = d

        sem = asyncio.Semaphore(3)
        drv_nums = sorted(drv_by_num.keys())
        tel_results = await asyncio.gather(
            *[_fetch_driver_telemetry_cached(client, sem, skey, dn) for dn in drv_nums]
        )
        tel_by_num = {dn: res for dn, res in zip(drv_nums, tel_results)}

    # Group laps, stints, intervals, position, pit by driver_number
    laps_by_num: dict[int, list[dict[str, Any]]] = {dn: [] for dn in drv_nums}
    for l in laps_raw:
        dn = l.get("driver_number")
        if dn is not None and int(dn) in laps_by_num:
            laps_by_num[int(dn)].append(l)
    for dn in laps_by_num:
        laps_by_num[dn].sort(key=lambda x: x.get("lap_number") or 0)

    stints_by_num: dict[int, list[dict[str, Any]]] = {dn: [] for dn in drv_nums}
    for st in stints_raw:
        dn = st.get("driver_number")
        if dn is not None and int(dn) in stints_by_num:
            stints_by_num[int(dn)].append(st)

    pit_by_num: dict[int, set[int]] = {dn: set() for dn in drv_nums}
    for p in pit_raw:
        dn = p.get("driver_number")
        ln = p.get("lap_number")
        if dn is not None and ln is not None and int(dn) in pit_by_num:
            pit_by_num[int(dn)].add(int(ln))

    pos_by_num: dict[int, list[tuple[float, int]]] = {dn: [] for dn in drv_nums}
    for p in pos_raw:
        dn = p.get("driver_number")
        ts = _parse_ts(p.get("date"))
        if dn is not None and ts is not None and int(dn) in pos_by_num:
            pos_by_num[int(dn)].append((ts, int(p.get("position") or 99)))
    for dn in pos_by_num:
        pos_by_num[dn].sort(key=lambda x: x[0])

    int_by_num: dict[int, list[tuple[float, Optional[float], Optional[float]]]] = {dn: [] for dn in drv_nums}
    for iv in intervals_raw:
        dn = iv.get("driver_number")
        ts = _parse_ts(iv.get("date"))
        if dn is not None and ts is not None and int(dn) in int_by_num:
            g = _clean_float(iv.get("gap_to_leader"), 3)
            i = _clean_float(iv.get("interval"), 3)
            int_by_num[int(dn)].append((ts, g, i))
    for dn in int_by_num:
        int_by_num[dn].sort(key=lambda x: x[0])

    # Determine timeline bounds anchored to first lap start / session start
    session_name = s_info.get("session_name") or session_type
    is_race_like = "race" in session_name.lower() or "sprint" in session_name.lower()

    lap1_starts = [
        _parse_ts(l.get("date_start"))
        for l in laps_raw
        if l.get("lap_number") == 1 and _parse_ts(l.get("date_start")) is not None
    ]
    s_start = _parse_ts(s_info.get("date_start")) or 0.0
    s_end = _parse_ts(s_info.get("date_end")) or (s_start + 3600.0)
    t0 = min(lap1_starts) - 5.0 if lap1_starts else s_start

    # Find actual latest telemetry/lap timestamp
    max_tel_ts = s_end
    for dn in drv_nums:
        loc, car = tel_by_num[dn]
        if loc:
            ts_last = _parse_ts(loc[-1].get("date"))
            if ts_last and ts_last > t0:
                max_tel_ts = max(max_tel_ts, ts_last) if max_tel_ts == s_end else max(max_tel_ts, ts_last)
    # Trim dead time well after checkered flag
    last_lap_ends = []
    for dn in drv_nums:
        if laps_by_num[dn]:
            last_l = laps_by_num[dn][-1]
            ls = _parse_ts(last_l.get("date_start"))
            ld = _clean_float(last_l.get("lap_duration"))
            if ls and ld:
                last_lap_ends.append(ls + ld + 20.0)
    t_end = max(last_lap_ends) if last_lap_ends else s_end
    duration_sec = max(60.0, min(t_end - t0, 10800.0))

    dt_step = 0.5 if duration_sec <= 2700 else 1.0
    n_frames = int(math.floor(duration_sec / dt_step)) + 1
    rel_times = np.round(np.arange(n_frames) * dt_step, 2)
    abs_times = rel_times + t0

    # Track status from race_control flags
    track_status_codes = np.ones(n_frames, dtype=int)
    track_status_events: list[dict[str, Any]] = []
    race_control: list[dict[str, Any]] = []

    for m in sorted(rc_raw, key=lambda x: x.get("date") or ""):
        ts = _parse_ts(m.get("date"))
        t_rel = round(ts - t0, 1) if ts is not None else None
        flag = str(m.get("flag") or "")
        msg = str(m.get("message") or "")
        cat = str(m.get("category") or "")
        race_control.append(
            {
                "t": t_rel,
                "utc": m.get("date") or "",
                "category": cat,
                "message": msg,
                "flag": flag,
                "scope": str(m.get("scope") or ""),
                "driver_number": str(m.get("driver_number") or ""),
                "lap": m.get("lap_number"),
            }
        )
        if t_rel is not None and t_rel >= -60:
            code = None
            up = msg.upper()
            if "RED FLAG" in up or flag.upper() == "RED":
                code = 5
            elif "SAFETY CAR DEPLOYED" in up:
                code = 4
            elif "VIRTUAL SAFETY CAR DEPLOYED" in up:
                code = 6
            elif "TRACK CLEAR" in up or "GREEN LIGHT" in up or "SAFETY CAR IN" in up or "VIRTUAL SAFETY CAR ENDING" in up:
                code = 1
            if code is not None:
                track_status_events.append({"t": max(0.0, t_rel), "status": str(code), "message": msg})
                idx0 = int(np.searchsorted(rel_times, max(0.0, t_rel), side="left"))
                if idx0 < n_frames:
                    track_status_codes[idx0:] = code

    weather_timeline = []
    for w in weather_raw:
        ts = _parse_ts(w.get("date"))
        if ts is None:
            continue
        weather_timeline.append(
            {
                "t": round(ts - t0, 1),
                "air_temp": _clean_float(w.get("air_temperature"), 1),
                "track_temp": _clean_float(w.get("track_temperature"), 1),
                "humidity": _clean_float(w.get("humidity"), 1),
                "pressure": _clean_float(w.get("pressure"), 1),
                "wind_speed": _clean_float(w.get("wind_speed"), 1),
                "wind_dir": int(w.get("wind_direction") or 0),
                "rainfall": bool(w.get("rainfall")),
            }
        )

    # Best sectors & laps
    s1_vals = [l["duration_sector_1"] for l in laps_raw if l.get("duration_sector_1")]
    s2_vals = [l["duration_sector_2"] for l in laps_raw if l.get("duration_sector_2")]
    s3_vals = [l["duration_sector_3"] for l in laps_raw if l.get("duration_sector_3")]
    lt_vals = [l["lap_duration"] for l in laps_raw if l.get("lap_duration")]
    best_s1 = _clean_float(min(s1_vals), 3) if s1_vals else None
    best_s2 = _clean_float(min(s2_vals), 3) if s2_vals else None
    best_s3 = _clean_float(min(s3_vals), 3) if s3_vals else None
    overall_best_lap = _clean_float(min(lt_vals), 3) if lt_vals else None
    max_race_laps = max([int(l.get("lap_number") or 0) for l in laps_raw] or [1])
    max_fuel_kg = get_max_fuel_kg(year, session_name)

    # Order drivers by final position
    def final_pos_for(dn: int) -> int:
        if pos_by_num[dn]:
            return pos_by_num[dn][-1][1]
        return 99

    drv_nums_sorted = sorted(drv_nums, key=lambda dn: (final_pos_for(dn), -len(laps_by_num[dn])))

    driver_meta: list[dict[str, Any]] = []
    drivers_frames: dict[str, dict[str, list[Any]]] = {}
    track_geom: dict[str, Any] = {"x": [], "y": [], "corners": [], "drs_segments": [], "rotation": 0.0, "track_length_m": 5000.0}

    for dn in drv_nums_sorted:
        d = drv_by_num[dn]
        code = str(d.get("name_acronym") or f"#{dn}")
        team = str(d.get("team_name") or "")
        t_col = str(d.get("team_colour") or "38BDF8")
        if not t_col.startswith("#"):
            t_col = f"#{t_col}"
        driver_meta.append(
            {
                "code": code,
                "number": str(dn),
                "name": str(d.get("full_name") or code),
                "team": team,
                "color": t_col,
                "engine": get_engine_supplier(team, year),
                "grid": pos_by_num[dn][0][1] if pos_by_num[dn] else None,
                "final_pos": final_pos_for(dn),
                "points": 0.0,
                "status": "Finished" if len(laps_by_num[dn]) >= max_race_laps - 1 else "",
            }
        )

        loc_raw, car_raw = tel_by_num[dn]
        # Build numpy arrays for location & car_data
        loc_pts = [( _parse_ts(r["date"]), float(r["x"]), float(r["y"]) ) for r in loc_raw if _parse_ts(r.get("date")) is not None and (r.get("x") != 0 or r.get("y") != 0)]
        car_pts = [
            (
                _parse_ts(r["date"]),
                float(r.get("speed") or 0),
                float(r.get("rpm") or 0),
                int(r.get("n_gear") or 0),
                float(r.get("throttle") or 0),
                float(r.get("brake") or 0),
                int(r.get("drs") or 0),
            )
            for r in car_raw
            if _parse_ts(r.get("date")) is not None
        ]

        if len(loc_pts) >= 5:
            lt_arr = np.array([p[0] for p in loc_pts], dtype=float)
            lx_arr = np.array([p[1] for p in loc_pts], dtype=float)
            ly_arr = np.array([p[2] for p in loc_pts], dtype=float)
            mask = (abs_times >= lt_arr[0]) & (abs_times <= lt_arr[-1])
            x_arr = np.interp(abs_times, lt_arr, lx_arr)
            y_arr = np.interp(abs_times, lt_arr, ly_arr)
        else:
            mask = np.zeros(n_frames, dtype=bool)
            x_arr = np.zeros(n_frames)
            y_arr = np.zeros(n_frames)

        if len(car_pts) >= 5:
            ct_arr = np.array([p[0] for p in car_pts], dtype=float)
            spd_arr = np.interp(abs_times, ct_arr, np.array([p[1] for p in car_pts]))
            rpm_arr = np.interp(abs_times, ct_arr, np.array([p[2] for p in car_pts]))
            thr_arr = np.interp(abs_times, ct_arr, np.array([p[4] for p in car_pts]))
            idx_c = np.clip(np.searchsorted(ct_arr, abs_times, side="right") - 1, 0, len(ct_arr) - 1)
            gear_arr = np.array([p[3] for p in car_pts], dtype=int)[idx_c]
            brk_arr = np.array([p[5] for p in car_pts], dtype=float)[idx_c]
            drs_arr = np.array([p[6] for p in car_pts], dtype=int)[idx_c]
        else:
            spd_arr = np.zeros(n_frames)
            rpm_arr = np.zeros(n_frames)
            thr_arr = np.zeros(n_frames)
            gear_arr = np.zeros(n_frames, dtype=int)
            brk_arr = np.zeros(n_frames)
            drs_arr = np.zeros(n_frames, dtype=int)

        # Build track centerline from first driver with full lap telemetry
        if not track_geom["x"] and len(loc_pts) >= 50 and laps_by_num[dn]:
            ref_lap = None
            for l in laps_by_num[dn]:
                if l.get("lap_duration") and _parse_ts(l.get("date_start")) and not l.get("is_pit_out_lap"):
                    ref_lap = l
                    break
            if ref_lap:
                ls = _parse_ts(ref_lap["date_start"])
                le = ls + float(ref_lap["lap_duration"])
                lap_locs = [p for p in loc_pts if ls <= p[0] <= le]
                if len(lap_locs) >= 30:
                    step_t = max(1, len(lap_locs) // 320)
                    sub = lap_locs[::step_t]
                    track_geom["x"] = [round(p[1], 1) for p in sub]
                    track_geom["y"] = [round(p[2], 1) for p in sub]
                    # Compute track length from arc length (OpenF1 x/y are in decimeters -> divide by 10!)
                    pts_xy = np.array([[p[1], p[2]] for p in lap_locs], dtype=float)
                    diffs = np.linalg.norm(np.diff(pts_xy, axis=0), axis=1)
                    arc_m = float(np.sum(diffs)) / 10.0
                    if 1500 <= arc_m <= 8000:
                        track_geom["track_length_m"] = round(arc_m, 1)
                    # DRS segments on ref lap
                    if len(car_pts) >= 30:
                        ct_ref = np.array([p[0] for p in car_pts])
                        drs_ref = np.array([p[6] for p in car_pts])
                        sub_ts = np.array([p[0] for p in sub])
                        ic = np.clip(np.searchsorted(ct_ref, sub_ts, side="right") - 1, 0, len(ct_ref) - 1)
                        d_vals = drs_ref[ic]
                        in_s, s0 = False, 0
                        for idx_d, dv in enumerate(d_vals):
                            act_d = dv in (10, 12, 14)
                            if act_d and not in_s:
                                in_s, s0 = True, idx_d
                            elif not act_d and in_s:
                                in_s = False
                                if idx_d - s0 >= 3:
                                    track_geom["drs_segments"].append([s0, idx_d - 1])

        # Map laps, compounds, tyre age, pits, sectors
        lap_num_arr = np.ones(n_frames, dtype=int)
        comp_arr = ["U"] * n_frames
        tyre_age_arr = np.zeros(n_frames, dtype=int)
        in_pit_arr = np.zeros(n_frames, dtype=int)
        pits_arr = np.zeros(n_frames, dtype=int)
        last_lap_arr: list[Optional[float]] = [None] * n_frames
        best_lap_arr: list[Optional[float]] = [None] * n_frames
        s1_arr: list[Optional[float]] = [None] * n_frames
        s2_arr: list[Optional[float]] = [None] * n_frames
        s3_arr: list[Optional[float]] = [None] * n_frames

        # Stint lookup by lap
        stint_by_lap: dict[int, tuple[str, int]] = {}
        for st in stints_by_num[dn]:
            c_short = _COMPOUND_SHORT.get(str(st.get("compound") or "UNKNOWN").upper(), "U")
            l0 = int(st.get("lap_start") or 1)
            l1 = int(st.get("lap_end") or l0)
            base_age = int(st.get("tyre_age_at_start") or 0)
            for ln in range(l0, l1 + 1):
                stint_by_lap[ln] = (c_short, base_age + (ln - l0) + 1)

        pit_count = 0
        running_best = None
        prev_lt = None
        for lrow in laps_by_num[dn]:
            ln = int(lrow.get("lap_number") or 1)
            ls = _parse_ts(lrow.get("date_start"))
            if ls is None:
                continue
            ld = _clean_float(lrow.get("lap_duration"))
            le = ls + ld if ld else ls + 100.0
            i0 = max(0, min(n_frames, int(np.searchsorted(abs_times, ls, side="left"))))
            i1 = max(i0, min(n_frames, int(np.searchsorted(abs_times, le, side="right"))))

            comp_s, t_age = stint_by_lap.get(ln, ("U", ln))
            is_pit = ln in pit_by_num[dn] or bool(lrow.get("is_pit_out_lap"))

            for k in range(i0, i1):
                lap_num_arr[k] = ln
                comp_arr[k] = comp_s
                tyre_age_arr[k] = t_age
                if is_pit and k <= min(i1, i0 + 16):
                    in_pit_arr[k] = 1
                pits_arr[k] = pit_count
                last_lap_arr[k] = prev_lt
                best_lap_arr[k] = running_best
                s1_arr[k] = _clean_float(lrow.get("duration_sector_1"), 3)
                s2_arr[k] = _clean_float(lrow.get("duration_sector_2"), 3)
                s3_arr[k] = _clean_float(lrow.get("duration_sector_3"), 3)

            if ln in pit_by_num[dn]:
                pit_count += 1
            if ld:
                prev_lt = ld
                if running_best is None or ld < running_best:
                    running_best = ld
            for k in range(i1, n_frames):
                pits_arr[k] = pit_count
                last_lap_arr[k] = prev_lt
                best_lap_arr[k] = running_best

        # Live Position & Gaps from OpenF1 position + intervals streams
        pos_arr = [final_pos_for(dn)] * n_frames
        if pos_by_num[dn]:
            pt = np.array([p[0] for p in pos_by_num[dn]])
            pv = np.array([p[1] for p in pos_by_num[dn]])
            ip = np.clip(np.searchsorted(pt, abs_times, side="right") - 1, 0, len(pt) - 1)
            pos_arr = [int(pv[k]) for k in ip]

        gap_arr: list[Optional[float]] = [None] * n_frames
        int_arr: list[Optional[float]] = [None] * n_frames
        if int_by_num[dn]:
            it = np.array([p[0] for p in int_by_num[dn]])
            ii = np.clip(np.searchsorted(it, abs_times, side="right") - 1, 0, len(it) - 1)
            for k in range(n_frames):
                if pos_arr[k] == 1:
                    gap_arr[k] = 0.0
                    int_arr[k] = 0.0
                else:
                    gap_arr[k] = int_by_num[dn][ii[k]][1]
                    int_arr[k] = int_by_num[dn][ii[k]][2]

        # Fuel Estimator
        if is_race_like:
            burnable = max(1.0, max_fuel_kg - 2.0)
            sc_factor = np.where(np.isin(track_status_codes, [4, 5, 6, 7]), 0.38, 1.0)
            thr_factor = 0.55 + 0.45 * (np.clip(thr_arr, 0, 100) / 100.0)
            inst_w = sc_factor * thr_factor * mask.astype(float)
            w_sum = float(inst_w.sum())
            drv_laps_done = len(laps_by_num[dn])
            frac_done = min(1.0, drv_laps_done / max(1, max_race_laps))
            if w_sum > 0:
                cum_burn = np.cumsum(inst_w) / w_sum * (burnable * frac_done)
            else:
                cum_burn = np.zeros(n_frames)
            fuel_kg_arr = np.round(np.clip(max_fuel_kg - cum_burn, 1.0, max_fuel_kg), 1)
        else:
            fuel_kg_arr = np.full(n_frames, max_fuel_kg, dtype=float)
            cur_f = max_fuel_kg
            for k in range(n_frames):
                if in_pit_arr[k] == 1:
                    cur_f = max_fuel_kg
                elif mask[k]:
                    cur_f = max(2.0, cur_f - 0.025 * dt_step)
                fuel_kg_arr[k] = round(cur_f, 1)
        fuel_pct_arr = np.round((fuel_kg_arr / max_fuel_kg) * 100.0, 1)

        drivers_frames[code] = {
            "x": [round(float(x_arr[k]), 1) if mask[k] else None for k in range(n_frames)],
            "y": [round(float(y_arr[k]), 1) if mask[k] else None for k in range(n_frames)],
            "speed": [int(round(spd_arr[k])) if mask[k] else 0 for k in range(n_frames)],
            "rpm": [int(round(rpm_arr[k])) if mask[k] else 0 for k in range(n_frames)],
            "gear": [int(gear_arr[k]) if mask[k] else 0 for k in range(n_frames)],
            "throttle": [int(round(thr_arr[k])) if mask[k] else 0 for k in range(n_frames)],
            "brake": [int(round(brk_arr[k])) if mask[k] else 0 for k in range(n_frames)],
            "drs": [int(drs_arr[k]) if mask[k] else 0 for k in range(n_frames)],
            "lap": [int(lap_num_arr[k]) for k in range(n_frames)],
            "compound": comp_arr,
            "tyre_age": [int(tyre_age_arr[k]) for k in range(n_frames)],
            "in_pit": [int(in_pit_arr[k]) for k in range(n_frames)],
            "pits": [int(pits_arr[k]) for k in range(n_frames)],
            "fuel_kg": [float(fuel_kg_arr[k]) for k in range(n_frames)],
            "fuel_pct": [float(fuel_pct_arr[k]) for k in range(n_frames)],
            "last_lap": last_lap_arr,
            "best_lap": best_lap_arr,
            "s1": s1_arr,
            "s2": s2_arr,
            "s3": s3_arr,
            "pos": pos_arr,
            "gap": gap_arr,
            "interval": int_arr,
            "active": [1 if mask[k] else 0 for k in range(n_frames)],
        }

    # Build Strategy (Stints & Tyre Degradation) and Speed Traps
    stint_rows = []
    deg_curves = []
    color_by_code = {d["code"]: d["color"] for d in driver_meta}
    num_by_code = {d["code"]: int(d["number"]) for d in driver_meta}

    for drv in driver_meta:
        code = drv["code"]
        dn = num_by_code[code]
        dl = laps_by_num[dn]
        for st in stints_by_num[dn]:
            comp = str(st.get("compound") or "UNKNOWN").upper()
            l0 = int(st.get("lap_start") or 1)
            l1 = int(st.get("lap_end") or l0)
            base_age = int(st.get("tyre_age_at_start") or 0)
            pts = []
            for lrow in dl:
                ln = int(lrow.get("lap_number") or 0)
                if not (l0 <= ln <= l1):
                    continue
                lt = _clean_float(lrow.get("lap_duration"))
                if lt is None or lrow.get("is_pit_out_lap") or ln in pit_by_num[dn]:
                    continue
                fuel_at_lap = max_fuel_kg * (1.0 - (ln / max(1, max_race_laps))) if is_race_like else 10.0
                fc = round(lt - fuel_at_lap * 0.032, 3)
                pts.append({"lap": ln, "tyre_age": base_age + (ln - l0) + 1, "raw_lap": lt, "fuel_corrected": fc})

            slope = None
            if len(pts) >= 3:
                med = float(np.median([p["fuel_corrected"] for p in pts]))
                pts = [p for p in pts if p["fuel_corrected"] <= med * 1.06]
                if len(pts) >= 3:
                    xv = np.array([p["tyre_age"] for p in pts], dtype=float)
                    yv = np.array([p["fuel_corrected"] for p in pts], dtype=float)
                    if np.ptp(xv) > 0:
                        slope = round(float(np.polyfit(xv, yv, 1)[0]), 4)

            stint_rows.append(
                {
                    "code": code,
                    "color": color_by_code[code],
                    "stint": int(st.get("stint_number") or 1),
                    "compound": comp,
                    "compound_color": COMPOUND_COLORS.get(comp, "#8A94A6"),
                    "lap_start": l0,
                    "lap_end": l1,
                    "laps_count": l1 - l0 + 1,
                    "deg_slope_s_per_lap": slope,
                }
            )
            if len(pts) >= 2:
                deg_curves.append(
                    {
                        "code": code,
                        "color": color_by_code[code],
                        "stint": int(st.get("stint_number") or 1),
                        "compound": comp,
                        "compound_color": COMPOUND_COLORS.get(comp, "#8A94A6"),
                        "slope": slope,
                        "points": pts,
                    }
                )

    # Interval evolution by lap for top 10
    interval_evolution = []
    if is_race_like:
        cum_by_dn: dict[int, dict[int, float]] = {}
        for dn in drv_nums_sorted:
            t_cum = 0.0
            m_lap = {}
            for lrow in laps_by_num[dn]:
                ln = int(lrow.get("lap_number") or 0)
                ld = _clean_float(lrow.get("lap_duration"))
                if ld:
                    t_cum += ld
                    m_lap[ln] = t_cum
            cum_by_dn[dn] = m_lap
        leader_cum: dict[int, float] = {}
        for ln in range(1, max_race_laps + 1):
            vals = [cum_by_dn[dn][ln] for dn in drv_nums_sorted if ln in cum_by_dn[dn]]
            if vals:
                leader_cum[ln] = min(vals)
        for drv in driver_meta[:10]:
            dn = num_by_code[drv["code"]]
            pts = [
                {"lap": ln, "gap": round(max(0.0, t_val - leader_cum[ln]), 2)}
                for ln, t_val in sorted(cum_by_dn[dn].items())
                if ln in leader_cum
            ]
            if pts:
                interval_evolution.append({"code": drv["code"], "color": drv["color"], "points": pts})

    # Speed traps
    speed_traps = []
    for drv in driver_meta:
        dn = num_by_code[drv["code"]]
        dl = laps_by_num[dn]
        st_v = max([l["st_speed"] for l in dl if l.get("st_speed")] or [0]) or None
        i1_v = max([l["i1_speed"] for l in dl if l.get("i1_speed")] or [0]) or None
        i2_v = max([l["i2_speed"] for l in dl if l.get("i2_speed")] or [0]) or None
        speed_traps.append(
            {
                "code": drv["code"],
                "team": drv["team"],
                "color": drv["color"],
                "speed_st": st_v,
                "speed_fl": None,
                "speed_i1": i1_v,
                "speed_i2": i2_v,
            }
        )
    speed_traps.sort(key=lambda r: r["speed_st"] or r["speed_i2"] or 0, reverse=True)

    key_events = [
        {"t": ev["t"], "type": "flag", "label": {"4": "Safety Car", "5": "Red Flag", "6": "VSC"}.get(ev["status"], "Flag")}
        for ev in track_status_events
        if ev["status"] in ("4", "5", "6")
    ]

    payload = {
        "meta": {
            "year": year,
            "round": event_info.get("round"),
            "event_name": event_info.get("event_name") or s_info.get("country_name") or gp_key,
            "official_name": event_info.get("official_name") or "",
            "country": s_info.get("country_name") or event_info.get("country") or "",
            "location": s_info.get("location") or event_info.get("location") or "",
            "session_name": session_name,
            "session_date": s_info.get("date_start") or "",
            "is_race_like": is_race_like,
            "max_laps": max_race_laps,
            "dt": dt_step,
            "duration_sec": round(float(rel_times[-1]), 2),
            "max_fuel_kg": max_fuel_kg,
            "best_s1": best_s1,
            "best_s2": best_s2,
            "best_s3": best_s3,
            "best_lap": overall_best_lap,
            "source": "OpenF1",
            "openf1_session_key": skey,
        },
        "track": track_geom,
        "drivers": driver_meta,
        "timestamps": rel_times.tolist(),
        "track_status": track_status_codes.tolist(),
        "track_status_events": track_status_events,
        "weather": weather_timeline,
        "race_control": race_control,
        "key_events": key_events,
        "frames": drivers_frames,
        "strategy": {
            "stints": stint_rows,
            "degradation": deg_curves,
            "interval_evolution": interval_evolution,
        },
        "speed_traps": speed_traps,
    }

    # Also build pace summary cache
    pace_drivers = []
    for drv in driver_meta:
        dn = num_by_code[drv["code"]]
        stint_map = {}
        for st in stints_by_num[dn]:
            c_name = str(st.get("compound") or "UNKNOWN")
            l0, l1 = int(st.get("lap_start") or 1), int(st.get("lap_end") or 1)
            b_age = int(st.get("tyre_age_at_start") or 0)
            for ln in range(l0, l1 + 1):
                stint_map[ln] = (c_name, b_age + (ln - l0) + 1, int(st.get("stint_number") or 1))
        all_laps = []
        clean_times = []
        for lrow in laps_by_num[dn]:
            ln = int(lrow.get("lap_number") or 0)
            lt = _clean_float(lrow.get("lap_duration"))
            c_name, t_age, st_num = stint_map.get(ln, ("UNKNOWN", None, None))
            all_laps.append(
                {
                    "lap": ln,
                    "time": lt,
                    "compound": c_name,
                    "tyre_life": t_age,
                    "s1": _clean_float(lrow.get("duration_sector_1")),
                    "s2": _clean_float(lrow.get("duration_sector_2")),
                    "s3": _clean_float(lrow.get("duration_sector_3")),
                    "stint": st_num,
                }
            )
            if lt and not lrow.get("is_pit_out_lap") and ln not in pit_by_num[dn]:
                clean_times.append(lt)
        stats = None
        if clean_times:
            med = float(np.median(clean_times))
            tf = [t for t in clean_times if t <= med * 1.07]
            if tf:
                arr = np.array(tf)
                stats = {
                    "min": round(float(np.min(arr)), 3),
                    "q1": round(float(np.percentile(arr, 25)), 3),
                    "median": round(float(np.median(arr)), 3),
                    "q3": round(float(np.percentile(arr, 75)), 3),
                    "max": round(float(np.max(arr)), 3),
                    "mean": round(float(np.mean(arr)), 3),
                    "std": round(float(np.std(arr)), 3),
                    "count": len(tf),
                }
        pace_drivers.append({"code": drv["code"], "color": drv["color"], "stats": stats, "laps": all_laps})

    aux = {
        "session_key": skey,
        "pace_summary": {"drivers": sorted(pace_drivers, key=lambda d: d["stats"]["median"] if d["stats"] else 9999.0)},
        "laps_by_code": {drv["code"]: laps_by_num[num_by_code[drv["code"]]] for drv in driver_meta},
        "stints_by_code": {drv["code"]: stints_by_num[num_by_code[drv["code"]]] for drv in driver_meta},
        "num_by_code": num_by_code,
    }

    _MEM_REPLAY[cache_key] = payload
    _MEM_AUX[cache_key] = aux
    try:
        replay_cache_file.write_bytes(gzip.compress(json.dumps(payload).encode("utf-8")))
        aux_cache_file.write_bytes(gzip.compress(json.dumps(aux).encode("utf-8")))
    except Exception:
        pass
    return payload


def get_openf1_aux(year: int, gp_key: str, session_type: str) -> Optional[dict[str, Any]]:
    return _MEM_AUX.get((year, gp_key, session_type.strip().lower()))


async def compute_openf1_alpha_beta_delta(
    year: int,
    gp_key: str,
    session_type: str,
    driver_a: str,
    driver_b: str,
    lap_a: str = "fastest",
    lap_b: str = "fastest",
) -> dict[str, Any]:
    aux = get_openf1_aux(year, gp_key, session_type)
    if not aux:
        raise ValueError("OpenF1 auxiliary lap data not loaded yet; load session replay first.")
    skey = int(aux["session_key"])
    num_map = aux["num_by_code"]
    laps_map = aux["laps_by_code"]
    stints_map = aux["stints_by_code"]

    def pick_lap(code: str, spec: str) -> tuple[dict[str, Any], str]:
        dl = [l for l in laps_map.get(code, []) if l.get("lap_duration") and _parse_ts(l.get("date_start"))]
        if not dl:
            raise ValueError(f"No timed laps for {code}")
        if str(spec).lower() == "fastest":
            chosen = min(dl, key=lambda l: float(l["lap_duration"]))
        else:
            ln = int(spec)
            matches = [l for l in dl if int(l.get("lap_number") or 0) == ln]
            if not matches:
                raise ValueError(f"Lap {ln} not found for {code}")
            chosen = matches[0]
        comp = "UNKNOWN"
        ln = int(chosen.get("lap_number") or 0)
        for st in stints_map.get(code, []):
            if int(st.get("lap_start") or 0) <= ln <= int(st.get("lap_end") or 999):
                comp = str(st.get("compound") or "UNKNOWN")
                break
        return chosen, comp

    la, comp_a = pick_lap(driver_a, lap_a)
    lb, comp_b = pick_lap(driver_b, lap_b)

    async with httpx.AsyncClient(timeout=25.0) as client:
        sem = asyncio.Semaphore(2)
        (loc_a, car_a), (loc_b, car_b) = await asyncio.gather(
            _fetch_driver_telemetry_cached(client, sem, skey, int(num_map[driver_a])),
            _fetch_driver_telemetry_cached(client, sem, skey, int(num_map[driver_b])),
        )

    def build_lap_physics(lap_row: dict[str, Any], loc_rows: list[dict[str, Any]], car_rows: list[dict[str, Any]]) -> dict[str, np.ndarray]:
        t_start = _parse_ts(lap_row["date_start"])
        dur = float(lap_row["lap_duration"])
        t_end = t_start + dur

        # Filter location & car data in lap window (+2s margin)
        lp = [
            (_parse_ts(r["date"]) - t_start, float(r["x"]), float(r["y"]))
            for r in loc_rows
            if _parse_ts(r.get("date")) is not None and (t_start - 2.0) <= _parse_ts(r["date"]) <= (t_end + 2.0)
        ]
        cp = [
            (
                _parse_ts(r["date"]) - t_start,
                float(r.get("speed") or 0),
                float(r.get("rpm") or 0),
                float(r.get("n_gear") or 0),
                float(r.get("throttle") or 0),
                float(r.get("brake") or 0),
            )
            for r in car_rows
            if _parse_ts(r.get("date")) is not None and (t_start - 2.0) <= _parse_ts(r["date"]) <= (t_end + 2.0)
        ]
        if len(lp) < 10 or len(cp) < 10:
            raise ValueError("Insufficient telemetry points for selected lap")

        t_grid = np.linspace(0.0, dur, 360)
        lt = np.array([p[0] for p in lp])
        x = np.interp(t_grid, lt, np.array([p[1] for p in lp]))
        y = np.interp(t_grid, lt, np.array([p[2] for p in lp]))

        ct = np.array([p[0] for p in cp])
        speed = np.interp(t_grid, ct, np.array([p[1] for p in cp]))
        rpm = np.interp(t_grid, ct, np.array([p[2] for p in cp]))
        gear = np.interp(t_grid, ct, np.array([p[3] for p in cp]))
        thr = np.interp(t_grid, ct, np.array([p[4] for p in cp]))
        brk = np.interp(t_grid, ct, np.array([p[5] for p in cp]))

        # Cumulative distance from speed integration (exact meters!)
        vs = speed / 3.6
        dt = np.gradient(t_grid)
        dist = np.concatenate([[0.0], np.cumsum((vs[:-1] + vs[1:]) * 0.5 * (t_grid[1:] - t_grid[:-1]))])

        # Smooth X/Y (OpenF1 X/Y are decimeters -> / 10 for meters)
        xm = x / 10.0
        ym = y / 10.0
        win = 7
        kern = np.ones(win) / win
        xs = np.convolve(np.pad(xm, win // 2, mode="edge"), kern, mode="valid")[: len(xm)]
        ys = np.convolve(np.pad(ym, win // 2, mode="edge"), kern, mode="valid")[: len(ym)]
        v_sm = np.convolve(np.pad(vs, 2, mode="edge"), np.ones(5) / 5.0, mode="valid")[: len(vs)]

        dx = np.gradient(xs, t_grid)
        dy = np.gradient(ys, t_grid)
        ddx = np.gradient(dx, t_grid)
        ddy = np.gradient(dy, t_grid)
        denom = np.power(dx * dx + dy * dy, 1.5)
        denom = np.where(denom < 1e-5, 1e-5, denom)
        kappa = np.nan_to_num(np.clip((dx * ddy - dy * ddx) / denom, -0.06, 0.06), nan=0.0)

        lat_g = np.nan_to_num(np.clip((v_sm * v_sm * kappa) / 9.81, -6.5, 6.5), nan=0.0)
        alpha_deg = np.nan_to_num(np.degrees(np.arctan(v_sm * kappa * 0.14)), nan=0.0)
        long_g = np.nan_to_num(np.clip(np.gradient(v_sm, t_grid) / 9.81, -6.5, 6.5), nan=0.0)
        beta_deg = np.nan_to_num(np.degrees(np.arctan2(long_g, np.abs(lat_g) + 0.15)), nan=0.0)

        return {
            "t": t_grid,
            "dist": dist,
            "speed": speed,
            "rpm": rpm,
            "gear": gear,
            "thr": thr,
            "brk": brk,
            "x": x,
            "y": y,
            "lat_g": lat_g,
            "long_g": long_g,
            "alpha": alpha_deg,
            "beta": beta_deg,
        }

    pa = build_lap_physics(la, loc_a, car_a)
    pb = build_lap_physics(lb, loc_b, car_b)

    max_dist = min(float(pa["dist"][-1]), float(pb["dist"][-1]))
    n_pts = 360
    grid_d = np.linspace(0.0, max_dist, n_pts)

    ia = {k: np.interp(grid_d, pa["dist"], v) for k, v in pa.items() if k != "dist"}
    ib = {k: np.interp(grid_d, pb["dist"], v) for k, v in pb.items() if k != "dist"}

    delta_t = ib["t"] - ia["t"]
    delta_v = ia["speed"] - ib["speed"]

    n_sectors = 18
    sec_bounds = np.linspace(0, n_pts - 1, n_sectors + 1, dtype=int)
    mini_sectors = []
    for s_idx in range(n_sectors):
        i0, i1 = int(sec_bounds[s_idx]), int(sec_bounds[s_idx + 1])
        dt_a = float(ia["t"][i1] - ia["t"][i0])
        dt_b = float(ib["t"][i1] - ib["t"][i0])
        mini_sectors.append(
            {
                "sector": s_idx + 1,
                "winner": driver_a if dt_a <= dt_b else driver_b,
                "x": [round(float(v), 1) for v in ia["x"][i0 : i1 + 1]],
                "y": [round(float(v), 1) for v in ia["y"][i0 : i1 + 1]],
                "dt_diff": round(dt_b - dt_a, 3),
            }
        )

    def rlist(arr: np.ndarray, digits: int = 2) -> list[float]:
        return [round(float(v), digits) for v in arr]

    return {
        "driver_a": {
            "code": driver_a,
            "lap_number": int(la["lap_number"]),
            "lap_time": _clean_float(la["lap_duration"], 3),
            "compound": comp_a,
        },
        "driver_b": {
            "code": driver_b,
            "lap_number": int(lb["lap_number"]),
            "lap_time": _clean_float(lb["lap_duration"], 3),
            "compound": comp_b,
        },
        "distance": rlist(grid_d, 1),
        "delta_time": rlist(delta_t, 3),
        "delta_speed": rlist(delta_v, 1),
        "a": {
            "speed": rlist(ia["speed"], 1),
            "throttle": rlist(ia["thr"], 1),
            "brake": rlist(ia["brk"], 1),
            "rpm": rlist(ia["rpm"], 0),
            "gear": rlist(np.round(ia["gear"]), 0),
            "alpha": rlist(ia["alpha"], 2),
            "beta": rlist(ia["beta"], 2),
            "lat_g": rlist(ia["lat_g"], 2),
            "long_g": rlist(ia["long_g"], 2),
        },
        "b": {
            "speed": rlist(ib["speed"], 1),
            "throttle": rlist(ib["thr"], 1),
            "brake": rlist(ib["brk"], 1),
            "rpm": rlist(ib["rpm"], 0),
            "gear": rlist(np.round(ib["gear"]), 0),
            "alpha": rlist(ib["alpha"], 2),
            "beta": rlist(ib["beta"], 2),
            "lat_g": rlist(ib["lat_g"], 2),
            "long_g": rlist(ib["long_g"], 2),
        },
        "mini_sectors": mini_sectors,
    }

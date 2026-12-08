"""FastF1 data extraction, replay synthesis, and Alpha/Beta/Delta telemetry analytics."""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timezone
from typing import Any, Optional

import fastf1
import numpy as np
import pandas as pd

from backend.config import (
    CACHE_DIR,
    COMPOUND_COLORS,
    TEAM_COLORS_FALLBACK,
    get_engine_supplier,
    get_max_fuel_kg,
)

# Enable FastF1 disk cache
fastf1.Cache.configure(cache_dir=str(CACHE_DIR))

# In-memory cache of loaded FastF1 sessions and compiled replay payloads
_SESSION_CACHE: dict[tuple[int, str, str], Any] = {}
_REPLAY_CACHE: dict[tuple[int, str, str], dict[str, Any]] = {}
_SCHEDULE_CACHE: dict[int, list[dict[str, Any]]] = {}
_LOAD_LOCKS: dict[tuple[int, str, str], asyncio.Lock] = {}

_COMPOUND_SHORT = {
    "SOFT": "S",
    "MEDIUM": "M",
    "HARD": "H",
    "INTERMEDIATE": "I",
    "WET": "W",
    "UNKNOWN": "U",
    "TEST_UNKNOWN": "U",
}


def _clean_float(val: Any, digits: int = 3) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


def _td_to_sec(td: Any) -> Optional[float]:
    if td is None or pd.isna(td):
        return None
    try:
        return round(float(pd.Timedelta(td).total_seconds()), 3)
    except Exception:
        return None


def _resolve_team_color(raw_color: Any, team_name: str) -> str:
    if raw_color and str(raw_color).strip() and str(raw_color).lower() != "nan":
        c = str(raw_color).strip()
        if not c.startswith("#"):
            c = f"#{c}"
        if len(c) in (4, 7):
            return c
    for key, hex_col in TEAM_COLORS_FALLBACK.items():
        if key.lower() in (team_name or "").lower():
            return hex_col
    return "#38BDF8"


def get_schedule(year: int) -> list[dict[str, Any]]:
    """Return the official F1 calendar for a given year."""
    if year in _SCHEDULE_CACHE:
        return _SCHEDULE_CACHE[year]

    sched = fastf1.get_event_schedule(year, include_testing=False)
    events: list[dict[str, Any]] = []
    for _, row in sched.iterrows():
        sessions = []
        for idx in range(1, 6):
            sname = row.get(f"Session{idx}")
            sdate = row.get(f"Session{idx}DateUtc") or row.get(f"Session{idx}Date")
            if pd.notna(sname) and str(sname).strip():
                sessions.append(
                    {
                        "name": str(sname).strip(),
                        "date": sdate.isoformat() if pd.notna(sdate) and hasattr(sdate, "isoformat") else str(sdate or ""),
                    }
                )
        ev_date = row.get("EventDate")
        events.append(
            {
                "round": int(row.get("RoundNumber", 0)),
                "country": str(row.get("Country", "")),
                "location": str(row.get("Location", "")),
                "event_name": str(row.get("EventName", "")),
                "official_name": str(row.get("OfficialEventName", "")),
                "event_date": ev_date.strftime("%Y-%m-%d") if pd.notna(ev_date) and hasattr(ev_date, "strftime") else str(ev_date or ""),
                "event_format": str(row.get("EventFormat", "")),
                "f1_api_support": bool(row.get("F1ApiSupport", True)),
                "sessions": sessions,
            }
        )
    _SCHEDULE_CACHE[year] = events
    return events


def find_races_by_date(date_str: str) -> dict[str, Any]:
    """Find races matching a date or closest Grand Prix weekend to that date."""
    target = datetime.strptime(date_str, "%Y-%m-%d").date()
    candidates = []
    for yr in sorted({target.year - 1, target.year, target.year + 1}):
        if yr < 1950 or yr > 2030:
            continue
        try:
            events = get_schedule(yr)
        except Exception:
            continue
        for ev in events:
            if not ev["event_date"]:
                continue
            try:
                ev_dt = datetime.strptime(ev["event_date"][:10], "%Y-%m-%d").date()
            except ValueError:
                continue
            diff_days = abs((ev_dt - target).days)
            # Check session dates too
            session_match = any(
                s["date"][:10] == date_str for s in ev.get("sessions", []) if s.get("date")
            )
            if session_match or diff_days <= 14:
                candidates.append({**ev, "year": yr, "days_diff": 0 if session_match else diff_days, "exact_match": session_match or diff_days == 0})
    candidates.sort(key=lambda x: (x["days_diff"], x["round"]))
    return {"query_date": date_str, "matches": candidates[:12]}


def _normalize_gp_key(gp: str) -> str:
    return str(gp).strip()


def _load_fastf1_session_sync(year: int, gp: str, session_type: str):
    key = (year, _normalize_gp_key(gp), session_type.strip())
    if key in _SESSION_CACHE:
        return _SESSION_CACHE[key]

    gp_arg: Any = int(gp) if str(gp).isdigit() else gp
    session = fastf1.get_session(year, gp_arg, session_type)
    session.load(laps=True, telemetry=True, weather=True, messages=True)
    _SESSION_CACHE[key] = session
    return session


async def load_session_async(year: int, gp: str, session_type: str):
    return await asyncio.to_thread(_load_fastf1_session_sync, year, gp, session_type)


def _extract_track_geometry(session) -> dict[str, Any]:
    """Extract circuit centerline, corners, start/finish, and rotation."""
    laps = session.laps
    ref_lap = None
    if laps is not None and not laps.empty:
        try:
            ref_lap = laps.pick_fastest()
        except Exception:
            ref_lap = None

    points_x: list[float] = []
    points_y: list[float] = []
    drs_segments: list[list[int]] = []
    track_length = 5000.0

    if ref_lap is not None and len(ref_lap) > 0:
        try:
            tel = ref_lap.get_telemetry()
            if tel is not None and not tel.empty:
                # Downsample centerline to ~320 points for fast crisp rendering
                step = max(1, len(tel) // 320)
                sub = tel.iloc[::step]
                points_x = [round(float(v), 1) for v in sub["X"].fillna(0.0)]
                points_y = [round(float(v), 1) for v in sub["Y"].fillna(0.0)]
                if "Distance" in tel.columns and len(tel["Distance"]) > 0:
                    d_max = float(tel["Distance"].max())
                    if d_max > 500:
                        track_length = d_max
                if "DRS" in sub.columns:
                    drs_vals = sub["DRS"].fillna(0).astype(int).tolist()
                    in_seg = False
                    seg_start = 0
                    for idx, dv in enumerate(drs_vals):
                        active = dv in (10, 12, 14)
                        if active and not in_seg:
                            in_seg = True
                            seg_start = idx
                        elif not active and in_seg:
                            in_seg = False
                            if idx - seg_start >= 3:
                                drs_segments.append([seg_start, idx - 1])
                    if in_seg and len(drs_vals) - seg_start >= 3:
                        drs_segments.append([seg_start, len(drs_vals) - 1])
        except Exception:
            pass

    corners = []
    rotation = 0.0
    try:
        cinfo = session.get_circuit_info()
        if cinfo is not None:
            rotation = float(getattr(cinfo, "rotation", 0.0) or 0.0)
            if cinfo.corners is not None and not cinfo.corners.empty:
                for _, c in cinfo.corners.iterrows():
                    corners.append(
                        {
                            "number": f"{int(c['Number'])}{str(c.get('Letter', '') or '').strip()}",
                            "x": _clean_float(c["X"], 1),
                            "y": _clean_float(c["Y"], 1),
                            "angle": _clean_float(c.get("Angle"), 1),
                        }
                    )
    except Exception:
        pass

    return {
        "x": points_x,
        "y": points_y,
        "corners": corners,
        "drs_segments": drs_segments,
        "rotation": rotation,
        "track_length_m": round(track_length, 1),
    }


def _build_replay_payload_sync(year: int, gp: str, session_type: str) -> dict[str, Any]:
    """Compile a full FastF1 session into a compact, time-indexed replay & pit-wall bundle."""
    cache_key = (year, _normalize_gp_key(gp), session_type.strip())
    if cache_key in _REPLAY_CACHE:
        return _REPLAY_CACHE[cache_key]

    session = _load_fastf1_session_sync(year, gp, session_type)
    event = session.event
    session_name = str(session.name)
    laps = session.laps
    results = session.results

    track_geom = _extract_track_geometry(session)
    track_length = track_geom["track_length_m"]

    # Determine session timeline bounds from laps / telemetry
    all_t_min: list[float] = []
    all_t_max: list[float] = []

    driver_meta: list[dict[str, Any]] = []
    driver_codes: list[str] = []

    if results is not None and not results.empty:
        for _, r in results.iterrows():
            code = str(r.get("Abbreviation") or r.get("DriverNumber") or "").strip()
            if not code:
                continue
            team = str(r.get("TeamName") or "")
            color = _resolve_team_color(r.get("TeamColor"), team)
            driver_codes.append(code)
            driver_meta.append(
                {
                    "code": code,
                    "number": str(r.get("DriverNumber") or ""),
                    "name": str(r.get("FullName") or r.get("BroadcastName") or code),
                    "team": team,
                    "color": color,
                    "engine": get_engine_supplier(team, year),
                    "grid": int(r["GridPosition"]) if pd.notna(r.get("GridPosition")) and float(r["GridPosition"]) > 0 else None,
                    "final_pos": int(r["Position"]) if pd.notna(r.get("Position")) and float(r["Position"]) > 0 else None,
                    "points": float(r.get("Points", 0) or 0),
                    "status": str(r.get("Status") or ""),
                    "time": _td_to_sec(r.get("Time")),
                    "q1": _td_to_sec(r.get("Q1")),
                    "q2": _td_to_sec(r.get("Q2")),
                    "q3": _td_to_sec(r.get("Q3")),
                }
            )
    elif laps is not None and not laps.empty:
        for code in laps["Driver"].dropna().unique():
            code = str(code)
            dl = laps.pick_drivers(code)
            team = str(dl["Team"].iloc[0]) if "Team" in dl.columns and not dl.empty else ""
            driver_codes.append(code)
            driver_meta.append(
                {
                    "code": code,
                    "number": str(dl["DriverNumber"].iloc[0]) if not dl.empty else "",
                    "name": code,
                    "team": team,
                    "color": _resolve_team_color(None, team),
                    "engine": get_engine_supplier(team, year),
                    "grid": None,
                    "final_pos": None,
                    "points": 0.0,
                    "status": "",
                }
            )

    # Extract per-driver raw telemetry & lap data
    raw_driver_tel: dict[str, pd.DataFrame] = {}
    raw_driver_laps: dict[str, pd.DataFrame] = {}

    if laps is not None and not laps.empty:
        for code in driver_codes:
            try:
                dl = laps.pick_drivers(code).sort_values("LapNumber")
                if dl.empty:
                    continue
                raw_driver_laps[code] = dl
                tel = dl.get_telemetry()
                if tel is not None and not tel.empty and "SessionTime" in tel.columns:
                    tel = tel.copy()
                    tel["_sec"] = tel["SessionTime"].dt.total_seconds()
                    tel = tel.dropna(subset=["_sec"]).sort_values("_sec")
                    if not tel.empty:
                        raw_driver_tel[code] = tel
                        all_t_min.append(float(tel["_sec"].iloc[0]))
                        all_t_max.append(float(tel["_sec"].iloc[-1]))
            except Exception:
                continue

    # Anchor t0 to lights out / first lap start if available
    t0 = min(all_t_min) if all_t_min else 0.0
    if laps is not None and not laps.empty and "LapStartTime" in laps.columns:
        lap1 = laps[laps["LapNumber"] == 1]["LapStartTime"].dropna()
        if not lap1.empty:
            t0_candidate = float(lap1.dt.total_seconds().min())
            if all_t_max and t0_candidate < max(all_t_max):
                t0 = max(t0, t0_candidate - 5.0)

    t_end = max(all_t_max) if all_t_max else t0 + 60.0
    duration_sec = max(10.0, t_end - t0)

    # Choose sampling dt: 0.5s for shorter sessions (<45 min), 1.0s for full races
    dt_step = 0.5 if duration_sec <= 2700 else 1.0
    n_frames = int(math.floor(duration_sec / dt_step)) + 1
    rel_times = np.round(np.arange(n_frames) * dt_step, 2)
    abs_times = rel_times + t0

    # Track status timeline aligned to frames (1=Green, 2=Yellow, 4=SC, 5=Red, 6=VSC, 7=VSC Ending)
    track_status_codes = np.ones(n_frames, dtype=int)
    track_status_events: list[dict[str, Any]] = []
    if session.track_status is not None and not session.track_status.empty:
        ts_df = session.track_status.sort_values("Time")
        for _, row in ts_df.iterrows():
            sec = _td_to_sec(row.get("Time"))
            if sec is None:
                continue
            rel = round(sec - t0, 2)
            st_code = int(str(row.get("Status") or "1")[0]) if str(row.get("Status") or "1")[0].isdigit() else 1
            track_status_events.append(
                {"t": rel, "status": str(st_code), "message": str(row.get("Message") or "")}
            )
            idx_start = int(np.searchsorted(rel_times, rel, side="left"))
            if idx_start < n_frames:
                track_status_codes[idx_start:] = st_code

    # Weather timeline
    weather_timeline: list[dict[str, Any]] = []
    if session.weather_data is not None and not session.weather_data.empty:
        for _, w in session.weather_data.iterrows():
            sec = _td_to_sec(w.get("Time"))
            if sec is None:
                continue
            weather_timeline.append(
                {
                    "t": round(sec - t0, 1),
                    "air_temp": _clean_float(w.get("AirTemp"), 1),
                    "track_temp": _clean_float(w.get("TrackTemp"), 1),
                    "humidity": _clean_float(w.get("Humidity"), 1),
                    "pressure": _clean_float(w.get("Pressure"), 1),
                    "wind_speed": _clean_float(w.get("WindSpeed"), 1),
                    "wind_dir": int(w["WindDirection"]) if pd.notna(w.get("WindDirection")) else 0,
                    "rainfall": bool(w.get("Rainfall", False)),
                }
            )

    # Race Control Messages
    race_control: list[dict[str, Any]] = []
    if session.race_control_messages is not None and not session.race_control_messages.empty:
        for _, m in session.race_control_messages.iterrows():
            msg_time = m.get("Time")
            t_rel = None
            if pd.notna(msg_time) and session.t0_date is not None:
                try:
                    t_rel = round((pd.Timestamp(msg_time) - pd.Timestamp(session.t0_date)).total_seconds() - t0, 1)
                except Exception:
                    t_rel = None
            race_control.append(
                {
                    "t": t_rel,
                    "utc": msg_time.isoformat() if pd.notna(msg_time) and hasattr(msg_time, "isoformat") else str(msg_time or ""),
                    "category": str(m.get("Category") or ""),
                    "message": str(m.get("Message") or ""),
                    "flag": str(m.get("Flag") or "") if pd.notna(m.get("Flag")) else "",
                    "scope": str(m.get("Scope") or "") if pd.notna(m.get("Scope")) else "",
                    "driver_number": str(m.get("RacingNumber") or "") if pd.notna(m.get("RacingNumber")) else "",
                    "lap": int(m["Lap"]) if pd.notna(m.get("Lap")) else None,
                }
            )

    # Interpolate each driver onto abs_times & build total_distance matrix for live gaps/order
    max_race_laps = int(laps["LapNumber"].max()) if laps is not None and not laps.empty else 1
    max_fuel_kg = get_max_fuel_kg(year, session_name)
    is_race_like = "race" in session_name.lower() or "sprint" in session_name.lower()

    total_dist_matrix = np.full((len(driver_codes), n_frames), -1.0, dtype=float)
    active_matrix = np.zeros((len(driver_codes), n_frames), dtype=bool)

    drivers_frames: dict[str, dict[str, list[Any]]] = {}

    # Compute session overall best sectors for color coding
    best_s1 = _td_to_sec(laps["Sector1Time"].min()) if laps is not None and not laps.empty else None
    best_s2 = _td_to_sec(laps["Sector2Time"].min()) if laps is not None and not laps.empty else None
    best_s3 = _td_to_sec(laps["Sector3Time"].min()) if laps is not None and not laps.empty else None
    overall_best_lap = _td_to_sec(laps["LapTime"].min()) if laps is not None and not laps.empty else None

    for d_idx, code in enumerate(driver_codes):
        tel = raw_driver_tel.get(code)
        dl = raw_driver_laps.get(code)

        if tel is None or tel.empty:
            drivers_frames[code] = {
                "x": [None] * n_frames,
                "y": [None] * n_frames,
                "speed": [0] * n_frames,
                "rpm": [0] * n_frames,
                "gear": [0] * n_frames,
                "throttle": [0] * n_frames,
                "brake": [0] * n_frames,
                "drs": [0] * n_frames,
                "lap": [0] * n_frames,
                "compound": ["U"] * n_frames,
                "tyre_age": [0] * n_frames,
                "in_pit": [0] * n_frames,
                "pits": [0] * n_frames,
                "fuel_kg": [max_fuel_kg] * n_frames,
                "fuel_pct": [100.0] * n_frames,
                "last_lap": [None] * n_frames,
                "best_lap": [None] * n_frames,
                "s1": [None] * n_frames,
                "s2": [None] * n_frames,
                "s3": [None] * n_frames,
                "pos": [d_idx + 1] * n_frames,
                "gap": [None] * n_frames,
                "interval": [None] * n_frames,
                "active": [0] * n_frames,
            }
            continue

        t_src = tel["_sec"].to_numpy(dtype=float)
        t_first, t_last = t_src[0], t_src[-1]
        mask = (abs_times >= t_first - 1.0) & (abs_times <= t_last + 1.0)
        active_matrix[d_idx] = mask

        x_arr = np.interp(abs_times, t_src, tel["X"].ffill().bfill().fillna(0.0).to_numpy(dtype=float))
        y_arr = np.interp(abs_times, t_src, tel["Y"].ffill().bfill().fillna(0.0).to_numpy(dtype=float))
        spd_arr = np.interp(abs_times, t_src, tel["Speed"].fillna(0.0).to_numpy(dtype=float))
        rpm_arr = np.interp(abs_times, t_src, tel["RPM"].fillna(0.0).to_numpy(dtype=float))
        thr_arr = np.interp(abs_times, t_src, tel["Throttle"].fillna(0.0).to_numpy(dtype=float))

        # Stepwise nearest for discrete channels (gear, brake, drs)
        idx_nearest = np.clip(np.searchsorted(t_src, abs_times, side="right") - 1, 0, len(t_src) - 1)
        gear_arr = tel["nGear"].fillna(0).to_numpy(dtype=int)[idx_nearest]
        brk_raw = tel["Brake"].fillna(0).to_numpy()
        brk_arr = (brk_raw.astype(float) * (100.0 if brk_raw.dtype == bool or brk_raw.max() <= 1.0 else 1.0))[idx_nearest]
        drs_arr = tel["DRS"].fillna(0).to_numpy(dtype=int)[idx_nearest]

        # Distance within current lap
        dist_src = tel["Distance"].ffill().fillna(0.0).to_numpy(dtype=float) if "Distance" in tel.columns else np.zeros(len(t_src))
        lap_dist_arr = np.interp(abs_times, t_src, dist_src)

        # Map lap attributes onto frames using LapStartTime / Time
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

        if dl is not None and not dl.empty:
            pit_count = 0
            running_best: Optional[float] = None
            prev_lap_time: Optional[float] = None
            for _, lrow in dl.iterrows():
                l_num = int(lrow.get("LapNumber") or 1)
                l_start = _td_to_sec(lrow.get("LapStartTime"))
                l_end = _td_to_sec(lrow.get("Time"))
                if l_start is None and l_end is not None:
                    lt = _td_to_sec(lrow.get("LapTime")) or 90.0
                    l_start = l_end - lt
                if l_start is None:
                    continue
                if l_end is None:
                    l_end = l_start + 120.0

                i0 = int(np.searchsorted(abs_times, l_start, side="left"))
                i1 = int(np.searchsorted(abs_times, l_end, side="right"))
                i0 = max(0, min(n_frames, i0))
                i1 = max(i0, min(n_frames, i1))

                comp = _COMPOUND_SHORT.get(str(lrow.get("Compound") or "UNKNOWN").upper(), "U")
                t_age = int(lrow["TyreLife"]) if pd.notna(lrow.get("TyreLife")) else 0
                has_pit_in = pd.notna(lrow.get("PitInTime"))
                has_pit_out = pd.notna(lrow.get("PitOutTime"))

                for k in range(i0, i1):
                    lap_num_arr[k] = l_num
                    comp_arr[k] = comp
                    tyre_age_arr[k] = t_age
                    if has_pit_in and k >= max(i0, i1 - 18):
                        in_pit_arr[k] = 1
                    if has_pit_out and k <= min(i1, i0 + 18):
                        in_pit_arr[k] = 1
                    pits_arr[k] = pit_count
                    last_lap_arr[k] = prev_lap_time
                    best_lap_arr[k] = running_best
                    s1_arr[k] = _td_to_sec(lrow.get("Sector1Time"))
                    s2_arr[k] = _td_to_sec(lrow.get("Sector2Time"))
                    s3_arr[k] = _td_to_sec(lrow.get("Sector3Time"))

                if has_pit_in:
                    pit_count += 1
                lt_sec = _td_to_sec(lrow.get("LapTime"))
                if lt_sec is not None:
                    prev_lap_time = lt_sec
                    if running_best is None or lt_sec < running_best:
                        running_best = lt_sec

                # Carry forward completed lap stats from i1 onward until next lap
                if i1 < n_frames:
                    for k in range(i1, n_frames):
                        pits_arr[k] = pit_count
                        last_lap_arr[k] = prev_lap_time
                        best_lap_arr[k] = running_best

        # Cumulative distance for accurate mid-lap live positions & time gaps
        # Guard against telemetry Distance jumps at start/finish
        clipped_lap_dist = np.clip(lap_dist_arr, 0.0, track_length * 1.02)
        total_dist = (lap_num_arr - 1) * track_length + clipped_lap_dist
        # Ensure monotonicity while active so gap interpolation is smooth
        for k in range(1, n_frames):
            if active_matrix[d_idx, k] and total_dist[k] < total_dist[k - 1]:
                if total_dist[k - 1] - total_dist[k] < track_length * 0.4:
                    total_dist[k] = total_dist[k - 1]
        total_dist[~mask] = -1.0
        total_dist_matrix[d_idx] = total_dist

        # Estimated Fuel Remaining (kg & %)
        if is_race_like:
            # Estimate target burn such that finishing max_race_laps leaves ~2.0 kg
            burnable = max(1.0, max_fuel_kg - 2.0)
            sc_factor = np.where(np.isin(track_status_codes, [4, 5, 6, 7]), 0.38, 1.0)
            thr_factor = 0.55 + 0.45 * (np.clip(thr_arr, 0, 100) / 100.0)
            inst_weight = sc_factor * thr_factor * mask.astype(float)
            weight_sum = float(inst_weight.sum())
            driver_laps_done = int(dl["LapNumber"].max()) if dl is not None and not dl.empty else max_race_laps
            frac_race_done = min(1.0, driver_laps_done / max(1, max_race_laps))
            total_driver_burn = burnable * frac_race_done
            if weight_sum > 0:
                cum_burn = np.cumsum(inst_weight) / weight_sum * total_driver_burn
            else:
                cum_burn = np.zeros(n_frames)
            fuel_kg_arr = np.round(np.clip(max_fuel_kg - cum_burn, 1.0, max_fuel_kg), 1)
        else:
            # Qualifying / Practice short-run fuel load model (resets on pit out)
            fuel_kg_arr = np.full(n_frames, max_fuel_kg, dtype=float)
            cur_f = max_fuel_kg
            for k in range(n_frames):
                if in_pit_arr[k] == 1:
                    cur_f = max_fuel_kg
                elif active_matrix[d_idx, k]:
                    cur_f = max(2.0, cur_f - (0.025 * dt_step))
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
            "pos": [d_idx + 1] * n_frames,
            "gap": [None] * n_frames,
            "interval": [None] * n_frames,
            "active": [1 if mask[k] else 0 for k in range(n_frames)],
        }

    # Compute live race standings, gap to leader, and interval to car ahead per frame
    if is_race_like and len(driver_codes) > 0:
        for k in range(n_frames):
            # Sort by active total distance (retired cars drop behind ordered by max dist achieved)
            scores = []
            for d_idx, code in enumerate(driver_codes):
                if active_matrix[d_idx, k]:
                    scores.append((1, float(total_dist_matrix[d_idx, k]), d_idx))
                else:
                    # Retired or not started yet: use last known max dist
                    prev_max = float(np.max(total_dist_matrix[d_idx, : k + 1])) if k > 0 else -1.0
                    scores.append((0 if prev_max > 0 else -1, prev_max, d_idx))
            scores.sort(key=lambda item: (item[0], item[1]), reverse=True)

            leader_idx = scores[0][2]
            leader_dists = total_dist_matrix[leader_idx]
            leader_valid = active_matrix[leader_idx]

            for rank, (is_act, dist_val, d_idx) in enumerate(scores):
                code = driver_codes[d_idx]
                drivers_frames[code]["pos"][k] = rank + 1
                if rank == 0:
                    drivers_frames[code]["gap"][k] = 0.0
                    drivers_frames[code]["interval"][k] = 0.0
                    continue
                if is_act != 1 or dist_val <= 0:
                    drivers_frames[code]["gap"][k] = None
                    drivers_frames[code]["interval"][k] = None
                    continue

                # Time gap to leader: when was leader at dist_val?
                if leader_valid.any():
                    valid_d = leader_dists[leader_valid]
                    valid_t = rel_times[leader_valid]
                    if len(valid_d) >= 2 and dist_val <= valid_d[-1]:
                        t_leader_at_d = float(np.interp(dist_val, valid_d, valid_t))
                        drivers_frames[code]["gap"][k] = round(max(0.0, float(rel_times[k]) - t_leader_at_d), 3)

                # Interval to car directly ahead
                ahead_act, _, ahead_idx = scores[rank - 1]
                if ahead_act == 1 and active_matrix[ahead_idx].any():
                    ad = total_dist_matrix[ahead_idx][active_matrix[ahead_idx]]
                    at = rel_times[active_matrix[ahead_idx]]
                    if len(ad) >= 2 and dist_val <= ad[-1]:
                        t_ahead_at_d = float(np.interp(dist_val, ad, at))
                        drivers_frames[code]["interval"][k] = round(max(0.0, float(rel_times[k]) - t_ahead_at_d), 3)
    else:
        # Qualifying / Practice: sort by best_lap ascending
        for k in range(n_frames):
            q_scores = []
            for d_idx, code in enumerate(driver_codes):
                bl = drivers_frames[code]["best_lap"][k]
                q_scores.append((0 if bl is not None else 1, bl if bl is not None else 99999.0, d_idx))
            q_scores.sort()
            best_overall = q_scores[0][1] if q_scores and q_scores[0][0] == 0 else None
            for rank, (has_no_lap, bl, d_idx) in enumerate(q_scores):
                code = driver_codes[d_idx]
                drivers_frames[code]["pos"][k] = rank + 1
                if has_no_lap == 0 and best_overall is not None:
                    drivers_frames[code]["gap"][k] = round(bl - best_overall, 3)
                    if rank > 0 and q_scores[rank - 1][0] == 0:
                        drivers_frames[code]["interval"][k] = round(bl - q_scores[rank - 1][1], 3)

    # Build key event markers on timeline (Safety Car, VSC, Red Flag, Fastest Lap)
    key_events: list[dict[str, Any]] = []
    for ts_ev in track_status_events:
        if ts_ev["status"] in ("4", "5", "6"):
            label = {"4": "Safety Car", "5": "Red Flag", "6": "Virtual Safety Car"}.get(ts_ev["status"], "Flag")
            key_events.append({"t": ts_ev["t"], "type": "flag", "label": label})

    # Stint & Strategy summary + Speed Trap leaderboard
    stints_summary = _compute_tyre_and_strategy(session, driver_meta, max_fuel_kg, is_race_like)
    speed_traps = _compute_speed_traps(laps, driver_meta)

    sess_date = getattr(session, "date", None)
    payload = {
        "meta": {
            "year": year,
            "round": int(event["RoundNumber"]) if "RoundNumber" in event else None,
            "event_name": str(event["EventName"]) if "EventName" in event else str(gp),
            "official_name": str(event.get("OfficialEventName", "")),
            "country": str(event.get("Country", "")),
            "location": str(event.get("Location", "")),
            "session_name": session_name,
            "session_date": sess_date.isoformat() if sess_date is not None and hasattr(sess_date, "isoformat") else "",
            "is_race_like": is_race_like,
            "max_laps": max_race_laps,
            "dt": dt_step,
            "duration_sec": round(float(rel_times[-1]), 2),
            "max_fuel_kg": max_fuel_kg,
            "best_s1": best_s1,
            "best_s2": best_s2,
            "best_s3": best_s3,
            "best_lap": overall_best_lap,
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
        "strategy": stints_summary,
        "speed_traps": speed_traps,
    }
    _REPLAY_CACHE[cache_key] = payload
    return payload


def _compute_tyre_and_strategy(
    session, driver_meta: list[dict[str, Any]], max_fuel_kg: float, is_race_like: bool
) -> dict[str, Any]:
    """Compute stint timeline, pit stops, and fuel-corrected tyre degradation curves."""
    laps = session.laps
    if laps is None or laps.empty:
        return {"stints": [], "degradation": [], "interval_evolution": []}

    max_laps = int(laps["LapNumber"].max() or 1)
    color_by_code = {d["code"]: d["color"] for d in driver_meta}

    stint_rows = []
    deg_curves = []

    for drv in driver_meta:
        code = drv["code"]
        dl = laps.pick_drivers(code).sort_values("LapNumber")
        if dl.empty:
            continue

        # Stints
        for stint_id, grp in dl.groupby("Stint"):
            if pd.isna(stint_id):
                continue
            comp = str(grp["Compound"].mode().iloc[0]) if not grp["Compound"].dropna().empty else "UNKNOWN"
            lap_start = int(grp["LapNumber"].min())
            lap_end = int(grp["LapNumber"].max())
            tyre_start_age = int(grp["TyreLife"].min()) if pd.notna(grp["TyreLife"].min()) else 1

            # Clean laps for degradation slope (green flag, not pit in/out, accurate)
            clean = grp[
                grp["LapTime"].notna()
                & grp["PitInTime"].isna()
                & grp["PitOutTime"].isna()
            ].copy()
            if "TrackStatus" in clean.columns:
                clean = clean[clean["TrackStatus"].astype(str) == "1"]

            points = []
            slope = None
            for _, lr in clean.iterrows():
                lt = _td_to_sec(lr["LapTime"])
                lnum = int(lr["LapNumber"])
                tlife = int(lr["TyreLife"]) if pd.notna(lr.get("TyreLife")) else (lnum - lap_start + 1)
                if lt is None:
                    continue
                # Fuel correction: ~0.032s per kg of remaining fuel
                fuel_at_lap = max_fuel_kg * (1.0 - (lnum / max(1, max_laps))) if is_race_like else 10.0
                fuel_corr_lt = round(lt - (fuel_at_lap * 0.032), 3)
                points.append({"lap": lnum, "tyre_age": tlife, "raw_lap": lt, "fuel_corrected": fuel_corr_lt})

            # Remove outlier >107% of stint median
            if len(points) >= 3:
                med = float(np.median([p["fuel_corrected"] for p in points]))
                pts_clean = [p for p in points if p["fuel_corrected"] <= med * 1.06]
                if len(pts_clean) >= 3:
                    x = np.array([p["tyre_age"] for p in pts_clean], dtype=float)
                    y = np.array([p["fuel_corrected"] for p in pts_clean], dtype=float)
                    if np.ptp(x) > 0:
                        slope = round(float(np.polyfit(x, y, 1)[0]), 4)
                    points = pts_clean

            stint_rows.append(
                {
                    "code": code,
                    "color": color_by_code.get(code, "#38BDF8"),
                    "stint": int(stint_id),
                    "compound": comp,
                    "compound_color": COMPOUND_COLORS.get(comp.upper(), "#8A94A6"),
                    "lap_start": lap_start,
                    "lap_end": lap_end,
                    "laps_count": lap_end - lap_start + 1,
                    "deg_slope_s_per_lap": slope,
                }
            )
            if len(points) >= 2:
                deg_curves.append(
                    {
                        "code": code,
                        "color": color_by_code.get(code, "#38BDF8"),
                        "stint": int(stint_id),
                        "compound": comp,
                        "compound_color": COMPOUND_COLORS.get(comp.upper(), "#8A94A6"),
                        "slope": slope,
                        "points": points,
                    }
                )

    # Interval / Gap to Leader evolution by lap for top 10 finishers
    interval_evolution = []
    if is_race_like and "Time" in laps.columns:
        # Reference leader end time per lap
        leader_lap_times: dict[int, float] = {}
        for lnum, grp in laps.groupby("LapNumber"):
            t_min = grp["Time"].dropna().min()
            if pd.notna(t_min):
                leader_lap_times[int(lnum)] = float(pd.Timedelta(t_min).total_seconds())

        for drv in driver_meta[:10]:
            code = drv["code"]
            dl = laps.pick_drivers(code).sort_values("LapNumber")
            pts = []
            for _, lr in dl.iterrows():
                lnum = int(lr["LapNumber"])
                t_sec = _td_to_sec(lr.get("Time"))
                if t_sec is not None and lnum in leader_lap_times:
                    pts.append({"lap": lnum, "gap": round(max(0.0, t_sec - leader_lap_times[lnum]), 2)})
            if pts:
                interval_evolution.append({"code": code, "color": drv["color"], "points": pts})

    return {
        "stints": stint_rows,
        "degradation": deg_curves,
        "interval_evolution": interval_evolution,
    }


def _compute_speed_traps(laps, driver_meta: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if laps is None or laps.empty:
        return []
    color_by_code = {d["code"]: d["color"] for d in driver_meta}
    team_by_code = {d["code"]: d["team"] for d in driver_meta}
    rows = []
    for code in [d["code"] for d in driver_meta]:
        dl = laps.pick_drivers(code)
        if dl.empty:
            continue
        st = dl["SpeedST"].max() if "SpeedST" in dl.columns else None
        fl = dl["SpeedFL"].max() if "SpeedFL" in dl.columns else None
        i1 = dl["SpeedI1"].max() if "SpeedI1" in dl.columns else None
        i2 = dl["SpeedI2"].max() if "SpeedI2" in dl.columns else None
        rows.append(
            {
                "code": code,
                "team": team_by_code.get(code, ""),
                "color": color_by_code.get(code, "#38BDF8"),
                "speed_st": _clean_float(st, 1),
                "speed_fl": _clean_float(fl, 1),
                "speed_i1": _clean_float(i1, 1),
                "speed_i2": _clean_float(i2, 1),
            }
        )
    rows.sort(key=lambda r: r["speed_st"] or r["speed_fl"] or 0.0, reverse=True)
    return rows


def _find_event_info(year: int, gp: str) -> dict[str, Any]:
    try:
        events = get_schedule(year)
        if str(gp).isdigit():
            rnd = int(gp)
            for ev in events:
                if ev["round"] == rnd:
                    return ev
        gl = str(gp).strip().lower()
        for ev in events:
            if gl in ev["event_name"].lower() or gl in ev["country"].lower() or gl in ev["location"].lower():
                return ev
    except Exception:
        pass
    return {"round": int(gp) if str(gp).isdigit() else None, "event_name": str(gp), "country": str(gp), "location": str(gp)}


async def get_replay_payload_async(year: int, gp: str, session_type: str) -> dict[str, Any]:
    import os

    gp_key = _normalize_gp_key(gp)
    lock_key = (year, gp_key, session_type.strip().lower())
    lock = _LOAD_LOCKS.setdefault(lock_key, asyncio.Lock())
    has_f1_creds = bool(os.environ.get("F1_USERNAME") and os.environ.get("F1_PASSWORD"))

    async with lock:
        if year >= 2023 and not has_f1_creds:
            from backend.openf1_replay import build_openf1_replay

            ev_info = await asyncio.to_thread(_find_event_info, year, gp)
            return await build_openf1_replay(year, gp_key, ev_info, session_type)

        try:
            return await asyncio.to_thread(_build_replay_payload_sync, year, gp, session_type)
        except Exception as fastf1_err:
            if year >= 2023:
                from backend.openf1_replay import build_openf1_replay

                ev_info = await asyncio.to_thread(_find_event_info, year, gp)
                return await build_openf1_replay(year, gp_key, ev_info, session_type)
            raise fastf1_err


def _compute_alpha_beta_delta_sync(
    year: int,
    gp: str,
    session_type: str,
    driver_a: str,
    driver_b: str,
    lap_a: str = "fastest",
    lap_b: str = "fastest",
) -> dict[str, Any]:
    """Compute high-resolution Alpha, Beta, Delta telemetry & Track Dominance for two laps."""
    session = _load_fastf1_session_sync(year, gp, session_type)
    laps = session.laps

    def pick_lap(drv: str, lap_spec: str):
        dl = laps.pick_drivers(drv)
        if dl.empty:
            raise ValueError(f"No laps found for driver {drv}")
        if str(lap_spec).lower() == "fastest":
            return dl.pick_fastest()
        lnum = int(lap_spec)
        sub = dl[dl["LapNumber"] == lnum]
        if sub.empty:
            raise ValueError(f"Lap {lnum} not found for driver {drv}")
        return sub.iloc[0]

    la = pick_lap(driver_a, lap_a)
    lb = pick_lap(driver_b, lap_b)

    ta = la.get_telemetry().copy()
    tb = lb.get_telemetry().copy()

    def enrich_physics(tel: pd.DataFrame) -> dict[str, np.ndarray]:
        t_sec = tel["Time"].dt.total_seconds().to_numpy(dtype=float)
        dist = tel["Distance"].ffill().fillna(0.0).to_numpy(dtype=float)
        speed_kmh = tel["Speed"].fillna(0.0).to_numpy(dtype=float)
        speed_ms = speed_kmh / 3.6
        rpm = tel["RPM"].fillna(0.0).to_numpy(dtype=float)
        gear = tel["nGear"].fillna(0).to_numpy(dtype=float)
        thr = tel["Throttle"].fillna(0.0).to_numpy(dtype=float)
        brk_raw = tel["Brake"].fillna(0).to_numpy()
        brk = brk_raw.astype(float) * (100.0 if brk_raw.dtype == bool or brk_raw.max() <= 1.0 else 1.0)
        drs = tel["DRS"].fillna(0).to_numpy(dtype=float)
        x = tel["X"].ffill().bfill().fillna(0.0).to_numpy(dtype=float)
        y = tel["Y"].ffill().bfill().fillna(0.0).to_numpy(dtype=float)

        # Smooth coordinates slightly before differentiating curvature
        win = 7
        kernel = np.ones(win) / win
        if len(x) > win * 2:
            xs = np.convolve(np.pad(x, win // 2, mode="edge"), kernel, mode="valid")[: len(x)]
            ys = np.convolve(np.pad(y, win // 2, mode="edge"), kernel, mode="valid")[: len(y)]
            vs = np.convolve(np.pad(speed_ms, 2, mode="edge"), np.ones(5) / 5.0, mode="valid")[: len(speed_ms)]
        else:
            xs, ys, vs = x, y, speed_ms

        ds = np.gradient(dist)
        ds = np.where(np.abs(ds) < 0.5, 0.5, ds)
        dt = np.gradient(t_sec)
        dt = np.where(np.abs(dt) < 0.01, 0.01, dt)

        # Curvature kappa = (x'y'' - y'x'') / (x'^2 + y'^2)^(3/2) using monotonic t_sec
        t_mono = t_sec + np.arange(len(t_sec)) * 1e-6
        dx = np.gradient(xs, t_mono)
        dy = np.gradient(ys, t_mono)
        ddx = np.gradient(dx, t_mono)
        ddy = np.gradient(dy, t_mono)
        denom = np.power(dx * dx + dy * dy, 1.5)
        denom = np.where(denom < 1e-6, 1e-6, denom)
        kappa = np.nan_to_num(np.clip((dx * ddy - dy * ddx) / denom, -0.06, 0.06), nan=0.0)

        # Lateral G & Alpha (cornering slip/yaw demand angle proxy in deg)
        lat_g = np.nan_to_num(np.clip((vs * vs * kappa) / 9.81, -6.5, 6.5), nan=0.0)
        alpha_deg = np.nan_to_num(np.degrees(np.arctan(vs * kappa * 0.14)), nan=0.0)

        # Longitudinal G & Beta (friction circle attitude angle in deg)
        long_g = np.nan_to_num(np.clip(np.gradient(vs, t_mono) / 9.81, -6.5, 6.5), nan=0.0)
        beta_deg = np.nan_to_num(np.degrees(np.arctan2(long_g, np.abs(lat_g) + 0.15)), nan=0.0)

        return {
            "t": t_sec,
            "dist": dist,
            "speed": speed_kmh,
            "rpm": rpm,
            "gear": gear,
            "thr": thr,
            "brk": brk,
            "drs": drs,
            "x": x,
            "y": y,
            "lat_g": lat_g,
            "long_g": long_g,
            "alpha": alpha_deg,
            "beta": beta_deg,
        }

    pa = enrich_physics(ta)
    pb = enrich_physics(tb)

    max_dist = min(float(pa["dist"][-1]), float(pb["dist"][-1]))
    n_pts = 360
    grid_d = np.linspace(0.0, max_dist, n_pts)

    def interp_dict(p: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
        out = {}
        d_src = p["dist"]
        for k, arr in p.items():
            if k == "dist":
                continue
            out[k] = np.interp(grid_d, d_src, arr)
        return out

    ia = interp_dict(pa)
    ib = interp_dict(pb)

    # Delta: time_B - time_A (positive means Driver A is ahead by that many seconds!)
    delta_t = ib["t"] - ia["t"]
    delta_v = ia["speed"] - ib["speed"]

    # Track Dominance across 18 mini-sectors
    n_sectors = 18
    sec_bounds = np.linspace(0, n_pts - 1, n_sectors + 1, dtype=int)
    mini_sectors = []
    for s_idx in range(n_sectors):
        i0, i1 = int(sec_bounds[s_idx]), int(sec_bounds[s_idx + 1])
        dt_a = float(ia["t"][i1] - ia["t"][i0])
        dt_b = float(ib["t"][i1] - ib["t"][i0])
        winner = driver_a if dt_a <= dt_b else driver_b
        mini_sectors.append(
            {
                "sector": s_idx + 1,
                "winner": winner,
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
            "lap_number": int(la["LapNumber"]),
            "lap_time": _td_to_sec(la["LapTime"]),
            "compound": str(la.get("Compound") or "UNKNOWN"),
        },
        "driver_b": {
            "code": driver_b,
            "lap_number": int(lb["LapNumber"]),
            "lap_time": _td_to_sec(lb["LapTime"]),
            "compound": str(lb.get("Compound") or "UNKNOWN"),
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


async def compute_alpha_beta_delta_async(
    year: int,
    gp: str,
    session_type: str,
    driver_a: str,
    driver_b: str,
    lap_a: str = "fastest",
    lap_b: str = "fastest",
) -> dict[str, Any]:
    gp_key = _normalize_gp_key(gp)
    from backend.openf1_replay import compute_openf1_alpha_beta_delta, get_openf1_aux

    if get_openf1_aux(year, gp_key, session_type) is not None:
        return await compute_openf1_alpha_beta_delta(year, gp_key, session_type, driver_a, driver_b, lap_a, lap_b)
    try:
        return await asyncio.to_thread(
            _compute_alpha_beta_delta_sync, year, gp, session_type, driver_a, driver_b, lap_a, lap_b
        )
    except Exception:
        if year >= 2023:
            await get_replay_payload_async(year, gp, session_type)
            return await compute_openf1_alpha_beta_delta(year, gp_key, session_type, driver_a, driver_b, lap_a, lap_b)
        raise


def _get_session_pace_summary_sync(year: int, gp: str, session_type: str) -> dict[str, Any]:
    """Return per-driver lap time distributions and available lap numbers for comparison."""
    session = _load_fastf1_session_sync(year, gp, session_type)
    laps = session.laps
    results = session.results
    if laps is None or laps.empty:
        return {"drivers": []}

    color_map = {}
    if results is not None and not results.empty:
        for _, r in results.iterrows():
            code = str(r.get("Abbreviation") or "").strip()
            if code:
                color_map[code] = _resolve_team_color(r.get("TeamColor"), str(r.get("TeamName") or ""))

    drivers_out = []
    for code in laps["Driver"].dropna().unique():
        code = str(code)
        dl = laps.pick_drivers(code).sort_values("LapNumber")
        clean = dl[dl["LapTime"].notna() & dl["PitInTime"].isna() & dl["PitOutTime"].isna()]
        if "TrackStatus" in clean.columns:
            green = clean[clean["TrackStatus"].astype(str) == "1"]
            if not green.empty:
                clean = green
        times = [t for t in (_td_to_sec(x) for x in clean["LapTime"]) if t is not None]
        if times:
            med = float(np.median(times))
            times_filtered = [t for t in times if t <= med * 1.07]
        else:
            times_filtered = []

        all_laps = []
        for _, lr in dl.iterrows():
            all_laps.append(
                {
                    "lap": int(lr["LapNumber"]),
                    "time": _td_to_sec(lr.get("LapTime")),
                    "compound": str(lr.get("Compound") or "UNKNOWN"),
                    "tyre_life": int(lr["TyreLife"]) if pd.notna(lr.get("TyreLife")) else None,
                    "s1": _td_to_sec(lr.get("Sector1Time")),
                    "s2": _td_to_sec(lr.get("Sector2Time")),
                    "s3": _td_to_sec(lr.get("Sector3Time")),
                    "stint": int(lr["Stint"]) if pd.notna(lr.get("Stint")) else None,
                }
            )

        stats = None
        if times_filtered:
            arr = np.array(times_filtered, dtype=float)
            stats = {
                "min": round(float(np.min(arr)), 3),
                "q1": round(float(np.percentile(arr, 25)), 3),
                "median": round(float(np.median(arr)), 3),
                "q3": round(float(np.percentile(arr, 75)), 3),
                "max": round(float(np.max(arr)), 3),
                "mean": round(float(np.mean(arr)), 3),
                "std": round(float(np.std(arr)), 3),
                "count": len(times_filtered),
            }
        drivers_out.append(
            {
                "code": code,
                "color": color_map.get(code, "#38BDF8"),
                "stats": stats,
                "laps": all_laps,
            }
        )

    drivers_out.sort(key=lambda d: d["stats"]["median"] if d["stats"] else 9999.0)
    return {"drivers": drivers_out}


async def get_session_pace_summary_async(year: int, gp: str, session_type: str) -> dict[str, Any]:
    gp_key = _normalize_gp_key(gp)
    from backend.openf1_replay import get_openf1_aux

    aux = get_openf1_aux(year, gp_key, session_type)
    if aux is not None:
        return aux["pace_summary"]
    try:
        return await asyncio.to_thread(_get_session_pace_summary_sync, year, gp, session_type)
    except Exception:
        if year >= 2023:
            await get_replay_payload_async(year, gp, session_type)
            aux = get_openf1_aux(year, gp_key, session_type)
            if aux is not None:
                return aux["pace_summary"]
        raise


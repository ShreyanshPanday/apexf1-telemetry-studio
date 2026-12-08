"""FastAPI application entrypoint for ApexF1 Telemetry Studio."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import FRONTEND_DIR
from backend.external_apis import (
    fetch_driver_races,
    fetch_openf1_live_snapshot,
    fetch_openf1_team_radio,
    fetch_race_footage,
    fetch_season_standings,
    search_drivers,
    search_youtube_footage,
)
from backend.f1_service import (
    compute_alpha_beta_delta_async,
    find_races_by_date,
    get_replay_payload_async,
    get_schedule,
    get_session_pace_summary_async,
)

app = FastAPI(
    title="ApexF1 Telemetry Studio",
    description="All-in-one F1 Live Track Viewer, Telemetry, Alpha/Beta/Delta, Strategy, Team Radio & Driver Explorer",
    version="1.0.0",
)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "ApexF1 Telemetry Studio"}


@app.get("/api/schedule/{year}")
async def api_schedule(year: int):
    try:
        events = get_schedule(year)
        return {"year": year, "events": events}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to load {year} schedule: {exc}")


@app.get("/api/races-by-date")
async def api_races_by_date(date: str = Query(..., description="YYYY-MM-DD")):
    try:
        datetime.strptime(date, "%Y-%m-%d")
        return find_races_by_date(date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Date must be in YYYY-MM-DD format")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/session/replay")
async def api_session_replay(
    year: int = Query(..., ge=2018, le=2030),
    gp: str = Query(..., description="Round number or Grand Prix name"),
    session: str = Query("Race", description="Race, Qualifying, Sprint, FP1, FP2, FP3"),
):
    try:
        payload = await get_replay_payload_async(year, gp, session)
        meta = payload["meta"]
        sess_dt = None
        if meta.get("session_date"):
            try:
                sess_dt = datetime.fromisoformat(meta["session_date"].replace("Z", "+00:00"))
            except ValueError:
                sess_dt = None

        radio_data = await fetch_openf1_team_radio(
            year=year,
            country_name=meta.get("country", ""),
            event_name=meta.get("event_name", ""),
            session_name=meta.get("session_name", session),
            session_start_utc=sess_dt,
        )

        # Attach driver & constructor championship points for this season/round
        standings = await fetch_season_standings(year, round_num=meta.get("round"))
        if not standings.get("driver_standings"):
            standings = await fetch_season_standings(year)
        wdc_by_code = {}
        wdc_by_name = {}
        for row in standings.get("driver_standings", []):
            info = {"position": row["position"], "points": row["points"], "wins": row["wins"], "driver_id": row["driver_id"]}
            if row.get("code"):
                wdc_by_code[row["code"].upper()] = info
            if row.get("name"):
                wdc_by_name[row["name"].lower()] = info

        wcc_list = standings.get("constructor_standings", [])
        return {
            **payload,
            "team_radio": radio_data,
            "championship": {
                "year": year,
                "round": standings.get("round"),
                "wdc_by_code": wdc_by_code,
                "wdc_by_name": wdc_by_name,
                "wcc_list": wcc_list,
            },
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to load session replay: {exc}")


@app.get("/api/session/footage")
async def api_session_footage(
    year: int = Query(..., ge=1950, le=2030),
    gp: str = Query(...),
    session: str = Query("Race"),
):
    return await fetch_race_footage(year=year, event_name=gp, session_name=session)


@app.get("/api/footage/search")
async def api_footage_search(q: str = Query(..., min_length=1)):
    return await search_youtube_footage(q)


@app.get("/api/session/alpha-beta-delta")
async def api_alpha_beta_delta(
    year: int = Query(..., ge=2018, le=2030),
    gp: str = Query(...),
    session: str = Query("Race"),
    driver_a: str = Query(...),
    driver_b: str = Query(...),
    lap_a: str = Query("fastest"),
    lap_b: str = Query("fastest"),
):
    try:
        return await compute_alpha_beta_delta_async(year, gp, session, driver_a, driver_b, lap_a, lap_b)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Telemetry comparison failed: {exc}")


@app.get("/api/session/pace-summary")
async def api_session_pace_summary(
    year: int = Query(..., ge=2018, le=2030),
    gp: str = Query(...),
    session: str = Query("Race"),
):
    try:
        return await get_session_pace_summary_async(year, gp, session)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Pace summary failed: {exc}")


@app.get("/api/live")
async def api_live():
    return await fetch_openf1_live_snapshot()


@app.get("/api/drivers")
async def api_drivers(q: str = "", year: Optional[int] = None):
    try:
        drivers = await search_drivers(query=q, year=year)
        return {"count": len(drivers), "drivers": drivers}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/drivers/{driver_id}/races")
async def api_driver_races(driver_id: str):
    try:
        return await fetch_driver_races(driver_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to load races for {driver_id}: {exc}")


@app.get("/api/standings/{year}")
async def api_standings(year: int, round: Optional[int] = None):
    try:
        return await fetch_season_standings(year, round_num=round)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# Serve static frontend
FRONTEND_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))

"""End-to-end verification script for ApexF1 API routes with live FastF1/OpenF1/Jolpica data."""
from fastapi.testclient import TestClient
from backend.main import app


def main():
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200, r_health.text
    print("HEALTH:", r_health.json())

    r_sched = client.get("/api/schedule/2024")
    assert r_sched.status_code == 200, r_sched.text
    events = r_sched.json()["events"]
    print(f"SCHEDULE 2024: {len(events)} rounds, R1={events[0]['event_name']}")

    r_date = client.get("/api/races-by-date", params={"date": "2024-03-02"})
    assert r_date.status_code == 200, r_date.text
    print("DATE SEARCH 2024-03-02:", len(r_date.json()["matches"]), "matches")

    r_drv = client.get("/api/drivers/max_verstappen/races")
    assert r_drv.status_code == 200, r_drv.text
    drv_data = r_drv.json()
    print("DRIVER PASSPORT VER:", drv_data["stats"])

    r_stand = client.get("/api/standings/2024")
    assert r_stand.status_code == 200, r_stand.text
    st = r_stand.json()
    print("STANDINGS 2024 WDC P1:", st["driver_standings"][0]["name"], st["driver_standings"][0]["points"])

    r_stand_98 = client.get("/api/standings/1998")
    assert r_stand_98.status_code == 200, r_stand_98.text
    st98 = r_stand_98.json()
    print("STANDINGS 1998 WDC P1:", st98["driver_standings"][0]["name"], "WCC P1:", st98["constructor_standings"][0]["name"])

    r_stand_26 = client.get("/api/standings/2026")
    assert r_stand_26.status_code == 200, r_stand_26.text
    st26 = r_stand_26.json()
    print("STANDINGS 2026 drivers:", len(st26["driver_standings"]), "rounds:", st26.get("rounds_total"))

    r_foot = client.get("/api/session/footage", params={"year": 2024, "gp": "Bahrain Grand Prix", "session": "Race"})
    assert r_foot.status_code == 200, r_foot.text
    print("FOOTAGE 2024 Bahrain:", len(r_foot.json()["videos"]), "clips, categories:", [v["category"] for v in r_foot.json()["videos"][:4]])

    r_fsearch = client.get("/api/footage/search", params={"q": "2021 Abu Dhabi Full Race"})
    assert r_fsearch.status_code == 200, r_fsearch.text
    print("FOOTAGE SEARCH:", len(r_fsearch.json()["videos"]), "clips")

    r_rep = client.get("/api/session/replay", params={"year": 2024, "gp": "Bahrain", "session": "Qualifying"})
    assert r_rep.status_code == 200, r_rep.text
    rep = r_rep.json()
    print(
        f"REPLAY 2024 Bahrain Quali: {len(rep['drivers'])} drivers, {len(rep['timestamps'])} frames, "
        f"track pts={len(rep['track']['x'])}, radio available={rep['team_radio'].get('available')} "
        f"({rep['team_radio'].get('count', 0)} clips)"
    )

    r_abd = client.get(
        "/api/session/alpha-beta-delta",
        params={"year": 2024, "gp": "Bahrain", "session": "Qualifying", "driver_a": "VER", "driver_b": "LEC"},
    )
    assert r_abd.status_code == 200, r_abd.text
    abd = r_abd.json()
    print(
        f"ABD VER vs LEC: VER={abd['driver_a']['lap_time']}s, LEC={abd['driver_b']['lap_time']}s, "
        f"mini_sectors={len(abd['mini_sectors'])}, alpha_len={len(abd['a']['alpha'])}, beta_len={len(abd['a']['beta'])}"
    )

    r_pace = client.get("/api/session/pace-summary", params={"year": 2024, "gp": "Bahrain", "session": "Qualifying"})
    assert r_pace.status_code == 200, r_pace.text
    print("PACE SUMMARY drivers:", len(r_pace.json()["drivers"]))

    r_live = client.get("/api/live")
    assert r_live.status_code == 200, r_live.text
    lv = r_live.json()
    print("OPENF1 LIVE SNAPSHOT ok:", lv.get("live"), "track_pts:", len(lv.get("track", {}).get("x", [])), "cars_with_xy:", sum(1 for s in lv.get("standings", []) if s.get("x") is not None))


if __name__ == "__main__":
    main()

# ApexF1 Telemetry Studio 🏎️📊

> **Built 100% Using AI** — Architected, engineered, debugged, tested, and deployed end-to-end with AI (Google Antigravity).

**ApexF1 Telemetry Studio** is an all-in-one Formula 1 **Live Track Viewer**, **Pit-Wall Telemetry Dashboard**, **Alpha/Beta/Delta Physics Analyzer**, **Tyre & Fuel Strategy Suite**, **Team Radio Player**, and **Historical Race Explorer** powered by Python, **FastF1**, **OpenF1**, **Jolpica/Ergast**, **FastAPI**, and a 60fps **HTML5 Canvas** frontend.

🌐 **Live Public Deployment:** [https://apexf1-production.up.railway.app](https://apexf1-production.up.railway.app)

---

## Table of Contents
- [What It Includes](#-what-it-includes)
- [How to Use the Application](#-how-to-use-the-application)
- [How It Was Built (Architecture & Tech Stack)](#-how-it-was-built-architecture--tech-stack)
- [API Endpoints Reference](#-api-endpoints-reference)
- [Local Setup & Running](#-local-setup--running)
- [Cloud Deployment](#-cloud-deployment)
- [Important Notes & Data Disclaimers](#-important-notes--data-disclaimers)
- [Project Structure](#-project-structure)

---

## 🚀 What It Includes

### 1. Live & Replay Circuit Track Map (`Track & Pit Wall`)
- **60fps Car Tracking**: Smooth `requestAnimationFrame` linear interpolation between telemetry keyframes for all 20 cars using real `(X, Y)` track coordinates.
- **Circuit Overlays**: Corner numbers, DRS activation zones, start/finish checkered line, circuit rotation, wind-speed & wind-direction compass, and track-status halo (Green, Yellow, Safety Car, Virtual Safety Car, Red Flag).
- **Interactive Car Selection**: Click any car dot directly on the track map, click any driver row in the live timing tower, or use the quick driver dropdown in the Car HUD.
- **Replay Transport**: Play / Pause, `-10s` / `+10s` step buttons, `0.5x` to `60x` playback speeds, interactive scrubber with Safety Car / VSC / Red Flag markers, and **Jump to Lap**.

### 2. Live Timing, Standings & Intervals
- Live position order, **Gap to Leader**, and **Interval to Car Ahead** (automatically highlights `< 1.0s` DRS threats in green).
- **Sector 1 / 2 / 3** times (purple highlight for overall session best), last lap, best lap, pit-stop status (`IN PIT` badge + stop count), tyre compound badge (`S`/`M`/`H`/`I`/`W`), and tyre age in laps.
- **Current Championship Points (`PTS`)**: Displays each driver's season World Drivers' Championship (`WDC`) points right inside the timing tower, plus `WDC` and `WCC` rank/points badges in the Car Telemetry HUD.

### 3. Engine, Power Unit & Car Telemetry HUD
- Live **Speed (km/h)**, **RPM** progress bar, **Gear (`G1–G8` / `N`)**, **Throttle %**, **Brake %**, and **DRS (`OPEN` / `CLOSED`)**.
- **Power Unit / Engine Supplier** mapping per team and regulation era (`Red Bull Ford`, `Mercedes-AMG`, `Ferrari`, `Honda`, `Audi`, `Renault E-Tech`, etc.).

### 4. Estimated Fuel Capacity Remaining
- Physics & lap-based **Fuel Load Estimator** (`kg` and `%` remaining) calibrated from FIA regulatory starting fuel allowances (`110 kg` for 2019–2025 races, `100 kg` for 2026+, `38 kg` for Sprint sessions), instantaneous throttle load, and Safety Car / VSC fuel-saving periods. *(Labeled as estimated — see [Important Notes](#-important-notes--data-disclaimers)).*

### 5. Alpha ($\alpha$), Beta ($\beta$) & Delta ($\Delta$) Telemetry Analytics
Compare any two drivers on their fastest lap or any specific lap number across normalized track distance:
- **Delta ($\Delta t$, $\Delta v$)**: Cumulative time delta (seconds) and speed difference (`km/h`) showing exactly where time is gained or lost.
- **Alpha ($\alpha$) — Lateral Cornering Demand**: Derived from smoothed `(X, Y)` path curvature $\kappa = \frac{x'y'' - y'x''}{(x'^2 + y'^2)^{3/2}}$, lateral acceleration $a_{\text{lat}} = v^2\kappa / 9.81$, and cornering slip/heading demand angle $\alpha$ in degrees.
- **Beta ($\beta$) — Longitudinal Load & Friction-Circle Attitude**: Computed from longitudinal acceleration $a_{\text{long}} = \frac{dv}{dt}/9.81$ and attitude angle $\beta = \text{atan2}(a_{\text{long}}, |a_{\text{lat}}| + 0.15)$ (`+90°` straight-line acceleration, `0°` pure apex cornering, `-45°` trail-braking, `-90°` heavy braking).
- **Synchronized Crosshair**: Hover anywhere on any of the 5 telemetry charts (Delta, Alpha, Beta, Speed, Throttle/Brake) to inspect exact values across all charts simultaneously.
- **Track Dominance Map & G-G Friction Circle**: 18 mini-sector circuit map colored by the faster driver in each sector, plus a lateral-vs-longitudinal G-G grip envelope scatter plot.

### 6. Tyre Degradation & Race Strategy (`Tyre Deg & Fuel`)
- **Tyre Stint Gantt Timeline**: Full race strategy visualization per driver with compound colors, stint lengths, and degradation slope tooltips (`s/lap`).
- **Fuel-Corrected Tyre Degradation Curves**: Lap times corrected for fuel burn (`~0.032 s/kg`) plotted against tyre age with linear degradation slope calculation (filtering out Safety Car and pit in/out laps).
- **Fuel Burn Projection & Interval Evolution**: Top-4 estimated fuel burn curves and top-10 gap-to-leader evolution charts showing undercuts, overcuts, and Safety Car compression.

### 7. Team Radio & FIA Race Control
- **Playable Team Radio Feed**: Fetches real F1 team radio `.mp3` audio clips via OpenF1 (2023+ sessions), filterable by driver and automatically synced to the replay playhead.
- **FIA Race Control Ticker**: Timestamped flag changes, track-limits notes, DRS notifications, and steward messages.

### 8. Full Race, Live & Official Race Footage Player
- **Automatic Session Footage Lookup**: Searches and embeds official `@FORMULA 1` YouTube full-race replays, highlights, and onboard pole laps (tagged `FULL RACE`, `LIVE / FULL`, `HIGHLIGHTS`, `ONBOARD`).
- **Custom Search & Stream URL Player**: Search any historic/recent full race or onboard clip, or paste any YouTube URL / direct `.mp4` / `.webm` stream URL.
- **Local Video Sync**: Load a local MP4/WebM race video file and toggle **Sync Local Video to Telemetry Timeline** with a configurable time offset (`s`).
- **Live OpenF1 Mode (`LIVE FEED`)**: Polls live/latest session `(X, Y)` car positions, telemetry, gaps, tyres, weather, race control, and team radio with optional **3-second Auto-Poll**, **View Live on Track Map**, and 1-click **Load Full Session Replay**.

### 9. Year / Race / Date Finder & Driver Passport
- **Year, Grand Prix & Session Picker**: Browse any 2018–present Grand Prix (`Race`, `Qualifying`, `Sprint`, `Sprint Qualifying`, `FP1–FP3`) or search for races by calendar date (`Find by Date`).
- **Driver Passport (`Driver Passport & Races`)**: Search **any F1 driver in history (1950–present)**, inspect career totals (Starts, Wins, Podiums, Poles, Points, Teams) and every single Grand Prix they drove, filter by year/wins/podiums/telemetry-ready, and click **View Race** on any 2018+ race to open it directly in the Track Viewer.

### 10. Any-Year Championship Explorer & Season Hub (`Season, Standings & Pace`)
- **World Drivers' (`1950–present`) & Constructors' (`1958–present`) Standings**: View championship points for any year and any round checkpoint, with clickable driver rows linking straight to their Driver Passport.
- **Speed Trap Leaderboard, Clean-Lap Pace Box Plots, & Interactive Season Calendar**.

---

## 📖 How to Use the Application

1. **Load a Session**:
   - In the top bar, choose a **Year** (`2018–2026`), **Grand Prix**, and **Session** (`Race`, `Qualifying`, `Sprint`, `FP1–FP3`), then click **Load Session**.
   - First-time downloads take ~15–40 seconds while telemetry is fetched and compressed into `cache/`; subsequent loads are near-instant.
   - Or use **Find by Date** to jump to a race weekend around any calendar date.
2. **Watch & Inspect on the Pit Wall**:
   - Press **Play**, adjust playback speed (`0.5x`–`60x`), drag the timeline scrubber, or pick a lap in **Jump to Lap**.
   - Click any car on the circuit map, any row in the timing table, or the dropdown in the Car HUD header to inspect that driver's RPM, Gear, Throttle, Brake, DRS, PU supplier, Fuel Est., and WDC/WCC standings.
   - Listen to **Team Radio** clips synced to the race timestamp, or search/play race footage in the **Full Race, Live & Official Race Footage** panel.
3. **Use Live Mode**:
   - Click **LIVE FEED** in the top-right to pull the live or most recent F1 session from OpenF1.
   - Click **View Live on Track Map** (and optionally enable **Auto-Poll (3s)**) to render live car positions and timing directly on the main Pit Wall.
4. **Analyze Alpha / Beta / Delta & Strategy**:
   - Switch to **Alpha / Beta / Delta**, select Driver A & B (Fastest Lap or any specific lap), and click **Compare Telemetry**. Hover across the graphs to read synchronized values.
   - Switch to **Tyre Deg & Fuel** for stint Gantt timelines, fuel-corrected degradation curves, fuel projection, and gap evolution.
5. **Explore Any Driver or Championship Year**:
   - Open **Driver Passport & Races**, search any driver in F1 history (e.g., `Verstappen`, `Hamilton`, `Senna`, `Schumacher`), and click **View Race** on any 2018+ GP to replay it.
   - Open **Season, Standings & Pace** to inspect WDC/WCC standings for any year (`1950–2026`) and round.

---

## 🛠️ How It Was Built (Architecture & Tech Stack)

This entire application—backend data pipelines, physics calculations, canvas renderer, UI/UX, verification tests, and cloud deployment configuration—was **built fully using AI**.

### Technology Stack
| Layer | Technologies Used |
|---|---|
| **Backend API** | Python (`3.12` / `3.14`), FastAPI, Uvicorn, GZipMiddleware, `httpx` |
| **F1 Telemetry & Data** | `fastf1` (schedules, session results, car/pos telemetry), **OpenF1 API** (2023+ telemetry, `(X, Y)` coordinates, intervals, stints, team radio `.mp3`, live timing), **Jolpica/Ergast API** (1950–present driver histories, results, WDC/WCC standings) |
| **Scientific Computing** | `numpy`, `pandas`, `scipy` (time-grid interpolation, distance-based live gap estimation, parametric curvature $\kappa$, lateral/longitudinal G-force derivation, polynomial tyre degradation fitting) |
| **Frontend** | Zero-build-step HTML5, CSS3, Vanilla ES6 JavaScript, HiDPI HTML5 `<canvas>` rendering engine (`charts.js`) |
| **Deployment** | Docker (`Dockerfile`), Railway (`apexf1-production.up.railway.app`), Render (`render.yaml`), `Procfile`, Cloudflare Quick Tunnel (`start_public.ps1`) |

### Key Engineering Decisions
- **Hybrid FastF1 + OpenF1 Engine**: Because Formula 1 gates raw `livetiming.formula1.com` archives behind F1 account authentication (`F1_USERNAME` / `F1_PASSWORD`), `f1_service.py` seamlessly routes 2023+ sessions through `openf1_replay.py` when F1 credentials are absent—delivering full 20-driver replay frames, Alpha/Beta/Delta telemetry, and team radio audio out of the box with zero login required.
- **Columnar GZip Replay Caching**: Replay sessions are resampled onto a uniform `0.5s`–`1.0s` grid, packed into compact columnar arrays, gzip-compressed on disk (`cache/`), and served with HTTP GZip compression for fast browser startup.
- **60fps Interpolation & Flicker-Free DOM**: The frontend interpolates `(X, Y)`, speed, RPM, throttle, and fuel smoothly at 60fps via `requestAnimationFrame`, while updating timing tower rows in-place (`timingRowMap`) so driver selection works reliably even at `60x` playback speed.

---

## 🔌 API Endpoints Reference

| Endpoint | Description |
|---|---|
| `GET /api/health` | Health check |
| `GET /api/schedule/{year}` | Official F1 season calendar & session timestamps |
| `GET /api/races-by-date?date=YYYY-MM-DD` | Find races matching or near a date |
| `GET /api/session/replay?year=&gp=&session=` | Full replay frames, track geometry, weather, race control, team radio, strategy, speed traps, and WDC/WCC standings |
| `GET /api/session/alpha-beta-delta?year=&gp=&session=&driver_a=&driver_b=&lap_a=&lap_b=` | High-res Alpha, Beta, Delta, G-G friction circle & 18 mini-sector dominance |
| `GET /api/session/pace-summary?year=&gp=&session=` | Per-driver lap list & clean-lap pace box-plot stats |
| `GET /api/session/footage?year=&gp=&session=` | Official F1 YouTube full-race, highlights, and onboard clips |
| `GET /api/footage/search?q=` | Custom YouTube search for F1 full races, onboards, or clips |
| `GET /api/live` | Live/latest OpenF1 snapshot with track geometry, `(X, Y)` car coords, telemetry, intervals & team radio |
| `GET /api/drivers?q=&year=` | Search F1 drivers across history or by season |
| `GET /api/drivers/{driver_id}/races` | Complete career stats and race-by-race history for any driver |
| `GET /api/standings/{year}?round=` | Driver (`1950+`) & Constructor (`1958+`) championship standings |

---

## 💻 Local Setup & Running

### Prerequisites
- Python `3.11+` (tested on `3.12` and `3.14`)

### Installation & Launch
```powershell
git clone https://github.com/ShreyanshPanday/apexf1-telemetry-studio.git
cd apexf1-telemetry-studio
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```
Open `http://127.0.0.1:8000` in your browser.

### Optional: Pre-2023 FastF1 Raw Telemetry
For 2018–2022 raw car telemetry via FastF1's Formula 1 Live Timing client, set your F1 account credentials before starting:
```powershell
$env:F1_USERNAME="your_email"
$env:F1_PASSWORD="your_password"
.\.venv\Scripts\python.exe run.py
```

### Verification Tests
```powershell
.\.venv\Scripts\python.exe -m tests.verify_e2e
```

---

## ☁️ Cloud Deployment

- **Railway**: Deployed via `Dockerfile` (`PORT` and `HOST=0.0.0.0` handled automatically in `run.py`).
- **Render**: Includes `render.yaml` configured for Python runtime with `/api/health` health checks.
- **Local Public Tunnel**: Run `.\start_public.ps1` (requires `cloudflared.exe` in `tools/`) to expose a local instance over HTTPS.

---

## ⚠️ Important Notes & Data Disclaimers
- **Estimated Fuel Capacity**: Formula 1 does not broadcast live fuel mass in public telemetry feeds. All fuel figures (`kg` and `%`) are physics/lap-based estimates derived from starting regulatory limits, throttle load, and Safety Car periods.
- **Live Broadcast Video & DRM**: Official F1TV live video broadcasts are DRM-protected and require an F1TV subscription in a separate browser tab (linked via the **F1 TV Live** button). The built-in player supports official YouTube full-race archives, highlights, onboard clips, custom video/stream URLs, and local MP4/WebM files.
- **Alpha & Beta Metrics**: $\alpha$ (cornering demand angle) and $\beta$ (friction-circle attitude angle) are mathematically derived from public `(X, Y)` trajectory curvature and speed differentiation rather than proprietary team steering/slip sensors.

---

## 📁 Project Structure
```text
├── backend/
│   ├── config.py          # Cache paths, engine mappings, fuel & tyre constants
│   ├── external_apis.py   # OpenF1 live/radio, Jolpica history/standings, YouTube footage lookup
│   ├── f1_service.py      # FastF1 loader, replay synthesizer, Alpha/Beta/Delta & strategy analytics
│   ├── openf1_replay.py   # OpenF1 2023+ full telemetry & replay builder with gzip disk cache
│   └── main.py            # FastAPI application, GZip middleware, REST endpoints & static serving
├── frontend/
│   ├── index.html         # Pit-Wall dashboard layout
│   ├── styles.css         # Dark carbon telemetry theme
│   ├── charts.js          # HiDPI HTML5 Canvas track map, Alpha/Beta/Delta, G-G & strategy charts
│   └── app.js             # 60fps replay loop, live polling, video sync, driver & championship UI
├── tests/
│   └── verify_e2e.py      # End-to-end API verification suite
├── Dockerfile
├── Procfile
├── render.yaml
├── requirements.txt
├── run.py
└── start_public.ps1
```

---

*Built 100% using AI — ApexF1 Telemetry Studio.*

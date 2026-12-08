/**
 * ApexF1 Telemetry Studio — Main Application Controller
 */
(() => {
  const state = {
    year: 2024,
    schedule: [],
    replay: null,
    paceSummary: null,
    abdData: null,
    abdHoverIdx: null,
    playing: false,
    playheadSec: 0,
    speedMult: 1,
    lastRafTs: null,
    selectedDriver: null,
    trackHits: [],
    timingRowMap: new Map(),
    champData: null,
    footageVideos: [],
    liveSnapshot: null,
    liveTimer: null,
    currentDriverRaces: [],
    lastDomTick: 0,
  };

  const $ = (id) => document.getElementById(id);

  function fmtTime(sec) {
    if (sec == null || Number.isNaN(sec)) return "—";
    const s = Math.max(0, Math.floor(sec));
    const h = String(Math.floor(s / 3600)).padStart(2, "0");
    const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
    const ss = String(s % 60).padStart(2, "0");
    return `${h}:${m}:${ss}`;
  }

  function fmtLapTime(sec) {
    if (sec == null || Number.isNaN(sec)) return "—";
    const mins = Math.floor(sec / 60);
    const rem = (sec - mins * 60).toFixed(3).padStart(6, "0");
    return mins > 0 ? `${mins}:${rem}` : `${rem}s`;
  }

  function showLoading(show, title = "Loading FastF1 Telemetry...") {
    $("loading-title").textContent = title;
    $("loading-overlay").classList.toggle("hidden", !show);
  }

  async function apiJson(url) {
    const res = await fetch(url);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        if (j.detail) detail = j.detail;
      } catch {}
      throw new Error(detail);
    }
    return res.json();
  }

  // ---------------- INITIALIZATION ----------------
  function initSelectors() {
    const yrSel = $("sel-year");
    const drvYrSel = $("sel-driver-year");
    const champYrSel = $("sel-champ-year");
    const curYear = 2026;
    for (let y = curYear; y >= 2018; y--) {
      const opt = document.createElement("option");
      opt.value = y;
      opt.textContent = y;
      if (y === 2024) opt.selected = true;
      yrSel.appendChild(opt);
    }
    for (let y = curYear; y >= 1950; y--) {
      const opt = document.createElement("option");
      opt.value = y;
      opt.textContent = y;
      drvYrSel.appendChild(opt);

      const cOpt = document.createElement("option");
      cOpt.value = y;
      cOpt.textContent = y;
      if (y === curYear) cOpt.selected = true;
      champYrSel.appendChild(cOpt);
    }

    yrSel.addEventListener("change", () => loadSchedule(Number(yrSel.value)));
    $("btn-load-session").addEventListener("click", () => {
      const yr = Number($("sel-year").value);
      const gp = $("sel-gp").value;
      const sess = $("sel-session").value;
      if (gp) loadSessionReplay(yr, gp, sess);
    });

    // Event delegation for Timing & Standings row selection (works reliably even during 60x playback)
    const selectDriverFromRow = (ev) => {
      const tr = ev.target.closest("tr[data-code]");
      if (!tr || !state.replay) return;
      const code = tr.dataset.code;
      if (code && code !== state.selectedDriver) {
        state.selectedDriver = code;
        renderReplayFrame(true);
      }
    };
    $("timing-tbody").addEventListener("pointerdown", selectDriverFromRow);
    $("timing-tbody").addEventListener("click", selectDriverFromRow);

    // Quick driver selector dropdown in Car HUD
    $("sel-hud-driver").addEventListener("change", (e) => {
      if (e.target.value) {
        state.selectedDriver = e.target.value;
        renderReplayFrame(true);
      }
    });

    // Local video file loader, footage search & custom stream URL player
    $("inp-local-video").addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      playVideoUrl(URL.createObjectURL(file), "local");
    });
    $("btn-footage-search").addEventListener("click", searchFootageAction);
    $("inp-footage-search").addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchFootageAction();
    });
    $("btn-load-stream").addEventListener("click", playCustomStreamUrl);
    $("inp-stream-url").addEventListener("keydown", (e) => {
      if (e.key === "Enter") playCustomStreamUrl();
    });

    // Championship explorer controls (1950 - 2026)
    $("sel-champ-year").addEventListener("change", () => {
      loadChampionshipStandings(Number($("sel-champ-year").value), null);
    });
    $("btn-load-champ").addEventListener("click", () => {
      const yr = Number($("sel-champ-year").value);
      const rnd = $("sel-champ-round").value ? Number($("sel-champ-round").value) : null;
      loadChampionshipStandings(yr, rnd);
    });
    $("btn-current-champ").addEventListener("click", () => {
      $("sel-champ-year").value = 2026;
      loadChampionshipStandings(2026, null);
    });

    // Tabs
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    // Transport
    $("btn-play").addEventListener("click", togglePlay);
    $("btn-step-back").addEventListener("click", () => seekSeconds(state.playheadSec - 10));
    $("btn-step-fwd").addEventListener("click", () => seekSeconds(state.playheadSec + 10));
    $("sel-speed").addEventListener("change", (e) => {
      state.speedMult = Number(e.target.value) || 1;
    });
    $("replay-scrubber").addEventListener("input", (e) => {
      seekSeconds(Number(e.target.value));
    });
    $("sel-jump-lap").addEventListener("change", (e) => {
      const lap = Number(e.target.value);
      if (lap && state.replay) jumpToLap(lap);
    });

    // Track canvas click to select car
    $("canvas-track").addEventListener("click", (e) => {
      const rect = e.target.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      let best = null, bestD = 18;
      for (const hit of state.trackHits) {
        const d = Math.hypot(hit.cx - mx, hit.cy - my);
        if (d < bestD) { bestD = d; best = hit.code; }
      }
      if (best) {
        state.selectedDriver = best;
        renderReplayFrame(true);
      }
    });

    // Radio filters
    $("sel-radio-filter").addEventListener("change", renderRadioAndRC);
    $("chk-sync-radio").addEventListener("change", renderRadioAndRC);

    // Date finder
    $("btn-find-date").addEventListener("click", findRacesByDate);
    $("btn-close-date-modal").addEventListener("click", () => $("date-modal").classList.add("hidden"));

    // Live Feed & Auto-Polling
    $("btn-live-mode").addEventListener("click", () => loadLiveFeed(true));
    $("btn-refresh-live").addEventListener("click", () => loadLiveFeed(false));
    $("btn-live-to-track").addEventListener("click", () => {
      if (state.liveSnapshot) applyLiveSnapshotToPitWall(state.liveSnapshot);
    });
    $("btn-live-full-replay").addEventListener("click", loadFullReplayFromLive);
    $("chk-live-auto").addEventListener("change", toggleLiveAutoPoll);
    $("btn-close-live").addEventListener("click", () => {
      $("live-drawer").classList.add("hidden");
      $("chk-live-auto").checked = false;
      toggleLiveAutoPoll();
    });

    // Alpha/Beta/Delta
    $("btn-run-abd").addEventListener("click", runAlphaBetaDelta);
    $("abd-drv-a").addEventListener("change", () => populateLapSelect("abd-drv-a", "abd-lap-a"));
    $("abd-drv-b").addEventListener("change", () => populateLapSelect("abd-drv-b", "abd-lap-b"));
    ["canvas-delta", "canvas-alpha", "canvas-beta", "canvas-speed", "canvas-pedals"].forEach((cid) => {
      const c = $(cid);
      c.addEventListener("mousemove", (ev) => handleAbdHover(ev, c));
      c.addEventListener("mouseleave", () => { state.abdHoverIdx = null; renderAbdCharts(); });
    });

    // Strategy filter
    $("deg-drv-filter").addEventListener("change", renderStrategyTab);

    // Driver Passport
    $("btn-search-driver").addEventListener("click", searchDriversAction);
    $("inp-driver-search").addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchDriversAction();
    });
    $("drv-filter-year").addEventListener("change", renderDriverRacesTable);
    $("drv-filter-result").addEventListener("change", renderDriverRacesTable);

    renderFamousDriverChips();
    loadSchedule(2024);
    loadChampionshipStandings(2026, null);
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
    if (tabName === "track") renderReplayFrame(true);
    if (tabName === "abd") renderAbdCharts();
    if (tabName === "strategy") renderStrategyTab();
    if (tabName === "season") renderSeasonTab();
  }

  // ---------------- SCHEDULE & STANDINGS ----------------
  async function loadSchedule(year) {
    state.year = year;
    try {
      const schedData = await apiJson(`/api/schedule/${year}`);
      state.schedule = schedData.events || [];
      const gpSel = $("sel-gp");
      gpSel.innerHTML = "";
      state.schedule.forEach((ev) => {
        const opt = document.createElement("option");
        opt.value = ev.round || ev.event_name;
        opt.textContent = `R${ev.round} — ${ev.event_name} (${ev.event_date})`;
        gpSel.appendChild(opt);
      });
      renderCalendar(year, state.schedule);
    } catch (err) {
      $("session-banner").textContent = `Schedule error: ${err.message}`;
    }
  }

  async function loadChampionshipStandings(year, round = null) {
    try {
      const url = `/api/standings/${year}${round ? `?round=${round}` : ""}`;
      const standData = await apiJson(url);
      state.champData = standData;

      // Populate round dropdown if round wasn't filtered
      const rSel = $("sel-champ-round");
      const prevVal = round ? String(round) : "";
      rSel.innerHTML = `<option value="">Final / Current Standings</option>`;
      const totalR = standData.rounds_total || 0;
      for (let r = 1; r <= totalR; r++) {
        rSel.add(new Option(`After Round ${r}`, String(r)));
      }
      if (prevVal) rSel.value = prevVal;

      renderStandingsTables(standData);
    } catch (err) {
      $("wdc-tbody").innerHTML = `<tr><td colspan="5">Failed to load standings: ${err.message}</td></tr>`;
    }
  }

  function renderStandingsTables(standData) {
    const yrLabel = standData.round ? `${standData.year} R${standData.round}` : `${standData.year}`;
    $("wdc-year").textContent = yrLabel;
    $("wcc-year").textContent = yrLabel;
    $("wcc-note").textContent = standData.note || "";

    const wdc = standData.driver_standings || [];
    const wcc = standData.constructor_standings || [];

    const p1Drv = wdc[0];
    const p1Con = wcc[0];
    $("champ-summary-bar").innerHTML = [
      p1Drv ? `<div class="champ-pill">WDC Leader: <strong>${p1Drv.name}</strong> (${p1Drv.points} pts)</div>` : "",
      p1Con ? `<div class="champ-pill">WCC Leader: <strong>${p1Con.name}</strong> (${p1Con.points} pts)</div>` : "",
    ].join("");

    const wdcBody = $("wdc-tbody");
    wdcBody.innerHTML = wdc
      .map(
        (d) => `<tr class="clickable-row" data-driver-id="${d.driver_id || ""}">
          <td><strong>${d.position}</strong></td>
          <td>${d.name} <span style="color:var(--muted)">(${d.code || ""})</span></td>
          <td>${d.constructor}</td>
          <td>${d.wins}</td>
          <td><strong>${d.points}</strong></td>
        </tr>`
      )
      .join("") || `<tr><td colspan="5">No driver standings available for ${yrLabel}</td></tr>`;

    wdcBody.querySelectorAll("tr[data-driver-id]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const did = tr.dataset.driverId;
        if (did) {
          switchTab("driver");
          loadDriverPassport(did);
        }
      });
    });

    $("wcc-tbody").innerHTML = wcc
      .map(
        (c) => `<tr>
          <td><strong>${c.position}</strong></td>
          <td>${c.name}</td>
          <td>${c.wins}</td>
          <td><strong>${c.points}</strong></td>
        </tr>`
      )
      .join("") || `<tr><td colspan="4">${standData.note || "No constructor standings available"}</td></tr>`;
  }

  function renderCalendar(year, events) {
    $("cal-year").textContent = year;
    const calGrid = $("calendar-grid");
    calGrid.innerHTML = events
      .map(
        (ev) => `<div class="cal-card" data-round="${ev.round}">
          <div class="cal-round">ROUND ${ev.round} &bull; ${ev.event_date}</div>
          <div class="cal-name">${ev.event_name}</div>
          <div class="cal-meta">${ev.location}, ${ev.country} &bull; ${ev.event_format}</div>
        </div>`
      )
      .join("");
    calGrid.querySelectorAll(".cal-card").forEach((card) => {
      card.addEventListener("click", () => {
        $("sel-year").value = year;
        $("sel-gp").value = card.dataset.round;
        $("sel-session").value = "Race";
        switchTab("track");
        loadSessionReplay(year, card.dataset.round, "Race");
      });
    });
  }

  // ---------------- DATE FINDER ----------------
  async function findRacesByDate() {
    const dt = $("inp-date").value;
    if (!dt) return;
    try {
      const data = await apiJson(`/api/races-by-date?date=${encodeURIComponent(dt)}`);
      const box = $("date-results");
      if (!data.matches || !data.matches.length) {
        box.innerHTML = `<div class="panel-hint">No Formula 1 races found within 14 days of ${dt}.</div>`;
      } else {
        box.innerHTML = data.matches
          .map(
            (m) => `<div class="date-item">
              <div>
                <strong>${m.year} ${m.event_name}</strong>
                <div class="cal-meta">${m.event_date} &bull; ${m.location}, ${m.country} ${m.exact_match ? " (Exact Weekend)" : ` (${m.days_diff}d away)`}</div>
              </div>
              <button class="btn btn-primary btn-sm" data-yr="${m.year}" data-rnd="${m.round}">Load Race</button>
            </div>`
          )
          .join("");
        box.querySelectorAll("button").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const yr = Number(btn.dataset.yr);
            const rnd = btn.dataset.rnd;
            $("date-modal").classList.add("hidden");
            $("sel-year").value = yr;
            await loadSchedule(yr);
            $("sel-gp").value = rnd;
            $("sel-session").value = "Race";
            switchTab("track");
            loadSessionReplay(yr, rnd, "Race");
          });
        });
      }
      $("date-modal").classList.remove("hidden");
    } catch (err) {
      alert(`Date search failed: ${err.message}`);
    }
  }

  // ---------------- SESSION REPLAY LOADER ----------------
  async function loadSessionReplay(year, gp, sessionType) {
    state.playing = false;
    $("btn-play").textContent = "Play";
    showLoading(true, `Loading ${year} Round/GP "${gp}" — ${sessionType}...`);

    try {
      const replay = await apiJson(`/api/session/replay?year=${year}&gp=${encodeURIComponent(gp)}&session=${encodeURIComponent(sessionType)}`);
      const pace = await apiJson(`/api/session/pace-summary?year=${year}&gp=${encodeURIComponent(gp)}&session=${encodeURIComponent(sessionType)}`).catch(() => null);

      state.replay = replay;
      state.paceSummary = pace;
      state.playheadSec = 0;
      state.selectedDriver = replay.drivers[0]?.code || null;
      state.timingRowMap.clear();
      $("timing-tbody").innerHTML = "";

      setupReplayUI(replay);
      renderReplayFrame(true);
      renderRadioAndRC();
      renderStrategyTab();
      renderSeasonTab();

      // Sync championship explorer to loaded race's year/round & fetch real race footage asynchronously
      $("sel-champ-year").value = replay.meta.year;
      loadChampionshipStandings(replay.meta.year, replay.meta.round || null);
      loadSessionFootage(replay.meta.year, replay.meta.event_name, replay.meta.session_name);

      // Pre-populate Alpha/Beta/Delta drivers & run initial comparison
      if (replay.drivers.length >= 2) {
        $("abd-drv-a").value = replay.drivers[0].code;
        $("abd-drv-b").value = replay.drivers[1].code;
        populateLapSelect("abd-drv-a", "abd-lap-a");
        populateLapSelect("abd-drv-b", "abd-lap-b");
        runAlphaBetaDelta();
      }
    } catch (err) {
      alert(`Could not load session: ${err.message}`);
    } finally {
      showLoading(false);
    }
  }

  function setupReplayUI(r) {
    const m = r.meta;
    $("session-banner").textContent = `${m.year} ${m.event_name} — ${m.session_name} (${m.max_laps} laps)`;
    $("hud-event").textContent = `${m.year} ${m.event_name}`;

    const scrub = $("replay-scrubber");
    scrub.min = 0;
    scrub.max = Math.floor(m.duration_sec);
    scrub.value = 0;

    // Scrubber markers for SC/VSC/Red flags
    const markersDiv = $("scrubber-markers");
    markersDiv.innerHTML = (r.key_events || [])
      .map((ev) => {
        const pct = Math.max(0, Math.min(100, (ev.t / Math.max(1, m.duration_sec)) * 100));
        return `<div class="scrubber-marker" style="left:${pct}%" title="${ev.label} @ ${fmtTime(ev.t)}"></div>`;
      })
      .join("");

    // Jump to lap dropdown
    const jumpSel = $("sel-jump-lap");
    jumpSel.innerHTML = `<option value="">Jump to Lap...</option>`;
    for (let l = 1; l <= m.max_laps; l++) {
      const opt = document.createElement("option");
      opt.value = l;
      opt.textContent = `Lap ${l}`;
      jumpSel.appendChild(opt);
    }

    // Radio filter, HUD driver switcher & ABD driver selects
    const radioSel = $("sel-radio-filter");
    radioSel.innerHTML = `<option value="ALL">All Drivers</option>`;
    const hudSel = $("sel-hud-driver");
    hudSel.innerHTML = "";
    const drvA = $("abd-drv-a");
    const drvB = $("abd-drv-b");
    drvA.innerHTML = "";
    drvB.innerHTML = "";

    r.drivers.forEach((d) => {
      const o1 = new Option(`${d.code} — ${d.name}`, d.code);
      const oHud = new Option(`${d.code} — ${d.name}`, d.code);
      const o2 = new Option(`${d.code} (${d.team})`, d.code);
      const o3 = new Option(`${d.code} (${d.team})`, d.code);
      radioSel.add(o1);
      hudSel.add(oHud);
      drvA.add(o2);
      drvB.add(o3);
    });
    if (state.selectedDriver) hudSel.value = state.selectedDriver;
  }

  function playVideoUrl(url, kind = "auto") {
    const wrap = $("footage-player-wrap");
    const iframe = $("footage-iframe");
    const localVid = $("footage-local-video");
    wrap.classList.remove("hidden");

    const ytMatch = url.match(/(?:youtube\.com\/(?:watch\?v=|live\/|embed\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/);
    if (kind === "youtube" || ytMatch) {
      const vid = ytMatch ? ytMatch[1] : url;
      localVid.pause();
      localVid.classList.add("hidden");
      iframe.classList.remove("hidden");
      iframe.src = vid.startsWith("http") ? vid : `https://www.youtube-nocookie.com/embed/${vid}?rel=0`;
    } else {
      iframe.classList.add("hidden");
      iframe.src = "";
      localVid.classList.remove("hidden");
      localVid.src = url;
      localVid.play().catch(() => {});
    }
  }

  function playCustomStreamUrl() {
    const url = $("inp-stream-url").value.trim();
    if (!url) return;
    playVideoUrl(url);
  }

  function renderFootageClips(videos) {
    const tabsBox = $("footage-tabs");
    state.footageVideos = videos || [];
    if (!state.footageVideos.length) {
      tabsBox.innerHTML = `<span class="panel-hint">No embeddable clips matched. Try searching above, pasting a YouTube/MP4 URL, or Load Local Video.</span>`;
      return;
    }
    tabsBox.innerHTML = state.footageVideos
      .map((v, idx) => {
        const cat = v.category || "CLIP";
        const isFull = cat.includes("FULL") || cat.includes("LIVE");
        return `<button class="footage-chip ${idx === 0 ? "active" : ""}" data-idx="${idx}" title="${v.channel || ""} (${v.duration || ""})">
          <span class="footage-cat ${isFull ? "footage-cat-full" : ""}">${cat}</span>${v.title.slice(0, 44)}${v.title.length > 44 ? "…" : ""} ${v.duration ? `[${v.duration}]` : ""}
        </button>`;
      })
      .join("");

    const playClip = (idx) => {
      const v = state.footageVideos[idx];
      if (!v) return;
      tabsBox.querySelectorAll(".footage-chip").forEach((b, i) => b.classList.toggle("active", i === idx));
      playVideoUrl(v.embed_url, "youtube");
    };
    tabsBox.querySelectorAll(".footage-chip").forEach((btn) => {
      btn.addEventListener("click", () => playClip(Number(btn.dataset.idx)));
    });
    playClip(0);
  }

  async function searchFootageAction() {
    const q = $("inp-footage-search").value.trim();
    if (!q) return;
    $("footage-tabs").innerHTML = `<span class="panel-hint">Searching YouTube for "${q}"...</span>`;
    try {
      const data = await apiJson(`/api/footage/search?q=${encodeURIComponent(q)}`);
      renderFootageClips(data.videos || []);
    } catch {
      $("footage-tabs").innerHTML = `<span class="panel-hint">Video search failed. Try pasting a direct URL.</span>`;
    }
  }

  async function loadSessionFootage(year, eventName, sessionName) {
    const tabsBox = $("footage-tabs");
    tabsBox.innerHTML = `<span class="panel-hint">Searching official Formula 1 full-race replays, live streams &amp; highlights...</span>`;
    $("lnk-yt-search").href = `https://www.youtube.com/results?search_query=Formula+1+${year}+${encodeURIComponent(eventName)}+Full+Race`;
    $("lnk-f1tv").href = `https://f1tv.formula1.com/search?q=${year}%20${encodeURIComponent(eventName)}`;

    try {
      const data = await apiJson(
        `/api/session/footage?year=${year}&gp=${encodeURIComponent(eventName)}&session=${encodeURIComponent(sessionName)}`
      );
      if (data.youtube_search_url) $("lnk-yt-search").href = data.youtube_search_url;
      if (data.f1tv_url) $("lnk-f1tv").href = data.f1tv_url;
      renderFootageClips(data.videos || []);
    } catch {
      tabsBox.innerHTML = `<span class="panel-hint">Could not fetch footage list. Use Search, YouTube Live / F1 TV, or Load Local Video.</span>`;
    }
  }

  function jumpToLap(targetLap) {
    if (!state.replay) return;
    const r = state.replay;
    const leaderCode = r.drivers[0]?.code;
    const frames = r.frames[leaderCode];
    if (!frames) return;
    const idx = frames.lap.findIndex((l) => l >= targetLap);
    if (idx >= 0) {
      seekSeconds(r.timestamps[idx]);
    }
  }

  function syncVideoToReplay(action) {
    if (!$("chk-sync-video").checked) return;
    const vid = $("footage-local-video");
    if (!vid || vid.classList.contains("hidden") || !vid.src) return;
    const offset = Number($("inp-video-offset").value) || 0;
    const targetT = Math.max(0, state.playheadSec + offset);
    if (action === "seek" && Number.isFinite(vid.duration)) {
      vid.currentTime = Math.min(vid.duration, targetT);
    } else if (action === "play") {
      if (Number.isFinite(vid.duration)) vid.currentTime = Math.min(vid.duration, targetT);
      vid.playbackRate = Math.min(4, Math.max(0.5, state.speedMult));
      vid.play().catch(() => {});
    } else if (action === "pause") {
      vid.pause();
    }
  }

  function seekSeconds(sec) {
    if (!state.replay) return;
    state.playheadSec = Math.max(0, Math.min(state.replay.meta.duration_sec, sec));
    $("replay-scrubber").value = Math.floor(state.playheadSec);
    renderReplayFrame(true);
    if ($("chk-sync-radio").checked) renderRadioAndRC();
    syncVideoToReplay("seek");
  }

  function togglePlay() {
    if (!state.replay) return;
    state.playing = !state.playing;
    $("btn-play").textContent = state.playing ? "Pause" : "Play";
    if (state.playing) {
      state.lastRafTs = null;
      syncVideoToReplay("play");
      requestAnimationFrame(replayLoop);
    } else {
      syncVideoToReplay("pause");
    }
  }

  function replayLoop(ts) {
    if (!state.playing || !state.replay) return;
    if (state.lastRafTs != null) {
      const dtReal = Math.min(0.1, (ts - state.lastRafTs) / 1000);
      state.playheadSec += dtReal * state.speedMult;
      if (state.playheadSec >= state.replay.meta.duration_sec) {
        state.playheadSec = state.replay.meta.duration_sec;
        state.playing = false;
        $("btn-play").textContent = "Play";
      }
      $("replay-scrubber").value = Math.floor(state.playheadSec);
    }
    state.lastRafTs = ts;
    const shouldUpdateDom = ts - state.lastDomTick > 180;
    if (shouldUpdateDom) state.lastDomTick = ts;
    renderReplayFrame(shouldUpdateDom);
    if (shouldUpdateDom && $("chk-sync-radio").checked) renderRadioAndRC();
    if (state.playing) requestAnimationFrame(replayLoop);
  }

  function getInterpolatedCars(r, tSec) {
    const dt = r.meta.dt || 1.0;
    const maxIdx = r.timestamps.length - 1;
    const exact = tSec / dt;
    const i0 = Math.max(0, Math.min(maxIdx, Math.floor(exact)));
    const i1 = Math.max(0, Math.min(maxIdx, i0 + 1));
    const alpha = exact - i0;

    const lerp = (a, b) => (a != null && b != null ? a + (b - a) * alpha : a);

    const cars = r.drivers.map((drv) => {
      const f = r.frames[drv.code];
      const act = f.active[i0] === 1;
      return {
        ...drv,
        active: act,
        x: act ? lerp(f.x[i0], f.x[i1]) : null,
        y: act ? lerp(f.y[i0], f.y[i1]) : null,
        speed: Math.round(lerp(f.speed[i0], f.speed[i1]) || 0),
        rpm: Math.round(lerp(f.rpm[i0], f.rpm[i1]) || 0),
        gear: f.gear[i0],
        throttle: Math.round(lerp(f.throttle[i0], f.throttle[i1]) || 0),
        brake: f.brake[i0],
        drs: f.drs[i0],
        lap: f.lap[i0],
        pos: f.pos[i0],
        gap: f.gap[i0],
        interval: f.interval[i0],
        compound: f.compound[i0],
        tyreAge: f.tyre_age[i0],
        inPit: f.in_pit[i0] === 1,
        pits: f.pits[i0],
        fuelKg: lerp(f.fuel_kg[i0], f.fuel_kg[i1]),
        fuelPct: lerp(f.fuel_pct[i0], f.fuel_pct[i1]),
        lastLap: f.last_lap[i0],
        bestLap: f.best_lap[i0],
        s1: f.s1[i0],
        s2: f.s2[i0],
        s3: f.s3[i0],
      };
    });
    cars.sort((a, b) => a.pos - b.pos);
    return { cars, frameIdx: i0 };
  }

  function getWeatherAt(r, tSec) {
    if (!r.weather || !r.weather.length) return null;
    let chosen = r.weather[0];
    for (const w of r.weather) {
      if (w.t <= tSec) chosen = w;
      else break;
    }
    return chosen;
  }

  function renderReplayFrame(updateDom = true) {
    const r = state.replay;
    if (!r) {
      window.ApexCharts.drawTrackMap($("canvas-track"), null, []);
      return;
    }

    const { cars, frameIdx } = getInterpolatedCars(r, state.playheadSec);
    const flagCode = String(r.track_status[frameIdx] || "1");
    const weather = getWeatherAt(r, state.playheadSec);

    state.trackHits = window.ApexCharts.drawTrackMap($("canvas-track"), r.track, cars, {
      selectedCode: state.selectedDriver,
      flagStatus: flagCode,
      showCorners: $("chk-corners").checked,
      showDrs: $("chk-drs").checked,
      showLabels: $("chk-labels").checked,
      weather,
    });

    if (!updateDom) return;

    // Status strip
    const leaderLap = cars[0]?.lap || 1;
    $("hud-lap").textContent = `${leaderLap} / ${r.meta.max_laps}`;
    $("hud-time").textContent = fmtTime(state.playheadSec);
    if (weather) {
      $("hud-air").textContent = weather.air_temp != null ? `${weather.air_temp}°C` : "—";
      $("hud-track-temp").textContent = weather.track_temp != null ? `${weather.track_temp}°C` : "—";
      $("hud-wind").textContent = weather.wind_speed != null ? `${weather.wind_speed} m/s` : "—";
      $("hud-rain").textContent = weather.rainfall ? "WET" : "DRY";
    }

    const flagMap = {
      "1": ["TRACK CLEAR", "flag-green"],
      "2": ["YELLOW FLAG", "flag-yellow"],
      "4": ["SAFETY CAR", "flag-sc"],
      "5": ["RED FLAG", "flag-red"],
      "6": ["VIRTUAL SAFETY CAR", "flag-sc"],
      "7": ["VSC ENDING", "flag-yellow"],
    };
    const [fText, fCls] = flagMap[flagCode] || ["TRACK CLEAR", "flag-green"];
    const fp = $("flag-pill");
    fp.textContent = fText;
    fp.className = `flag-pill ${fCls}`;

    // Helper to look up championship points for a driver & constructor
    const champ = r.championship || {};
    const wdcByCode = champ.wdc_by_code || {};
    const wdcByName = champ.wdc_by_name || {};
    const wccList = champ.wcc_list || [];
    const getWdcInfo = (drv) =>
      wdcByCode[(drv.code || "").toUpperCase()] || wdcByName[(drv.name || "").toLowerCase()] || null;
    const getWccInfo = (teamName) => {
      const tl = (teamName || "").toLowerCase();
      return wccList.find((w) => tl.includes(w.name.toLowerCase()) || w.name.toLowerCase().includes(tl)) || null;
    };

    // Timing tower (in-place DOM updates so clicking rows never fails during playback)
    const tbody = $("timing-tbody");
    cars.forEach((c, idx) => {
      const gapStr = c.pos === 1 ? "LEADER" : c.gap != null ? `+${c.gap.toFixed(1)}s` : "—";
      const intVal = c.interval;
      const intStr = c.pos === 1 ? "—" : intVal != null ? `+${intVal.toFixed(1)}s` : "—";
      const intCls = intVal != null && intVal < 1.0 && c.pos > 1 ? "drs-threat" : "";
      const s1Cls = c.s1 && r.meta.best_s1 && Math.abs(c.s1 - r.meta.best_s1) < 0.002 ? "sec-purple" : "";
      const s2Cls = c.s2 && r.meta.best_s2 && Math.abs(c.s2 - r.meta.best_s2) < 0.002 ? "sec-purple" : "";
      const s3Cls = c.s3 && r.meta.best_s3 && Math.abs(c.s3 - r.meta.best_s3) < 0.002 ? "sec-purple" : "";
      const selCls = c.code === state.selectedDriver ? "selected" : "";
      const pitHtml = c.inPit ? `<span class="pit-tag">IN PIT</span>` : String(c.pits);
      const wdcInfo = getWdcInfo(c);
      const wdcStr = wdcInfo ? `${wdcInfo.points}` : "—";

      let rowObj = state.timingRowMap.get(c.code);
      if (!rowObj) {
        const tr = document.createElement("tr");
        tr.dataset.code = c.code;
        tr.innerHTML = `
          <td><strong></strong></td>
          <td><div class="drv-cell"><span class="team-stripe" style="background:${c.color}"></span>${c.code}</div></td>
          <td></td>
          <td></td>
          <td><span class="tyre-badge"></span></td>
          <td></td>
          <td></td>
          <td><span></span>/<span></span>/<span></span></td>
          <td></td>
          <td></td>
        `;
        const cells = tr.children;
        rowObj = {
          tr,
          posEl: cells[0].firstElementChild,
          gapEl: cells[2],
          intEl: cells[3],
          tyreEl: cells[4].firstElementChild,
          fuelEl: cells[5],
          lastEl: cells[6],
          s1El: cells[7].children[0],
          s2El: cells[7].children[1],
          s3El: cells[7].children[2],
          ptsEl: cells[8],
          pitEl: cells[9],
        };
        state.timingRowMap.set(c.code, rowObj);
      }

      rowObj.tr.className = selCls;
      rowObj.posEl.textContent = c.pos;
      rowObj.gapEl.textContent = gapStr;
      rowObj.intEl.className = intCls;
      rowObj.intEl.textContent = intStr;
      rowObj.tyreEl.className = `tyre-badge comp-${c.compound}`;
      rowObj.tyreEl.textContent = `${c.compound} ${c.tyreAge}L`;
      rowObj.fuelEl.textContent = c.fuelKg != null ? `${c.fuelKg.toFixed(1)}kg` : "—";
      rowObj.lastEl.textContent = fmtLapTime(c.lastLap);
      rowObj.s1El.className = s1Cls;
      rowObj.s1El.textContent = c.s1 ? c.s1.toFixed(1) : "-";
      rowObj.s2El.className = s2Cls;
      rowObj.s2El.textContent = c.s2 ? c.s2.toFixed(1) : "-";
      rowObj.s3El.className = s3Cls;
      rowObj.s3El.textContent = c.s3 ? c.s3.toFixed(1) : "-";
      rowObj.ptsEl.textContent = wdcStr;
      if (rowObj.pitEl.innerHTML !== pitHtml) rowObj.pitEl.innerHTML = pitHtml;
      if (tbody.children[idx] !== rowObj.tr) {
        tbody.insertBefore(rowObj.tr, tbody.children[idx] || null);
      }
    });

    // Selected car HUD
    const sel = cars.find((c) => c.code === state.selectedDriver) || cars[0];
    if (sel) {
      $("sel-hud-driver").value = sel.code;
      $("hud-drv-title").textContent = `${sel.code} — ${sel.name} (P${sel.pos})`;
      $("hud-drv-engine").textContent = `PU: ${sel.engine}`;
      const selWdc = getWdcInfo(sel);
      const selWcc = getWccInfo(sel.team);
      $("hud-drv-wdc").textContent = selWdc ? `WDC P${selWdc.position} (${selWdc.points} pts)` : "WDC —";
      $("hud-drv-wcc").textContent = selWcc ? `WCC P${selWcc.position} (${selWcc.points} pts)` : "WCC —";
      $("hud-speed").innerHTML = `${sel.speed} <small>km/h</small>`;
      $("hud-rpm").textContent = sel.rpm.toLocaleString();
      $("bar-rpm").style.width = `${Math.min(100, (sel.rpm / 13500) * 100)}%`;
      $("hud-gear").textContent = sel.gear > 0 ? `G${sel.gear}` : "N";
      const drsOpen = [10, 12, 14].includes(sel.drs);
      $("hud-drs").textContent = drsOpen ? "OPEN" : "CLOSED";
      $("hud-drs").style.color = drsOpen ? "var(--green)" : "var(--muted)";
      $("hud-thr").textContent = `${sel.throttle}%`;
      $("bar-thr").style.width = `${Math.min(100, sel.throttle)}%`;
      $("hud-brk").textContent = `${sel.brake}%`;
      $("bar-brk").style.width = `${Math.min(100, sel.brake)}%`;
      $("hud-tyre").textContent = `${sel.compound} (${sel.tyreAge} laps)`;
      $("hud-fuel").textContent = sel.fuelKg != null ? `${sel.fuelKg.toFixed(1)} kg (${sel.fuelPct.toFixed(0)}%)` : "—";
      $("bar-fuel").style.width = `${Math.min(100, sel.fuelPct || 0)}%`;
    }
  }

  function renderRadioAndRC() {
    const r = state.replay;
    if (!r) return;
    const filterCode = $("sel-radio-filter").value;
    const syncTime = $("chk-sync-radio").checked;
    const tNow = state.playheadSec;

    // Team Radio
    const radioBox = $("radio-list");
    const tr = r.team_radio || {};
    if (!tr.available) {
      $("radio-status").textContent = "Unavailable";
      radioBox.innerHTML = `<div class="panel-hint">${tr.reason || "No OpenF1 radio clips for this session."}</div>`;
    } else {
      let msgs = tr.messages || [];
      if (filterCode !== "ALL") msgs = msgs.filter((m) => m.driver_code === filterCode);
      if (syncTime) msgs = msgs.filter((m) => m.relative_sec == null || m.relative_sec <= tNow + 5);
      $("radio-status").textContent = `${msgs.length} / ${tr.count} clips`;

      radioBox.innerHTML =
        msgs
          .slice(-30)
          .reverse()
          .map(
            (m) => `<div class="feed-item" style="border-left-color:${m.team_color}">
              <div class="feed-item-head">
                <span>${m.driver_code} — ${m.driver_name}</span>
                <span class="feed-time">${m.relative_sec != null ? fmtTime(m.relative_sec) : ""}</span>
              </div>
              <audio controls preload="none" src="${m.recording_url}"></audio>
            </div>`
          )
          .join("") || `<div class="panel-hint">No radio transmissions yet at ${fmtTime(tNow)}.</div>`;
    }

    // Race Control
    const rcBox = $("rc-list");
    let rcMsgs = r.race_control || [];
    if (syncTime) rcMsgs = rcMsgs.filter((m) => m.t == null || m.t <= tNow + 5);
    rcBox.innerHTML =
      rcMsgs
        .slice(-35)
        .reverse()
        .map((m) => {
          const cls = m.flag === "RED" ? "rc-red" : m.flag === "GREEN" ? "rc-green" : "rc-flag";
          return `<div class="feed-item ${cls}">
            <div class="feed-item-head">
              <span>${m.flag || m.category || "STEWARDS"} ${m.lap ? `• Lap ${m.lap}` : ""}</span>
              <span class="feed-time">${m.t != null ? fmtTime(m.t) : ""}</span>
            </div>
            <div>${m.message}</div>
          </div>`;
        })
        .join("") || `<div class="panel-hint">No race control messages at this timestamp.</div>`;
  }

  // ---------------- LIVE OPENF1 SNAPSHOT & LIVE TRACK MODE ----------------
  function toggleLiveAutoPoll() {
    if (state.liveTimer) {
      clearInterval(state.liveTimer);
      state.liveTimer = null;
    }
    if ($("chk-live-auto").checked) {
      state.liveTimer = setInterval(() => loadLiveFeed(true), 3000);
    }
  }

  function applyLiveSnapshotToPitWall(data) {
    if (!data || !data.live || !data.standings?.length) return;
    const s = data.session || {};
    const cShort = (c) => ({ SOFT: "S", MEDIUM: "M", HARD: "H", INTERMEDIATE: "I", WET: "W" }[(c || "").toUpperCase()] || "U");

    const drivers = data.standings.map((d) => ({
      code: d.code,
      number: d.driver_number,
      name: d.name,
      team: d.team,
      color: d.team_color,
      engine: "Live PU",
      final_pos: d.position,
    }));

    const frames = {};
    data.standings.forEach((d) => {
      const gapNum = typeof d.gap_to_leader === "number" ? d.gap_to_leader : parseFloat(d.gap_to_leader);
      const intNum = typeof d.interval === "number" ? d.interval : parseFloat(d.interval);
      frames[d.code] = {
        x: [d.x ?? null],
        y: [d.y ?? null],
        speed: [d.speed ?? 0],
        rpm: [d.rpm ?? 0],
        gear: [d.gear ?? 0],
        throttle: [d.throttle ?? 0],
        brake: [d.brake ?? 0],
        drs: [d.drs ?? 0],
        lap: [d.lap ?? 1],
        compound: [cShort(d.compound)],
        tyre_age: [d.tyre_age ?? 0],
        in_pit: [0],
        pits: [0],
        fuel_kg: [null],
        fuel_pct: [0],
        last_lap: [d.last_lap ?? null],
        best_lap: [d.best_lap ?? null],
        s1: [d.s1 ?? null],
        s2: [d.s2 ?? null],
        s3: [d.s3 ?? null],
        pos: [d.position ?? 99],
        gap: [Number.isFinite(gapNum) ? gapNum : null],
        interval: [Number.isFinite(intNum) ? intNum : null],
        active: [d.x != null && d.y != null ? 1 : 0],
      };
    });

    const w = data.weather || {};
    const livePayload = {
      meta: {
        year: s.year || 2026,
        round: null,
        event_name: `${s.country_name || s.location || "Live GP"}`,
        session_name: s.session_name || "Live",
        max_laps: Math.max(...data.standings.map((d) => d.lap || 1)),
        dt: 1,
        duration_sec: 1,
        best_s1: null,
        best_s2: null,
        best_s3: null,
      },
      track: data.track || { x: [], y: [], corners: [], drs_segments: [], rotation: 0 },
      drivers,
      timestamps: [0],
      track_status: ["1"],
      weather: [
        {
          t: 0,
          air_temp: w.air_temperature ?? null,
          track_temp: w.track_temperature ?? null,
          wind_speed: w.wind_speed ?? null,
          wind_dir: w.wind_direction ?? 0,
          rainfall: Boolean(w.rainfall),
        },
      ],
      race_control: (data.race_control || []).map((m) => ({
        t: null,
        flag: m.flag || "",
        category: m.category || "STEWARDS",
        lap: m.lap_number,
        message: m.message || "",
      })),
      team_radio: {
        available: true,
        count: (data.team_radio || []).length,
        messages: (data.team_radio || []).map((r) => ({ ...r, relative_sec: null })),
      },
      frames,
      championship: state.champData ? { wdc_by_code: {}, wdc_by_name: {}, wcc_list: state.champData.constructor_standings || [] } : {},
    };

    if (state.champData?.driver_standings) {
      for (const row of state.champData.driver_standings) {
        const info = { position: row.position, points: row.points, wins: row.wins };
        if (row.code) livePayload.championship.wdc_by_code[row.code.toUpperCase()] = info;
        if (row.name) livePayload.championship.wdc_by_name[row.name.toLowerCase()] = info;
      }
    }

    state.playing = false;
    state.replay = livePayload;
    state.playheadSec = 0;
    if (!state.selectedDriver || !frames[state.selectedDriver]) {
      state.selectedDriver = drivers[0]?.code || null;
    }
    state.timingRowMap.clear();
    $("timing-tbody").innerHTML = "";
    setupReplayUI(livePayload);
    $("session-banner").textContent = `${data.is_live_now ? "🔴 LIVE" : "LATEST SESSION"}: ${s.year || ""} ${s.country_name || ""} — ${s.session_name || ""}`;
    renderReplayFrame(true);
    renderRadioAndRC();
  }

  async function loadFullReplayFromLive() {
    const s = state.liveSnapshot?.session;
    if (!s) return;
    $("chk-live-auto").checked = false;
    toggleLiveAutoPoll();
    const yr = Number(s.year || 2026);
    const gp = s.location || s.country_name || "";
    const sess = s.session_name || "Race";
    $("sel-year").value = yr;
    await loadSchedule(yr);
    const opts = Array.from($("sel-gp").options);
    const needles = [s.country_name, s.location, s.circuit_short_name].filter(Boolean).map((x) => x.toLowerCase());
    const match = opts.find((o) => needles.some((n) => o.textContent.toLowerCase().includes(n)));
    if (match) $("sel-gp").value = match.value;
    $("sel-session").value = sess;
    loadSessionReplay(yr, match ? match.value : gp, sess);
  }

  async function loadLiveFeed(autoApplyTrack = false) {
    const drawer = $("live-drawer");
    drawer.classList.remove("hidden");
    if (!state.liveSnapshot) {
      $("live-content").innerHTML = `<div class="panel-hint">Querying OpenF1 live timing servers...</div>`;
    }
    try {
      const data = await apiJson("/api/live");
      state.liveSnapshot = data;
      if (!data.live) {
        $("live-content").innerHTML = `<div class="panel-hint">OpenF1 unavailable: ${data.error || "Unknown"}</div>`;
        return;
      }
      if (autoApplyTrack || $("chk-live-auto").checked) {
        applyLiveSnapshotToPitWall(data);
      }
      const s = data.session || {};
      const badge = data.is_live_now
        ? `<span class="flag-pill flag-red">LIVE NOW</span>`
        : `<span class="flag-pill flag-green">LATEST SESSION SNAPSHOT</span>`;
      const rows = (data.standings || [])
        .map(
          (d) => `<tr>
            <td><strong>${d.position}</strong></td>
            <td><span class="team-stripe" style="background:${d.team_color}"></span> ${d.code}</td>
            <td>${d.gap_to_leader ?? "—"}</td>
            <td>${d.interval ?? "—"}</td>
            <td>${d.compound} (${d.tyre_age ?? "-"}L)</td>
            <td>${fmtLapTime(d.last_lap)}</td>
            <td>${fmtLapTime(d.best_lap)}</td>
            <td>${d.speed_trap ? d.speed_trap + " km/h" : "—"}</td>
          </tr>`
        )
        .join("");
      const radios = (data.team_radio || [])
        .slice(0, 6)
        .map(
          (r) => `<div class="feed-item" style="border-left-color:${r.team_color}">
            <div class="feed-item-head"><span>${r.driver_code}</span><span class="feed-time">${(r.timestamp || "").slice(11, 19)} UTC</span></div>
            <audio controls preload="none" src="${r.recording_url}"></audio>
          </div>`
        )
        .join("");

      $("live-content").innerHTML = `
        <div style="display:flex;align-items:center;gap:12px;margin-bottom:10px;flex-wrap:wrap;">
          ${badge}
          <strong>${s.year || ""} ${s.country_name || ""} — ${s.session_name || ""}</strong>
          <span class="panel-hint">Air ${data.weather?.air_temperature ?? "-"}°C | Track ${data.weather?.track_temperature ?? "-"}°C</span>
        </div>
        <div style="display:grid;grid-template-columns:1.5fr 1fr;gap:12px;">
          <div class="table-scroll" style="max-height:260px;">
            <table class="data-table">
              <thead><tr><th>P</th><th>DRV</th><th>GAP</th><th>INT</th><th>TYRE</th><th>LAST</th><th>BEST</th><th>TRAP</th></tr></thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
          <div class="feed-list">${radios || "<div class='panel-hint'>No recent radio clips</div>"}</div>
        </div>
      `;
    } catch (err) {
      $("live-content").innerHTML = `<div class="panel-hint">Live feed error: ${err.message}</div>`;
    }
  }

  // ---------------- ALPHA / BETA / DELTA ----------------
  function populateLapSelect(drvSelectId, lapSelectId) {
    const sel = $(lapSelectId);
    sel.innerHTML = `<option value="fastest">Fastest Lap</option>`;
    if (!state.paceSummary) return;
    const code = $(drvSelectId).value;
    const drv = state.paceSummary.drivers.find((d) => d.code === code);
    if (!drv) return;
    drv.laps.forEach((l) => {
      const opt = new Option(`Lap ${l.lap} (${fmtLapTime(l.time)})`, l.lap);
      sel.add(opt);
    });
  }

  async function runAlphaBetaDelta() {
    if (!state.replay) return;
    const m = state.replay.meta;
    const drvA = $("abd-drv-a").value;
    const drvB = $("abd-drv-b").value;
    const lapA = $("abd-lap-a").value || "fastest";
    const lapB = $("abd-lap-b").value || "fastest";
    if (!drvA || !drvB) return;

    try {
      const data = await apiJson(
        `/api/session/alpha-beta-delta?year=${m.year}&gp=${encodeURIComponent(m.round || m.event_name)}&session=${encodeURIComponent(m.session_name)}&driver_a=${drvA}&driver_b=${drvB}&lap_a=${lapA}&lap_b=${lapB}`
      );
      state.abdData = data;
      const colA = state.replay.drivers.find((d) => d.code === drvA)?.color || "#00e5ff";
      const colB = state.replay.drivers.find((d) => d.code === drvB)?.color || "#ff5c5c";
      data._colA = colA;
      data._colB = colB;

      $("abd-summary").innerHTML = `
        <span style="color:${colA}"><strong>${drvA}</strong> Lap ${data.driver_a.lap_number}: ${fmtLapTime(data.driver_a.lap_time)} (${data.driver_a.compound})</span>
        <span style="color:${colB}"><strong>${drvB}</strong> Lap ${data.driver_b.lap_number}: ${fmtLapTime(data.driver_b.lap_time)} (${data.driver_b.compound})</span>
        <span>Final &Delta;t: <strong>${data.delta_time[data.delta_time.length - 1]?.toFixed(3)}s</strong></span>
      `;
      renderAbdCharts();
    } catch (err) {
      $("abd-summary").innerHTML = `<span style="color:#ff5c5c">Comparison error: ${err.message}</span>`;
    }
  }

  function handleAbdHover(ev, canvas) {
    if (!state.abdData) return;
    const rect = canvas.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left - 48) / Math.max(40, rect.width - 64)));
    state.abdHoverIdx = Math.round(frac * (state.abdData.distance.length - 1));
    renderAbdCharts();
  }

  function renderAbdCharts() {
    const d = state.abdData;
    if (!d) return;
    const colA = d._colA;
    const colB = d._colB;
    const da = d.driver_a.code;
    const db = d.driver_b.code;
    const hIdx = state.abdHoverIdx;

    window.ApexCharts.drawMultiLineChart(
      $("canvas-delta"),
      [
        { label: "Δt (s)", data: d.delta_time, color: "#00e5ff", width: 2 },
      ],
      d.distance,
      { zeroLine: true, yDecimals: 3, xUnit: "m", hoverIdx: hIdx }
    );

    window.ApexCharts.drawMultiLineChart(
      $("canvas-alpha"),
      [
        { label: `${da} α (°)`, data: d.a.alpha, color: colA, width: 1.8 },
        { label: `${db} α (°)`, data: d.b.alpha, color: colB, width: 1.8, dashed: true },
      ],
      d.distance,
      { zeroLine: true, yDecimals: 1, xUnit: "m", hoverIdx: hIdx }
    );

    window.ApexCharts.drawMultiLineChart(
      $("canvas-beta"),
      [
        { label: `${da} β (°)`, data: d.a.beta, color: colA, width: 1.8 },
        { label: `${db} β (°)`, data: d.b.beta, color: colB, width: 1.8, dashed: true },
      ],
      d.distance,
      { zeroLine: true, yDecimals: 1, xUnit: "m", hoverIdx: hIdx }
    );

    window.ApexCharts.drawMultiLineChart(
      $("canvas-speed"),
      [
        { label: `${da} Speed`, data: d.a.speed, color: colA, width: 2 },
        { label: `${db} Speed`, data: d.b.speed, color: colB, width: 2, dashed: true },
      ],
      d.distance,
      { yDecimals: 0, xUnit: "m", hoverIdx: hIdx }
    );

    window.ApexCharts.drawMultiLineChart(
      $("canvas-pedals"),
      [
        { label: `${da} Thr%`, data: d.a.throttle, color: "#22c55e", width: 1.6 },
        { label: `${db} Thr%`, data: d.b.throttle, color: "#86efac", width: 1.4, dashed: true },
        { label: `${da} Brk%`, data: d.a.brake, color: "#ef4444", width: 1.5 },
      ],
      d.distance,
      { yMin: 0, yMax: 105, yDecimals: 0, xUnit: "m", hoverIdx: hIdx }
    );

    window.ApexCharts.drawMiniSectorsTrack($("canvas-dominance"), d.mini_sectors, da, colA, db, colB);
    window.ApexCharts.drawFrictionCircle(
      $("canvas-gg"),
      d.a.lat_g,
      d.a.long_g,
      colA,
      d.b.lat_g,
      d.b.long_g,
      colB,
      da,
      db
    );
  }

  // ---------------- STRATEGY, TYRE DEG & FUEL ----------------
  function renderStrategyTab() {
    const r = state.replay;
    if (!r || !r.strategy) return;

    // Stint Gantt
    const gantt = $("stint-gantt");
    const maxLaps = Math.max(1, r.meta.max_laps);
    const byDrv = {};
    for (const s of r.strategy.stints) {
      if (!byDrv[s.code]) byDrv[s.code] = [];
      byDrv[s.code].push(s);
    }

    gantt.innerHTML = r.drivers
      .map((d) => {
        const stints = byDrv[d.code] || [];
        const segs = stints
          .map((s) => {
            const wPct = ((s.laps_count / maxLaps) * 100).toFixed(2);
            const degTxt = s.deg_slope_s_per_lap != null ? ` (${s.deg_slope_s_per_lap >= 0 ? "+" : ""}${s.deg_slope_s_per_lap}s/L)` : "";
            return `<div class="gantt-seg" style="width:${wPct}%;background:${s.compound_color}" title="${s.compound} L${s.lap_start}-${s.lap_end}${degTxt}">${s.compound[0]} ${s.laps_count}L</div>`;
          })
          .join("");
        return `<div class="gantt-row"><div class="gantt-label" style="color:${d.color}">${d.code}</div><div class="gantt-track">${segs}</div></div>`;
      })
      .join("");

    // Degradation chart
    const filterMode = $("deg-drv-filter").value;
    const top5 = r.drivers.slice(0, 5).map((d) => d.code);
    window.ApexCharts.drawDegradationChart(
      $("canvas-deg"),
      r.strategy.degradation,
      filterMode === "TOP5" ? top5 : null
    );

    // Fuel chart (sampled over timestamps for top 4 drivers)
    const step = Math.max(1, Math.floor(r.timestamps.length / 100));
    const xMins = [];
    for (let i = 0; i < r.timestamps.length; i += step) {
      xMins.push(Math.round(r.timestamps[i] / 60));
    }
    const fuelSeries = r.drivers.slice(0, 4).map((d) => {
      const f = r.frames[d.code];
      const arr = [];
      for (let i = 0; i < r.timestamps.length; i += step) arr.push(f.fuel_kg[i]);
      return { label: d.code, data: arr, color: d.color, width: 2 };
    });
    window.ApexCharts.drawMultiLineChart($("canvas-fuel-chart"), fuelSeries, xMins, {
      yMin: 0,
      yDecimals: 1,
      xUnit: "m",
    });

    // Interval Evolution
    const intEvo = r.strategy.interval_evolution || [];
    if (intEvo.length) {
      const allLaps = Array.from({ length: maxLaps }, (_, i) => i + 1);
      const series = intEvo.map((item) => {
        const map = new Map(item.points.map((p) => [p.lap, p.gap]));
        return {
          label: item.code,
          color: item.color,
          data: allLaps.map((l) => (map.has(l) ? map.get(l) : null)),
          width: 1.7,
        };
      });
      window.ApexCharts.drawMultiLineChart($("canvas-intervals"), series, allLaps, {
        yMin: 0,
        yDecimals: 1,
        xUnit: "L",
      });
    }
  }

  // ---------------- SEASON, SPEED TRAPS & PACE ----------------
  function renderSeasonTab() {
    const r = state.replay;
    if (r) {
      $("speedtrap-tbody").innerHTML = (r.speed_traps || [])
        .map(
          (s) => `<tr>
            <td><span class="team-stripe" style="background:${s.color}"></span> <strong>${s.code}</strong></td>
            <td>${s.team}</td>
            <td><strong>${s.speed_st ? s.speed_st + " km/h" : "—"}</strong></td>
            <td>${s.speed_fl ? s.speed_fl + " km/h" : "—"}</td>
            <td>${s.speed_i1 ? s.speed_i1 + " km/h" : "—"}</td>
            <td>${s.speed_i2 ? s.speed_i2 + " km/h" : "—"}</td>
          </tr>`
        )
        .join("");
    }
    if (state.paceSummary) {
      window.ApexCharts.drawPaceBoxPlot($("canvas-pace-box"), state.paceSummary.drivers);
    }
  }

  // ---------------- DRIVER PASSPORT & RACE FINDER ----------------
  function renderFamousDriverChips() {
    const quick = [
      ["max_verstappen", "Max Verstappen"],
      ["hamilton", "Lewis Hamilton"],
      ["leclerc", "Charles Leclerc"],
      ["norris", "Lando Norris"],
      ["alonso", "Fernando Alonso"],
      ["sainz", "Carlos Sainz"],
      ["piastri", "Oscar Piastri"],
      ["russell", "George Russell"],
      ["vettel", "Sebastian Vettel"],
      ["raikkonen", "Kimi Räikkönen"],
      ["michael_schumacher", "Michael Schumacher"],
      ["senna", "Ayrton Senna"],
    ];
    const box = $("driver-chips");
    box.innerHTML = quick
      .map(([id, name]) => `<button class="driver-chip" data-id="${id}">${name}</button>`)
      .join("");
    box.querySelectorAll(".driver-chip").forEach((b) => {
      b.addEventListener("click", () => loadDriverPassport(b.dataset.id));
    });
  }

  async function searchDriversAction() {
    const q = $("inp-driver-search").value.trim();
    const yr = $("sel-driver-year").value;
    const box = $("driver-chips");
    box.innerHTML = `<span class="panel-hint">Searching F1 driver archive...</span>`;
    try {
      const url = `/api/drivers?q=${encodeURIComponent(q)}${yr ? `&year=${yr}` : ""}`;
      const data = await apiJson(url);
      if (!data.drivers.length) {
        box.innerHTML = `<span class="panel-hint">No matching drivers found.</span>`;
        return;
      }
      box.innerHTML = data.drivers
        .slice(0, 40)
        .map(
          (d) => `<button class="driver-chip" data-id="${d.driver_id}">${d.name}${d.code ? ` (${d.code})` : ""} • ${d.nationality}</button>`
        )
        .join("");
      box.querySelectorAll(".driver-chip").forEach((b) => {
        b.addEventListener("click", () => loadDriverPassport(b.dataset.id));
      });
    } catch (err) {
      box.innerHTML = `<span class="panel-hint">Search failed: ${err.message}</span>`;
    }
  }

  async function loadDriverPassport(driverId) {
    showLoading(true, `Fetching complete race history for ${driverId}...`);
    try {
      const data = await apiJson(`/api/drivers/${encodeURIComponent(driverId)}/races`);
      const d = data.driver;
      const st = data.stats;
      state.currentDriverRaces = data.races || [];

      $("driver-passport-body").classList.remove("hidden");
      $("drv-code-badge").textContent = d.code || d.number || d.name.slice(0, 3).toUpperCase();
      $("drv-full-name").textContent = d.name;
      $("drv-meta-sub").textContent = `${d.nationality} • Born ${d.dob || "—"} • Active ${st.first_year || "?"}–${st.last_year || "?"} • Teams: ${st.teams.join(", ")}`;
      $("drv-race-count").textContent = st.starts;

      $("drv-career-stats").innerHTML = `
        <div class="cstat"><span>STARTS</span><strong>${st.starts}</strong></div>
        <div class="cstat"><span>WINS</span><strong>${st.wins}</strong></div>
        <div class="cstat"><span>PODIUMS</span><strong>${st.podiums}</strong></div>
        <div class="cstat"><span>POLES</span><strong>${st.poles}</strong></div>
        <div class="cstat"><span>POINTS</span><strong>${st.total_points}</strong></div>
      `;

      const yrs = Array.from(new Set(state.currentDriverRaces.map((r) => r.year))).sort((a, b) => b - a);
      const yrSel = $("drv-filter-year");
      yrSel.innerHTML = `<option value="ALL">All Years</option>`;
      yrs.forEach((y) => yrSel.add(new Option(y, y)));

      renderDriverRacesTable();
    } catch (err) {
      alert(`Could not load driver profile: ${err.message}`);
    } finally {
      showLoading(false);
    }
  }

  function renderDriverRacesTable() {
    const yrFilter = $("drv-filter-year").value;
    const resFilter = $("drv-filter-result").value;
    let rows = state.currentDriverRaces;
    if (yrFilter !== "ALL") rows = rows.filter((r) => String(r.year) === yrFilter);
    if (resFilter === "WINS") rows = rows.filter((r) => r.position === 1);
    if (resFilter === "PODIUMS") rows = rows.filter((r) => [1, 2, 3].includes(r.position));
    if (resFilter === "REPLAYABLE") rows = rows.filter((r) => r.can_replay);

    const tbody = $("drv-races-tbody");
    tbody.innerHTML = rows
      .map(
        (r) => `<tr>
          <td><strong>${r.year}</strong></td>
          <td>R${r.round}</td>
          <td>${r.date}</td>
          <td><strong>${r.race_name}</strong></td>
          <td>${r.circuit} (${r.country})</td>
          <td>${r.constructor}</td>
          <td>${r.grid ?? "—"}</td>
          <td><strong>${r.position_text || r.position || "—"}</strong></td>
          <td>${r.points}</td>
          <td>${r.status}</td>
          <td>${
            r.can_replay
              ? `<button class="btn btn-primary btn-sm" data-yr="${r.year}" data-rnd="${r.round}">View Race</button>`
              : `<span class="panel-hint">Pre-2018</span>`
          }</td>
        </tr>`
      )
      .join("");

    tbody.querySelectorAll("button[data-yr]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const yr = Number(btn.dataset.yr);
        const rnd = btn.dataset.rnd;
        $("sel-year").value = yr;
        await loadSchedule(yr);
        $("sel-gp").value = rnd;
        $("sel-session").value = "Race";
        switchTab("track");
        loadSessionReplay(yr, rnd, "Race");
      });
    });
  }

  document.addEventListener("DOMContentLoaded", initSelectors);
})();

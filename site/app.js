// coplanla home: one search box (places or keywords), a map, and an upcoming list.
// No AI, no accounts. Selection lives in the URL so any view can be shared:
//   ?place=Name,Other%20Name        one or more places
//   ?near=34.1612,-118.4676,3       a spot and a radius in miles
(async function () {
  const C = window.Civic, esc = C.esc, cfg = window.CIVICLA_CONFIG || {};
  const [projects, events, geo, placesFC, aliases, corridorDefs] = await Promise.all([
    C.getJSON("data/projects.json"), C.getJSON("data/events.json"), C.getJSON("data/map.geojson"),
    C.getJSON("data/places.geojson"), C.getJSON("data/aliases.json"), C.getJSON("data/corridors.json"),
  ]);
  const P = C.placeIndex(placesFC, aliases);

  // Search tip: two places picked at random from a wide mix across the county, so no
  // area is singled out. Names come from data/example_places.json (checked at build time).
  C.getJSON("data/example_places.json").then(pool => {
    const ok = pool.filter(n => P.byName(n));
    if (ok.length < 2) return;
    const a = ok[Math.floor(Math.random() * ok.length)];
    let b = a; while (b === a) b = ok[Math.floor(Math.random() * ok.length)];
    document.getElementById("hint").textContent = `Try “${a} and ${b}” — places, freeways, lines and streets all work.`;
  }).catch(() => {});
  const byId = Object.fromEntries(projects.map(p => [p.id, p]));

  const S = C.makeSearch(projects, P, corridorDefs);
  const resolveCorridor = S.resolveCorridor, classify = S.classify;
  const now = new Date();
  const upcoming = C.upcomingOf(events);
  // Agency meetings (neighborhood councils and others) load after the page; they only add to a place's view.
  let ncMeetings = [];
  C.getJSON("data/meetings.json").then(m => { ncMeetings = C.upcomingOf(m.filter(x => x.nc && x.place)); render(); }).catch(() => {});

  // ---------- state ----------
  const state = { places: [], near: null, notes: [], unknown: [], text: "", on: [] };
  function readURL() {
    const u = new URLSearchParams(location.search);
    const pl = u.get("place"), nr = u.get("near");
    if (pl) {
      const r = P.parse(pl.split(",").join(" and "), true);
      Object.assign(state, { places: r.found, unknown: r.unknown, notes: r.notes });
    }
    const on = u.get("on");
    if (on) state.on = on.split(",").map(resolveCorridor).filter(Boolean);
    if (nr) {
      const [lat, lng, mi] = nr.split(",").map(Number);
      if ([lat, lng, mi].every(Number.isFinite)) state.near = { center: [lng, lat], mi };
    }
  }
  function writeURL() {
    const u = new URLSearchParams();
    if (state.places.length) u.set("place", state.places.map(f => f.properties.name).join(","));
    if (state.on.length) u.set("on", state.on.map(c => c.key).join(","));
    if (state.near) u.set("near", `${state.near.center[1].toFixed(5)},${state.near.center[0].toFixed(5)},${state.near.mi}`);
    history.replaceState(null, "", u.toString() ? "?" + u : location.pathname);
  }

  // ---------- wording (neutral, factual) ----------
  const tz = { timeZone: "America/Los_Angeles" };
  const day = iso => new Date(iso).toLocaleDateString("en-US", { ...tz, weekday: "short", month: "short", day: "numeric" });
  const time = C.fmt.time;
  const label = C.eventLabel;
  const when = C.fmt.when;
  const names = list => list.length <= 2 ? list.join(" and ") : list.slice(0, -1).join(", ") + " and " + list.at(-1);

  // ---------- which projects match ----------
  const selNames = () => new Set(state.places.map(f => f.properties.name));
  const matches = p => S.matches(p, state, streetsAll);
  let streetsAll = true;   // an intersection ("A and B") means both streets; fall back to either
  function whyHere(p) {
    if (state.on.length) {
      const pc = p.corridors || {};
      const hit = state.on.filter(c => (pc[c.kind] || []).includes(c.key)).map(c => c.key);
      if (hit.length && !state.places.length) return `Listed for ${hit.join(" and ")} because the project's official description names it.`;
    }
    if (state.near) return `Within ${state.near.mi} mi of the selected spot.`;
    const hit = p.places.find(x => selNames().has(x.place));
    return hit ? `Listed for ${hit.place} because: ${hit.reason}` : "";
  }

  function projectCard(p, headingId) {
    const next = upcoming.find(e => e.project_id === p.id);
    const why = whyHere(p);
    return `<div class="card-body">
      <div class="phase-row">${C.phaseIcon(p.phase, 30)}<span>${esc(p.phase || "Phase not listed")}</span></div>
      <h3${headingId ? ` id="${headingId}"` : ""}>${esc(p.name)}</h3>
      <p>${esc(p.summary)}</p>
      ${p.summary_source ? `<p class="muted small">${esc(p.summary_source)}</p>` : ""}
      ${why ? `<p class="muted">${esc(why)}</p>` : ""}
      <dl>
        <dt>Agency</dt><dd>${esc(p.agency)}</dd>
        ${p.decided_by ? `<dt>Decision by</dt><dd>${esc(p.decided_by)}</dd>` : ""}
        ${p.type ? `<dt>Type</dt><dd>${esc(p.type)}</dd>` : ""}
        ${p.completion ? `<dt>Est. completion</dt><dd>${esc(p.completion)}</dd>` : ""}
        ${corridorText(p) ? `<dt>Along</dt><dd>${esc(corridorText(p))}</dd>` : ""}
        <dt>Listed for</dt><dd>${p.mapped ? esc(p.places.map(x => x.place).join(", ")) : `<span class="muted">${esc(p.scope || "Not on the map yet")}</span>`}</dd>
      </dl>
      <p class="next">${next ? `<span class="muted">Next: ${label(next)}</span><br><b>${when(next)}</b>${next.venue ? "<br>" + esc(next.venue) : ""}`
        : `<span class="muted">No upcoming meeting found in the sources checked.</span>`}</p>
      <a class="go" href="${esc(p.official_url)}" target="_blank" rel="noopener">Official project page →</a>
    </div>`;
  }

  function corridorText(p) {
    const c = p.corridors || {};
    const all = [...(c.freeways || []), ...(c.transit || []), ...(c.streets || [])];
    return all.length > 8 ? all.slice(0, 8).join(", ") + ` and ${all.length - 8} more` : all.join(", ");
  }

  // Short version for map popups, so the map barely has to move.
  function projectPopup(p) {
    const next = upcoming.find(e => e.project_id === p.id);
    const why = whyHere(p);
    return `<div class="card-body">
      <div class="phase-row">${C.phaseIcon(p.phase, 28)}<span>${esc(p.phase || "Phase not listed")}</span></div>
      <h3>${esc(p.name)}</h3>
      ${why ? `<p class="muted">${esc(why)}</p>` : `<p class="muted">Decision by ${esc(p.decided_by)}</p>`}
      <p class="next">${next ? `<span class="muted">Next: ${label(next)}</span><br><b>${when(next)}</b>`
        : `<span class="muted">No upcoming meeting found in the sources checked.</span>`}</p>
      <a class="go" href="project.html?id=${encodeURIComponent(p.id)}">Project details →</a>
    </div>`;
  }

  // ---------- projects list ----------
  let showAll = false;
  function renderProjects(ids) {
    const list = projects.filter(p => ids.has(p.id));
    const shown = showAll ? list : list.slice(0, 6);
    document.getElementById("pcount").textContent = `· ${list.length}`;
    const nextOf = id => upcoming.find(e => e.project_id === id);
    document.getElementById("plist").innerHTML = shown.map(p => {
      const n = nextOf(p.id);
      const where = p.mapped ? (p.places.length > 2 ? `${p.places.slice(0, 2).map(x => x.place).join(", ")} +${p.places.length - 2}` : p.places.map(x => x.place).join(", ")) : (p.scope || "");
      return `<li><a class="pcard" href="project.html?id=${encodeURIComponent(p.id)}">
        <span class="pc-body">
          <span class="pc-kind">${C.phaseIcon(p.phase, 22)}<span>${esc([p.mode, p.phase].filter(Boolean).join(" · "))}</span></span>
          <b class="pc-title">${esc(p.name)}</b>
          ${where ? `<span class="pc-where">${esc(where)}</span>` : ""}
          ${n ? `<span class="pc-next ${n.kind === "comment_deadline" ? "open" : ""}">${day(n.start)} · ${label(n)}</span>` : ""}
        </span><span class="pc-go" aria-hidden="true">→</span></a></li>`;
    }).join("") || `<li class="empty">No projects match.</li>`;
    const more = document.getElementById("pmore");
    more.hidden = list.length <= 6;
    more.textContent = showAll ? "Show fewer" : `Show all ${list.length}`;
    const present = Object.keys(C.PHASES).filter(ph => list.some(p => p.phase === ph));
    document.getElementById("pkey").innerHTML = "";
    const unmapped = projects.filter(p => !p.mapped).length;
    document.getElementById("pnote").textContent = (state.places.length || state.near) && unmapped
      ? `${unmapped} more projects don't have a map area yet, so they can't be matched to a place. They appear when you search by name.` : "";
  }
  document.getElementById("pmore").addEventListener("click", () => { showAll = !showAll; render(); });

  // ---------- next dates: three large cards ----------
  // The three soonest dates, one per project where possible (no ranking of which matters more).
  function renderNext(items) {
    const picked = [], used = new Set();
    for (const e of items) if (picked.length < 3 && !used.has(e.project_id)) { picked.push(e); used.add(e.project_id); }
    for (const e of items) if (picked.length < 3 && !picked.includes(e)) picked.push(e);
    const el = document.getElementById("next");
    el.hidden = !picked.length;
    el.innerHTML = `<h2 class="sr">Next dates</h2>` + picked.map(e => {
      const d = new Date(e.start);
      return `<a class="next-card" href="project.html?id=${encodeURIComponent(e.project_id)}">
        <span class="nd"><span class="nd-m">${d.toLocaleDateString("en-US", { ...tz, month: "short" })}</span><span class="nd-d">${d.toLocaleDateString("en-US", { ...tz, day: "numeric" })}</span></span>
        <span class="nc">
          <span class="nc-when">${label(e)} · ${C.inDays(e.start).toLowerCase()}</span>
          <b class="nc-title">${esc(e.project_name)}</b>
        </span><span class="pc-go" aria-hidden="true">→</span></a>`;
    }).join("");
  }

  // ---------- render list + status line ----------
  function render() {
    streetsAll = true;
    let ids = new Set(projects.filter(matches).map(p => p.id));
    if (!ids.size && state.on.filter(c => c.kind === "streets").length > 1) {
      streetsAll = false;
      ids = new Set(projects.filter(matches).map(p => p.id));
    }
    const items = upcoming.filter(e => ids.has(e.project_id));
    renderNext(items);
    const cal = document.getElementById("calendar-download");
    if (cal) {
      cal.hidden = !items.length;
      cal.textContent = items.length === 1 ? "Save this date to your calendar" : `Save these ${items.length} dates to your calendar`;
      cal.onclick = () => CivicCalendar.download(items, "coplanla-dates", C.eventLabel);
    }
    document.getElementById("list").innerHTML = items.map(e => `
      <li><a href="project.html?id=${encodeURIComponent(e.project_id)}">
        <b class="d">${day(e.start)}</b>
        <span><b class="up-title">${esc(e.project_name)}</b><br>
          <span class="muted">${label(e)}${e.kind === "comment_deadline" ? "" : " · " + esc(when(e).split(" · ")[1] || "")}</span></span>
        <span class="arrow" aria-hidden="true">→</span>
      </a></li>`).join("")
      || `<li class="empty">No upcoming meeting found in the sources checked${state.places.length || state.near ? " for this area" : ""}.</li>`;

    const ncBox = document.getElementById("nc-box");
    if (ncBox) {
      const sel = selNames();
      const mine = ncMeetings.filter(m => sel.has(m.place)).slice(0, 4);
      ncBox.hidden = !state.places.length;
      ncBox.innerHTML = !state.places.length ? "" : `<h3>Neighborhood council</h3>` + (mine.length
        ? `<ul>${mine.map(m => `<li><a href="${esc(m.agenda_url || "calendar.html?show=nc")}" target="_blank" rel="noopener">
            <b class="d">${day(m.start)}</b><span><b class="up-title">${esc(m.body)}</b><br>
            <span class="muted">${esc(C.fmt.hours(m))}${m.venue ? " · " + esc(m.venue) : ""}</span></span><span class="arrow" aria-hidden="true">↗</span></a></li>`).join("")}</ul>`
        : `<p class="muted">No neighborhood council meeting posted for ${esc(names([...sel]))} yet. Councils post agendas a few days ahead.</p>`)
        + `<a class="small-link" href="calendar.html?q=${encodeURIComponent([...sel][0] || "")}">Every date for ${esc([...sel][0] || "this area")} →</a>`;
    }
    renderProjects(ids);
    const s = document.getElementById("showing");
    const parts = [];
    if (state.places.length) parts.push(`${state.on.length ? "In" : "Showing"} <b>${esc(names(state.places.map(f => f.properties.name)))}</b>`);
    if (state.on.length) {
      const st = state.on.filter(c => c.kind === "streets"), ln = state.on.filter(c => c.kind !== "streets");
      if (ln.length) parts.push(`Projects on <b>${esc(names(ln.map(c => c.label)))}</b>`);
      if (st.length) parts.push(st.length > 1
        ? (streetsAll ? `Projects at <b>${esc(names(st.map(c => c.label)))}</b>` : `No project lists all of ${esc(names(st.map(c => c.label)))}; showing projects on <b>any of them</b>`)
        : `Projects on <b>${esc(st[0].label)}</b>`);
    }
    if (state.near) parts.push(`Showing everything within <b>${state.near.mi} mi</b> of the selected spot`);
    if (state.text) parts.push(`Projects matching <b>${esc(state.text)}</b>`);
    const extra = [
      ...state.notes.map(n => esc(n)),
      ...state.unknown.map(u => `No place named “${esc(u)}”. <a href="places.html">See all places</a>`),
    ];
    s.hidden = !parts.length && !extra.length;
    s.innerHTML = (parts.length ? parts.join(" · ") + ` · <a href="./" id="clear">Clear</a>` : "")
      + extra.map(x => `<br><span class="muted">${x}</span>`).join("");
    drawSelection(ids);
  }

  // ---------- map ----------
  let map = null, openPopup = null;
  const mapEl = document.getElementById("map");
  function drawSelection(ids) {
    if (!map || !map.getSource("sel")) return;
    const shapes = state.near ? [C.circle(state.near.center, state.near.mi)] : C.tidy(state.places);
    map.getSource("sel").setData(C.fc(shapes));
    map.getSource("mask").setData(C.fc(shapes.length ? [C.mask(shapes)] : []));
    const active = shapes.length || state.text || state.on.length;
    C.fadeOthers(map, active ? [...ids] : null);
    if (shapes.length && !(openPopup && openPopup.isOpen())) C.frame(map, shapes);
    else if (!shapes.length && state.on.length && !(openPopup && openPopup.isOpen())) {
      const feats = geo.features.filter(f => f.properties.layer === "project" && ids.has(f.properties.project_id));
      if (feats.length) C.frame(map, feats, { maxZoom: 13 });
    }
  }

  if (!C.mapReady(cfg)) {
    mapEl.innerHTML = window.mapboxgl
      ? '<div class="map-off">This browser can\'t show the map. The list below has everything.</div>'
      : '<div class="map-off">The map appears once a Mapbox token is added. The list below still works.</div>';
  } else try {
    mapboxgl.accessToken = cfg.mapboxToken;
    map = new mapboxgl.Map({ container: "map", style: "mapbox://styles/mapbox/light-v11",
      center: cfg.center || [-118.30, 34.05], zoom: cfg.zoom || 9.2, cooperativeGestures: true });
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      map.addSource("mask", { type: "geojson", data: C.fc([]) });
      map.addSource("sel", { type: "geojson", data: C.fc([]) });
      map.addSource("civic", { type: "geojson", data: geo });
      map.addLayer({ id: "mask", type: "fill", source: "mask", paint: { "fill-color": "#1b1d21", "fill-opacity": 0.1 } });
      map.addLayer({ id: "sel-line", type: "line", source: "sel", paint: { "line-color": "#111111", "line-width": 1.5 } });
      C.projectLayers(map, "civic");
      C.CLICKABLE.forEach(l => map.on("click", l, e => {
        show(new mapboxgl.Popup({ maxWidth: "340px" }).setLngLat(e.lngLat)
          .setHTML(projectPopup(byId[e.features[0].properties.project_id])));
      }));
      map.on("click", "venues", e => {
        const ev = events.find(x => x.id === e.features[0].properties.event_id);
        show(new mapboxgl.Popup({ maxWidth: "300px" }).setLngLat(e.features[0].geometry.coordinates).setHTML(
          `<div class="card-body"><span class="tag">Meeting location</span><h3>${esc(ev.title)}</h3>
           <p><b>${when(ev)}</b><br>${esc(ev.venue)}<br>${esc(ev.address || "")}</p>
           <p class="muted">For: ${esc(ev.project_name)}. A meeting location doesn't mean the project is here.</p>
           <a class="go" href="${esc(ev.source_url)}" target="_blank" rel="noopener">Official notice →</a></div>`));
      });
      function show(popup) {
        if (openPopup) openPopup.remove();
        openPopup = popup.addTo(map);
        C.keepPopupInView(map, openPopup);
      }
      const tip = C.hoverTip(map.getContainer());
      [...C.CLICKABLE, "venues"].forEach(l => {
        map.on("mousemove", l, e => {
          map.getCanvas().style.cursor = "pointer";
          const f = e.features[0].properties;
          const html = l === "venues" ? `<b>${esc(f.title)}</b><span>Meeting location · click for details</span>`
            : `<b>${esc(byId[f.project_id].name)}</b><span>Click for details</span>`;
          tip.show(html, e.point);
        });
        map.on("mouseleave", l, () => { map.getCanvas().style.cursor = ""; tip.hide(); });
        map.on("click", l, () => tip.hide());
      });
      render();
    });
    map.on("error", e => console.warn("map:", e && e.error));
  } catch (err) {
    console.warn("map failed:", err);
    map = null;
    mapEl.innerHTML = '<div class="map-off">The map couldn\'t load. The list below has everything.</div>';
  }

  // ---------- search box: places (one or many) or keywords ----------
  const q = document.getElementById("q"), sug = document.getElementById("suggest");
  function apply(text, allowPrefix) {
    const t = text.trim();
    state.near = null;
    if (!t) Object.assign(state, { places: [], on: [], unknown: [], notes: [], text: "" });
    else {
      const r = classify(t, allowPrefix);
      if (r.places.length || r.on.length) Object.assign(state, { places: r.places, on: r.on, unknown: r.unknown, notes: r.notes, text: "" });
      else Object.assign(state, { places: [], on: [], unknown: [], notes: [], text: t });
    }
    writeURL(); render();
  }
  S.attach(q, sug, apply);

  const dlg = document.getElementById("detail");
  document.body.addEventListener("click", e => {
    const a = e.target.closest("[data-project]");
    if (!a) return;
    e.preventDefault();
    dlg.innerHTML = `<button class="close" aria-label="Close" onclick="this.closest('dialog').close()">×</button>`
      + projectCard(byId[a.dataset.project], "detail-title");
    dlg.showModal();
  });
  dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });

  readURL();
  if (state.places.length || state.on.length)
    q.value = [...state.places.map(f => f.properties.name), ...state.on.map(c => c.key)].join(" and ");
  render();
})();

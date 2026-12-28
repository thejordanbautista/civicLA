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
  let examples = [];
  C.getJSON("data/example_places.json").then(pool => {
    const ok = pool.filter(n => P.byName(n));
    while (examples.length < 3 && examples.length < ok.length) {
      const n = ok[Math.floor(Math.random() * ok.length)];
      if (!examples.includes(n)) examples.push(n);
    }
    render();
  }).catch(() => {});
  const byId = Object.fromEntries(projects.map(p => [p.id, p]));

  const S = C.makeSearch(projects, P, corridorDefs);
  const resolveCorridor = S.resolveCorridor, classify = S.classify;
  const now = new Date();
  const upcoming = C.upcomingOf(events);
  // Agency meetings (neighborhood councils and others) load after the page; they only add to a place's view.
  let ncMeetings = [];
  C.getJSON("data/meetings.json").then(m => { ncMeetings = C.upcomingOf(m.filter(x => x.nc && (x.places || []).length)); render(); }).catch(() => {});

  // ---------- state ----------
  const state = { places: [], near: null, notes: [], unknown: [], text: "", on: [] };
  function readURL() {
    const u = new URLSearchParams(location.search);
    const nr = u.get("near");
    Object.assign(state, S.loadMine());
    if (u.get("q")) state.text = u.get("q");
    if (nr) {
      const [lat, lng, mi] = nr.split(",").map(Number);
      if ([lat, lng, mi].every(Number.isFinite)) state.near = { center: [lng, lat], mi };
    }
  }
  function writeURL() {
    S.saveMine(state);
    const u = new URLSearchParams(location.search);
    state.text ? u.set("q", state.text) : u.delete("q");
    state.near ? u.set("near", `${state.near.center[1].toFixed(5)},${state.near.center[0].toFixed(5)},${state.near.mi}`) : u.delete("near");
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
  // Words typed and searched (Enter) look across all of LA County; chips narrow everything else.
  const matches = p => state.text ? S.matches(p, { places: [], on: [], near: null, text: state.text }, true) : S.matches(p, state, streetsAll);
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
  function choosePopup(ps) {
    return `<div class="card-body"><h3>${ps.length} projects here</h3><ul class="mapchoose">${ps.slice(0, 8).map(p =>
      `<li><a href="project.html?id=${encodeURIComponent(p.id)}">${C.catDot(p.map_cat)}<span>${esc(p.name)}<small>${esc([p.named_route, p.phase].filter(Boolean).join(" · "))}</small></span></a></li>`).join("")}</ul></div>`;
  }
  function projectPopup(p) {
    const next = upcoming.find(e => e.project_id === p.id);
    const why = whyHere(p);
    return `<div class="card-body">
      <div class="phase-row">${C.phaseIcon(p.phase, 28)}<span>${esc([p.named_route, p.phase || "Phase not listed"].filter(Boolean).join(" · "))}</span></div>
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
          <span class="pc-kind">${C.phaseIcon(p.phase, 22)}${C.catDot(p.map_cat)}<span>${esc([p.mode, p.phase].filter(Boolean).join(" · "))}</span></span>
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
  function renderNext(items, title) {
    const picked = [], used = new Set();
    for (const e of items) if (picked.length < 3 && !used.has(e.project_id)) { picked.push(e); used.add(e.project_id); }
    for (const e of items) if (picked.length < 3 && !picked.includes(e)) picked.push(e);
    const el = document.getElementById("next");
    el.hidden = !picked.length;
    el.innerHTML = `<h2 class="next-h">${esc(title)}</h2><div class="next-row">` + picked.map(e => {
      const d = new Date(e.start);
      return `<a class="next-card" href="project.html?id=${encodeURIComponent(e.project_id)}">
        <span class="nd"><span class="nd-m">${d.toLocaleDateString("en-US", { ...tz, month: "short" })}</span><span class="nd-d">${d.toLocaleDateString("en-US", { ...tz, day: "numeric" })}</span></span>
        <span class="nc">
          <span class="nc-when">${label(e)} · ${C.inDays(e.start).toLowerCase()}</span>
          <b class="nc-title">${esc(e.project_name)}</b>
        </span><span class="pc-go" aria-hidden="true">→</span></a>`;
    }).join("") + `</div>`;
  }

  // Dates on projects nearest to the chosen places, for when the places have none of their own.
  function nearestDates(limit = 3) {
    const pts = state.places.map(f => { const b = f.properties.bbox; return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; });
    if (!pts.length) return [];
    const dist = e => { const p = byId[e.project_id]; if (!p || !p.samples || !p.samples.length) return Infinity;
      return Math.min(...pts.flatMap(c => p.samples.map(s => C.miles(c, s)))); };
    return upcoming.map(e => ({ e, d: dist(e) })).filter(x => x.d <= 6).sort((a, b) => a.d - b.d).slice(0, limit)
      .sort((a, b) => a.e.start.localeCompare(b.e.start)).map(x => x.e);
  }

  // ---------- render list + status line ----------
  function render() {
    streetsAll = true;
    let ids = new Set(projects.filter(matches).map(p => p.id));
    if (!ids.size && state.on.filter(c => c.kind === "streets").length > 1) {
      streetsAll = false;
      ids = new Set(projects.filter(matches).map(p => p.id));
    }
    const chosen = state.places.length || state.on.length || state.near || state.text;
    document.body.classList.toggle("has-places", !!chosen);
    const sel = selNames();
    const placeNames = state.places.map(f => f.properties.name);
    const where = names([...placeNames, ...state.on.map(c => c.key)]) || "your places";
    const items = upcoming.filter(e => ids.has(e.project_id));
    const mineNC = ncMeetings.filter(m => (m.places || []).some(n => sel.has(n)));
    const near = chosen && !items.length && !state.text ? nearestDates() : [];
    renderNext(chosen ? (items.length ? items : near) : upcoming,
      !chosen ? "Coming up across LA County" : state.text ? "Next dates for these projects" : items.length ? `Next in ${where}` : `Nearest dates to ${where}`);

    // Chips and the line that says what's showing
    S.chips(document.getElementById("mine"), state, () => { writeURL(); render(); }, { input: q });
    const s = document.getElementById("showing");
    const ex = document.getElementById("examples");
    ex.hidden = !!chosen || !examples.length;
    ex.innerHTML = `Add where you live, work or go to school. Try ` + examples.map(n => `<button type="button" class="linkish" data-ex="${esc(n)}">${esc(n)}</button>`).join(", ") + ".";
    if (chosen) {
      const bits = [];
      bits.push(`<b>${items.length}</b> upcoming date${items.length === 1 ? "" : "s"}`);
      bits.push(`<b>${ids.size}</b> project${ids.size === 1 ? "" : "s"}`);
      const councils = [...new Set(mineNC.map(m => m.council))];
      if (mineNC.length) bits.push(`${mineNC.length} neighborhood council meeting${mineNC.length === 1 ? "" : "s"}`);
      const head = state.text ? `Projects matching “${esc(state.text)}” across LA County` : state.near ? `Within ${state.near.mi} mi of the spot you picked` : `In ${esc(where)}`;
      s.innerHTML = `${head}: ${bits.join(" · ")}`
        + (!items.length && near.length ? `<br><span class="muted">Nothing is scheduled here yet, so the nearest dates are shown.</span>` : "")
        + (!items.length && !near.length && !mineNC.length ? `<br><span class="muted">No dates found here in the sources checked. The projects below are still worth a look.</span>` : "")
        + (state.text ? ` <button type="button" class="linkish" id="clear-text">Clear search</button>` : "")
        + ` <a href="#mapanchor" class="show-map-link">Show on map</a>`;
      s.hidden = false;
      void councils;
      const ct = document.getElementById("clear-text");
      if (ct) ct.onclick = () => { state.text = ""; q.value = ""; writeURL(); render(); };
    } else s.hidden = true;

    const cal = document.getElementById("calendar-download");
    if (cal) {
      cal.hidden = !items.length;
      cal.textContent = items.length === 1 ? "Save this date to your calendar" : `Save these ${items.length} dates to your calendar`;
      cal.onclick = () => CivicCalendar.download(items, "coplanla-dates", C.eventLabel);
    }
    const listItems = chosen ? items : upcoming.slice(3, 11);
    document.getElementById("up-h").textContent = chosen ? "Upcoming" : "Coming up";
    const noneHere = chosen && !items.length;
    document.getElementById("up-h").hidden = noneHere;
    document.getElementById("list").hidden = noneHere;
    document.getElementById("list").innerHTML = listItems.map(e => `
      <li><a href="project.html?id=${encodeURIComponent(e.project_id)}">
        <b class="d">${day(e.start)}</b>
        <span><b class="up-title">${esc(e.project_name)}</b><br>
          <span class="muted">${label(e)}${e.kind === "comment_deadline" ? "" : " · " + esc(C.fmt.hours(e))}</span></span>
        <span class="arrow" aria-hidden="true">→</span>
      </a></li>`).join("")
      || `<li class="empty">No project dates here yet.${near.length ? " See the nearest dates above." : ""}</li>`;

    const ncBox = document.getElementById("nc-box");
    if (ncBox) {
      ncBox.hidden = !state.places.length;
      ncBox.innerHTML = !state.places.length ? "" : `<h3>Neighborhood council</h3>` + (mineNC.length
        ? `<ul>${mineNC.slice(0, 4).map(m => `<li><a href="${esc(m.agenda_url || "calendar.html?show=nc")}" target="_blank" rel="noopener">
            <b class="d">${day(m.start)}</b><span><b class="up-title">${esc(m.body)}</b><br>
            <span class="muted">${esc(C.fmt.hours(m))}${m.venue ? " · " + esc(m.venue) : ""}</span></span><span class="arrow" aria-hidden="true">↗</span></a></li>`).join("")}</ul>`
        : `<p class="muted">No neighborhood council meeting posted for ${esc(names(placeNames))} yet. Councils post agendas a few days ahead. Some areas, like cities outside LA, have none.</p>`);
    }
    const all = document.getElementById("cal-link");
    all.textContent = chosen ? `Every date in ${where}, including agency meetings →` : "Every upcoming date, including agency meetings →";
    renderProjects(ids);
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
      const feats = geo.features.filter(f => (f.properties.layer === "project" || f.properties.layer === "route_area") && ids.has(f.properties.project_id));
      if (feats.length) C.frame(map, feats, { maxZoom: 13 });
    }
  }

  document.getElementById("legend").innerHTML = C.legendHTML({ places: true });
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
      const tip = C.hoverTip(map.getContainer());
      map.on("click", e => {
        const hit = C.pickAt(map, e.point);
        tip.hide();
        if (hit.venue) {
          const ev = events.find(x => x.id === hit.venue.properties.event_id);
          return show(new mapboxgl.Popup({ maxWidth: "300px" }).setLngLat(hit.venue.geometry.coordinates).setHTML(
            `<div class="card-body"><span class="tag">Meeting location</span><h3>${esc(ev.title)}</h3>
             <p><b>${when(ev)}</b><br>${esc(ev.venue)}<br>${esc(ev.address || "")}</p>
             <p class="muted">For: ${esc(ev.project_name)}. A meeting location doesn't mean the project is here.</p>
             <a class="go" href="${esc(ev.source_url)}" target="_blank" rel="noopener">Official notice →</a></div>`));
        }
        const ps = hit.ids.map(id => byId[id]).filter(Boolean);
        if (!ps.length) return;
        show(new mapboxgl.Popup({ maxWidth: "340px" }).setLngLat(e.lngLat).setHTML(ps.length === 1 ? projectPopup(ps[0]) : choosePopup(ps)));
        C.highlightProject(map, ps.length === 1 ? ps[0].id : null);
      });
      function show(popup) {
        if (openPopup) openPopup.remove();
        openPopup = popup.addTo(map);
        popup.on("close", () => { if (openPopup === popup) C.highlightProject(map, null); });
        C.keepPopupInView(map, openPopup);
      }
      map.on("mousemove", e => {
        if (matchMedia("(pointer: coarse)").matches) return;
        const hit = C.pickAt(map, e.point);
        const ps = hit.ids.map(id => byId[id]).filter(Boolean);
        map.getCanvas().style.cursor = hit.venue || ps.length ? "pointer" : "";
        if (hit.venue) return tip.show(`<b>${esc(hit.venue.properties.title)}</b><span>Meeting place · click for details</span>`, e.point);
        if (!ps.length) { tip.hide(); if (!openPopup || !openPopup.isOpen()) C.highlightProject(map, null); return; }
        if (!openPopup || !openPopup.isOpen()) C.highlightProject(map, ps[0].id);
        tip.show(`<b>${esc(ps[0].name)}</b><span>${ps[0].named_route ? esc(ps[0].named_route) + " · " : ""}${ps.length > 1 ? `+${ps.length - 1} more here · ` : ""}click for details</span>`, e.point);
      });
      map.getCanvas().addEventListener("mouseleave", () => tip.hide());
      render();
    });
    map.on("error", e => console.warn("map:", e && e.error));
  } catch (err) {
    console.warn("map failed:", err);
    map = null;
    mapEl.innerHTML = '<div class="map-off">The map couldn\'t load. The list below has everything.</div>';
  }

  // ---------- search: add a place, line or street as a chip; a project opens its page; Enter on other words searches projects ----------
  const q = document.getElementById("q"), sug = document.getElementById("suggest");
  S.attach(q, sug, {
    pick: x => {
      state.near = null; state.text = "";
      if (x.type === "place") { const f = P.byName(x.name); if (f && !state.places.includes(f)) state.places.push(f); }
      else { const c = resolveCorridor(x.name); if (c && !state.on.some(o => o.key === c.key)) state.on.push(c); }
      writeURL(); render();
    },
    text: t => { state.text = t; state.near = null; writeURL(); render(); },
  });
  document.getElementById("examples").addEventListener("click", e => {
    const b = e.target.closest("[data-ex]"); if (!b) return;
    const f = P.byName(b.dataset.ex); if (f) { state.places.push(f); writeURL(); render(); }
  });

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
  S.keepLinks(state);
  if (state.text) q.value = state.text;
  render();
})();

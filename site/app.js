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
    document.getElementById("hint").textContent = `Search places, freeways, transit lines or streets, and combine them, like “${a} and ${b}”.`;
  }).catch(() => {});
  const byId = Object.fromEntries(projects.map(p => [p.id, p]));

  // ---------- corridors: freeways, transit lines, streets (from each project's metadata) ----------
  const corr = new Map();   // normalized name -> { kind, key, label }
  const addC = (name, v) => { const k = C.norm(name); if (k && !corr.has(k)) corr.set(k, v); };
  Object.entries(corridorDefs.freeways).forEach(([key, f]) => {
    const v = { kind: "freeways", key, label: `${key} (${f.name})` };
    [key, key.replace("-", ""), ...f.also].forEach(a => addC(a, v));
  });
  Object.entries(corridorDefs.transit).forEach(([key, t]) => {
    const v = { kind: "transit", key, label: key };
    [key, ...t.also].forEach(a => addC(a, v));
  });
  const SUF = /\s+(blvd|ave|st|rd|dr|way|hwy|pkwy|pl|ln)$/;
  [...new Set(projects.flatMap(p => (p.corridors || {}).streets || []))].forEach(st => {
    const v = { kind: "streets", key: st, label: st };
    addC(st, v); addC(C.norm(st).replace(SUF, ""), v);
  });
  const resolveCorridor = t => corr.get(C.norm(t).replace(/^the /, "the ")) || corr.get(C.norm(t)) || null;
  const now = new Date();
  const upcoming = events.filter(e => new Date(e.end || e.start) >= now);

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
  const time = iso => new Date(iso).toLocaleTimeString("en-US", { ...tz, hour: "numeric", minute: "2-digit" });
  const label = e => e.kind === "comment_deadline" ? "Comments due" : "Public meeting";
  const when = e => e.kind === "comment_deadline" ? day(e.start) : `${day(e.start)} · ${time(e.start)}${e.end ? "–" + time(e.end) : ""}`;
  const names = list => list.length <= 2 ? list.join(" and ") : list.slice(0, -1).join(", ") + " and " + list.at(-1);

  // ---------- which projects match ----------
  const selNames = () => new Set(state.places.map(f => f.properties.name));
  function matches(p) {
    if ((state.places.length || state.near) && !p.mapped) return false;
    if (state.places.length && !p.places.some(x => selNames().has(x.place))) return false;
    if (state.near && !p.samples.some(pt => C.miles(state.near.center, pt) <= state.near.mi)) return false;
    if (state.on.length) {
      const pc = p.corridors || {};
      const lines = state.on.filter(c => c.kind !== "streets");
      const streets = state.on.filter(c => c.kind === "streets");
      if (lines.length && !lines.some(c => (pc[c.kind] || []).includes(c.key))) return false;
      if (streets.length) {
        const has = c => (pc.streets || []).includes(c.key);
        if (!(streetsAll ? streets.every(has) : streets.some(has))) return false;
      }
    }
    if (state.text) {
      const hay = [p.name, p.agency, p.summary, ...p.places.map(x => x.place)].join(" ").toLowerCase();
      if (!state.text.toLowerCase().split(/\s+/).every(t => hay.includes(t))) return false;
    }
    return true;
  }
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
        <dt>Listed for</dt><dd>${p.mapped ? esc(p.places.map(x => x.place).join(", ")) : `<span class="muted">Not on the map yet</span>`}</dd>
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
      <a class="go" href="${esc(p.official_url)}" target="_blank" rel="noopener">Official project page →</a>
    </div>`;
  }

  // ---------- projects list ----------
  let showAll = false;
  function renderProjects(ids) {
    const list = projects.filter(p => ids.has(p.id));
    const shown = showAll ? list : list.slice(0, 12);
    document.getElementById("pcount").textContent = `· ${list.length}`;
    document.getElementById("plist").innerHTML = shown.map(p => `
      <li><a href="#" data-project="${esc(p.id)}">
        <span><b>${esc(p.name)}</b><span class="sr"> · ${esc(p.phase || "")}</span><br><span class="muted">${esc(p.agency)}${p.mapped ? "" : " · Not on the map yet"}</span></span>
        ${C.phaseIcon(p.phase, 34)}
      </a></li>`).join("") || `<li class="empty">No projects match.</li>`;
    const more = document.getElementById("pmore");
    more.hidden = list.length <= 12;
    more.textContent = showAll ? "Show fewer" : `Show all ${list.length}`;
    const present = Object.keys(C.PHASES).filter(ph => list.some(p => p.phase === ph));
    document.getElementById("pkey").innerHTML = present.map(ph => `<span>${C.phaseIcon(ph, 22)}${ph}</span>`).join("");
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
    const daysTo = iso => Math.ceil((new Date(iso) - now) / 864e5);
    const inDays = n => n <= 0 ? "Today" : n === 1 ? "Tomorrow" : `In ${n} days`;
    el.innerHTML = `<h2 class="sr">Next dates</h2>` + picked.map(e => {
      const d = new Date(e.start);
      return `<a class="next-card" href="#" data-project="${esc(e.project_id)}">
        <span class="nd"><span class="nd-m">${d.toLocaleDateString("en-US", { ...tz, month: "short" })}</span><span class="nd-d">${d.toLocaleDateString("en-US", { ...tz, day: "numeric" })}</span></span>
        <span class="nc">
          <span class="nc-when">${inDays(daysTo(e.start))} · ${d.toLocaleDateString("en-US", { ...tz, weekday: "long" })}</span>
          <b>${label(e)}</b>
          <span class="nc-proj">${esc(e.project_name)}</span>
        </span></a>`;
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
    document.getElementById("list").innerHTML = items.map(e => `
      <li><a href="#" data-project="${esc(e.project_id)}">
        <b class="d">${day(e.start)}</b>
        <span><b>${label(e)}</b> · ${esc(e.project_name)}<br>
          <span class="muted">${e.kind === "comment_deadline" ? "Comment period closes" : esc(when(e).split(" · ")[1] || "") + (e.venue ? " · " + esc(e.venue) : "")}</span></span>
        <span class="arrow" aria-hidden="true">→</span>
      </a></li>`).join("")
      || `<li class="empty">No upcoming meeting found in the sources checked${state.places.length || state.near ? " for this area" : ""}.</li>`;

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
    map.setPaintProperty("project-line", "line-opacity",
      active ? ["case", ["in", ["get", "project_id"], ["literal", [...ids]]], 0.95, 0.3] : 0.9);
    map.setPaintProperty("venue-pins", "circle-opacity",
      active ? ["case", ["in", ["get", "project_id"], ["literal", [...ids]]], 1, 0.3] : 1);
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
      map.addLayer({ id: "project-line", type: "line", source: "civic", filter: ["==", ["get", "layer"], "project"],
        layout: { "line-cap": "round" },
        paint: { "line-color": "#1f6f8b", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 4, 14, 10],
          "line-dasharray": ["case", ["==", ["get", "quality"], "approximate"], ["literal", [2, 1]], ["literal", [1, 0]]] } });
      // Wide invisible line on top so the thin project line is easy to tap.
      map.addLayer({ id: "project-hit", type: "line", source: "civic", filter: ["==", ["get", "layer"], "project"],
        paint: { "line-color": "#000", "line-width": 24, "line-opacity": 0 } });
      map.addLayer({ id: "venue-pins", type: "circle", source: "civic", filter: ["==", ["get", "layer"], "venue"],
        paint: { "circle-radius": 8, "circle-color": "#d64545", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
      map.on("click", "project-hit", e => {
        show(new mapboxgl.Popup({ maxWidth: "340px" }).setLngLat(e.lngLat)
          .setHTML(projectPopup(byId[e.features[0].properties.project_id])));
      });
      map.on("click", "venue-pins", e => {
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
      ["project-hit", "venue-pins"].forEach(l => {
        map.on("mousemove", l, e => {
          map.getCanvas().style.cursor = "pointer";
          const f = e.features[0].properties;
          const html = l === "venue-pins" ? `<b>${esc(f.title)}</b><span>Meeting location · click for details</span>`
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
  // Each part of the query is a place, a corridor (freeway, line, street), or neither.
  // Order: exact place → exact corridor → (on Enter) place by first letters.
  function classify(text, allowPrefix) {
    const whole = P.resolve(text, false) ? null : resolveCorridor(text);
    const parts = whole ? [text] : text.split(/\s*(?:,|;|&|\+|\band\b|\bat\b|\bplus\b)\s*/i).map(x => x.trim()).filter(Boolean);
    const out = { places: [], on: [], unknown: [], notes: [] };
    for (const part of parts) {
      const exact = P.resolve(part, false, true);          // exact place name only
      if (exact) { out.places.push(exact.feature); continue; }
      const c = resolveCorridor(part);                     // freeway, line, street
      if (c) { if (!out.on.some(x => x.key === c.key)) out.on.push(c); continue; }
      const al = P.resolve(part, false);                   // other names for a place (e.g. Sawtelle)
      if (al) { out.places.push(al.feature); if (al.note) out.notes.push(al.note); continue; }
      const pre = allowPrefix && P.resolve(part, true);
      if (pre) { out.places.push(pre.feature); continue; }
      out.unknown.push(part);
    }
    return out;
  }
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
  const KIND = { freeways: "Freeway", transit: "Transit line", streets: "Street" };
  function corridorSuggest(text) {
    const last = C.norm(text.split(/\s*(?:,|;|&|\+|\band\b|\bat\b|\bplus\b)\s*/i).pop() || "");
    if (last.length < 2) return [];
    const seen = new Set(), out = [];
    for (const [k, v] of corr) if (k.startsWith(last) && !seen.has(v.key)) { seen.add(v.key); out.push(v); }
    return out.slice(0, 4);
  }
  function showSuggestions() {
    const places = P.suggest(q.value, 5).map(f => ({ name: f.properties.name,
      kind: f.properties.kind === "city" ? "City" : f.properties.kind === "neighborhood" ? "Neighborhood · " + f.properties.parent : "Unincorporated" }));
    const cs = corridorSuggest(q.value).map(c => ({ name: c.key, kind: KIND[c.kind] + (c.kind === "freeways" ? " · " + corridorDefs.freeways[c.key].name : "") }));
    const list = [...places, ...cs].slice(0, 8);
    sug.hidden = !list.length;
    sug.innerHTML = list.map((x, i) => `<li role="option" id="sg${i}"><button type="button" data-name="${esc(x.name)}">
      ${esc(x.name)}<small>${esc(x.kind)}</small></button></li>`).join("");
  }
  let timer;
  q.addEventListener("input", () => {
    showSuggestions();
    clearTimeout(timer);
    // Apply on its own only when every part is an exact place name; otherwise wait for Enter.
    timer = setTimeout(() => {
      const r = classify(q.value.trim(), false);
      if (!q.value.trim() || ((r.places.length || r.on.length) && !r.unknown.length)) apply(q.value, false);
    }, 450);
  });
  sug.addEventListener("click", e => {
    const b = e.target.closest("button[data-name]");
    if (!b) return;
    const parts = q.value.split(/(\s*(?:,|;|&|\+|\band\b|\bat\b|\bor\b|\bplus\b)\s*)/i);
    parts[parts.length - 1] = b.dataset.name;
    q.value = parts.join("");
    sug.hidden = true;
    apply(q.value, true);
    q.focus();
  });
  document.getElementById("search").addEventListener("submit", e => {
    e.preventDefault(); sug.hidden = true; apply(q.value, true);
  });
  q.addEventListener("keydown", e => { if (e.key === "Escape") sug.hidden = true; });
  document.addEventListener("click", e => { if (!e.target.closest("#search")) sug.hidden = true; });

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

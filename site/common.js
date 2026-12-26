// Shared by index.html and places.html: data loading, place lookup, small geometry helpers.
window.Civic = (function () {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const norm = s => String(s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9/ ]+/g, " ").replace(/\s+/g, " ").trim();
  const getJSON = u => fetch(u).then(r => r.json());

  // ---------- places ----------
  function placeIndex(placesFC, aliases) {
    const byName = new Map(), feats = placesFC.features;
    feats.forEach(f => byName.set(norm(f.properties.name), f));
    const alias = new Map(Object.entries(aliases || {}).map(([k, v]) => [norm(k), v]));
    const rank = f => ({ city: 0, neighborhood: 1, unincorporated: 2 }[f.properties.kind] ?? 3);
    const sorted = [...feats].sort((a, b) => rank(a) - rank(b) || a.properties.name.localeCompare(b.properties.name));

    function resolve(token, allowPrefix, noAlias) {
      const t = norm(token);
      if (!t) return null;
      if (byName.has(t)) return { feature: byName.get(t) };
      if (!noAlias && alias.has(t)) {
        const a = alias.get(t), f = byName.get(norm(a.to));
        if (f) return { feature: f, note: a.note || "" };
      }
      if (!allowPrefix || t.length < 3) return null;
      const hit = sorted.find(f => norm(f.properties.name).startsWith(t));
      return hit ? { feature: hit } : null;
    }

    // "inglewood and hawthorne", "Encino, Sherman Oaks", "van nuys & sherman oaks"
    function parse(text, allowPrefix) {
      const whole = resolve(text, false);
      const tokens = whole ? [text] : text.split(/\s*(?:,|;|&|\+|\band\b|\bor\b|\bplus\b)\s*/i).map(s => s.trim()).filter(Boolean);
      const found = [], unknown = [], notes = [];
      tokens.forEach(tok => {
        const r = resolve(tok, allowPrefix);
        if (r) {
          if (!found.includes(r.feature)) found.push(r.feature);
          if (r.note) notes.push(r.note);
        } else unknown.push(tok);
      });
      return { found, unknown, notes, tokens };
    }

    function suggest(text, limit = 6) {
      const parts = text.split(/\s*(?:,|;|&|\+|\band\b|\bor\b|\bplus\b)\s*/i);
      const last = norm(parts[parts.length - 1] || "");
      if (last.length < 2) return [];
      const starts = sorted.filter(f => norm(f.properties.name).startsWith(last));
      const inside = sorted.filter(f => !starts.includes(f) && norm(f.properties.name).includes(" " + last));
      const aliasHits = [...alias.entries()].filter(([k]) => k.startsWith(last))
        .map(([, v]) => byName.get(norm(v.to))).filter(Boolean);
      return [...new Set([...starts, ...aliasHits, ...inside])].slice(0, limit);
    }
    return { feats, byName: n => byName.get(norm(n)), resolve, parse, suggest };
  }

  // ---------- geometry ----------
  const R = 3958.8; // earth radius, miles
  function miles(a, b) {
    const toR = d => d * Math.PI / 180;
    const dLat = toR(b[1] - a[1]), dLng = toR(b[0] - a[0]);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toR(a[1])) * Math.cos(toR(b[1])) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }
  function circle(center, mi, steps = 72) {
    const [lng, lat] = center, ring = [];
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * 2 * Math.PI;
      ring.push([lng + (mi / (69.172 * Math.cos(lat * Math.PI / 180))) * Math.cos(a), lat + (mi / 69.0) * Math.sin(a)]);
    }
    return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } };
  }
  const outerRings = g => g.type === "Polygon" ? [g.coordinates[0]] : g.type === "MultiPolygon" ? g.coordinates.map(p => p[0]) : [];
  // Light grey over everything except the selected areas.
  function mask(features) {
    const world = [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]];
    return { type: "Feature", properties: {}, geometry: { type: "Polygon",
      coordinates: [world, ...features.flatMap(f => outerRings(f.geometry))] } };
  }
  function bounds(features) {
    let b = [180, 90, -180, -90];
    const walk = c => typeof c[0] === "number"
      ? (b = [Math.min(b[0], c[0]), Math.min(b[1], c[1]), Math.max(b[2], c[0]), Math.max(b[3], c[1])])
      : c.forEach(walk);
    features.forEach(f => walk(f.geometry.coordinates));
    return [[b[0], b[1]], [b[2], b[3]]];
  }
  // Drop neighborhoods whose whole city is also selected (avoids overlapping outlines).
  function tidy(features) {
    const cities = new Set(features.filter(f => f.properties.split).map(f => f.properties.name));
    return features.filter(f => !(f.properties.parent && cities.has(f.properties.parent)));
  }
  const fc = features => ({ type: "FeatureCollection", features });

  function mapReady(cfg) {
    return !!(window.mapboxgl && cfg && cfg.mapboxToken && !cfg.mapboxToken.includes("REPLACE")
      && !(mapboxgl.supported && !mapboxgl.supported()));
  }

  // After a popup opens, move the map just enough that the whole popup is visible.
  // The popup wins over any selection framing: it's what the person just asked for.
  function keepPopupInView(map, popup, pad = 16) {
    requestAnimationFrame(() => {
      const el = popup.getElement && popup.getElement();
      if (!el) return;
      const box = map.getContainer().getBoundingClientRect();
      const content = el.querySelector(".mapboxgl-popup-content");
      if (content) { content.style.maxHeight = Math.max(160, box.height - pad * 2 - 24) + "px"; content.style.overflowY = "auto"; }
      requestAnimationFrame(() => {
        const r = el.getBoundingClientRect();
        let dx = 0, dy = 0;
        if (r.width > box.width - pad * 2) dx = r.left - (box.left + pad);
        else if (r.left < box.left + pad) dx = r.left - (box.left + pad);
        else if (r.right > box.right - pad) dx = r.right - (box.right - pad);
        if (r.top < box.top + pad || r.height > box.height - pad * 2) dy = r.top - (box.top + pad);
        else if (r.bottom > box.bottom - pad) dy = r.bottom - (box.bottom - pad);
        if (dx || dy) map.panBy([dx, dy], { duration: 450 });
      });
    });
  }
  // Frame several shapes, leaving room for anything floating over the map (e.g. a side panel).
  function frame(map, features, opts = {}) {
    if (!features.length) return;
    const w = map.getContainer().clientWidth;
    const pad = opts.padding || { top: 48, bottom: 56, left: 48, right: 48 };
    map.fitBounds(bounds(features), { padding: pad, maxZoom: opts.maxZoom ?? 14, duration: 650,
      ...(w < 420 ? { padding: 24 } : {}) });
  }

  // ---------- phase icons: one simple shape per phase, never color alone ----------
  const PHASES = {
    Planning:     { cls: "ph-plan",  d: "M5 19l3.5-1 9-9-2.5-2.5-9 9L5 19zM14 7l2.5 2.5" },           // pencil
    Design:       { cls: "ph-design", d: "M5 19V5l14 14H5zM8 16h3M8 13v3" },                          // set square
    Construction: { cls: "ph-build", d: "M12 4l6 15H6L12 4zM8.5 13h7M7.3 16h9.4" },                 // traffic cone
    Operations:   { cls: "ph-ops",   d: "M6 12.5l4 4 8-9" },                                       // check
    Program:      { cls: "ph-prog",  d: "M12 5l7 4-7 4-7-4 7-4zM5 13l7 4 7-4" },                     // layers
  };
  function phaseIcon(phase, size = 32) {
    const ph = PHASES[phase] || { cls: "ph-other", d: "M12 8v5M12 16h.01" };
    return `<span class="ph ${ph.cls}" style="width:${size}px;height:${size}px" role="img" aria-label="${esc(phase || "Phase not listed")}" title="${esc(phase || "Phase not listed")}">
      <svg viewBox="0 0 24 24" width="${Math.round(size * 0.56)}" height="${Math.round(size * 0.56)}" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ph.d}"/></svg></span>`;
  }

  // ---------- floating hover label for maps ----------
  function hoverTip(container) {
    const el = document.createElement("div");
    el.className = "maptip"; el.hidden = true; el.setAttribute("aria-hidden", "true");
    container.style.position = container.style.position || "relative";
    container.appendChild(el);
    return {
      show(html, point) {
        el.innerHTML = html; el.hidden = false;
        const w = container.clientWidth, tw = el.offsetWidth;
        el.style.left = Math.min(point.x + 14, w - tw - 8) + "px";
        el.style.top = Math.max(point.y - 44, 8) + "px";
      },
      hide() { el.hidden = true; },
    };
  }
  const reduceMotion = () => window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------- one search, shared by Home and Projects ----------
  // Understands places, freeways, transit lines, streets/intersections, and plain keywords.
  const SPLIT = /\s*(?:,|;|&|\+|\band\b|\bat\b|\bplus\b)\s*/i;
  const KIND = { freeways: "Freeway", transit: "Transit line", streets: "Street" };
  function makeSearch(projects, P, corridorDefs) {
    const corr = new Map();
    const addC = (name, v) => { const k = norm(name); if (k && !corr.has(k)) corr.set(k, v); };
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
      addC(st, v); addC(norm(st).replace(SUF, ""), v);
    });
    const resolveCorridor = t => corr.get(norm(t)) || null;

    // Order: exact place → freeway/line/street → other place names → (on Enter) first letters of a place.
    function classify(text, allowPrefix) {
      const whole = P.resolve(text, false) ? null : resolveCorridor(text);
      const parts = whole ? [text] : text.split(SPLIT).map(x => x.trim()).filter(Boolean);
      const out = { places: [], on: [], unknown: [], notes: [] };
      for (const part of parts) {
        const exact = P.resolve(part, false, true);
        if (exact) { out.places.push(exact.feature); continue; }
        const c = resolveCorridor(part);
        if (c) { if (!out.on.some(x => x.key === c.key)) out.on.push(c); continue; }
        const al = P.resolve(part, false);
        if (al) { out.places.push(al.feature); if (al.note) out.notes.push(al.note); continue; }
        const pre = allowPrefix && P.resolve(part, true);
        if (pre) { out.places.push(pre.feature); continue; }
        out.unknown.push(part);
      }
      return out;
    }
    function suggestions(text) {
      const places = P.suggest(text, 5).map(f => ({ name: f.properties.name,
        kind: f.properties.kind === "city" ? "City" : f.properties.kind === "neighborhood" ? "Neighborhood · " + f.properties.parent : "Unincorporated" }));
      const last = norm(text.split(SPLIT).pop() || "");
      const seen = new Set(), cs = [];
      if (last.length >= 2) for (const [k, v] of corr) if (k.startsWith(last) && !seen.has(v.key) && cs.length < 4) {
        seen.add(v.key); cs.push({ name: v.key, kind: KIND[v.kind] + (v.kind === "freeways" ? " · " + corridorDefs.freeways[v.key].name : "") });
      }
      return [...places, ...cs].slice(0, 8);
    }
    // sel: { places:[features], on:[corridors], near, text }; streetsAll: intersection vs either
    function matches(p, sel, streetsAll = true) {
      if ((sel.places.length || sel.near) && !p.mapped) return false;
      if (sel.places.length) {
        const names = new Set(sel.places.map(f => f.properties.name));
        if (!p.places.some(x => names.has(x.place))) return false;
      }
      if (sel.near && !p.samples.some(pt => miles(sel.near.center, pt) <= sel.near.mi)) return false;
      if (sel.on.length) {
        const pc = p.corridors || {};
        const lines = sel.on.filter(c => c.kind !== "streets"), streets = sel.on.filter(c => c.kind === "streets");
        if (lines.length && !lines.some(c => (pc[c.kind] || []).includes(c.key))) return false;
        if (streets.length) {
          const has = c => (pc.streets || []).includes(c.key);
          if (!(streetsAll ? streets.every(has) : streets.some(has))) return false;
        }
      }
      if (sel.text) {
        const hay = [p.name, p.agency, p.summary, ...p.places.map(x => x.place)].join(" ").toLowerCase();
        if (!sel.text.toLowerCase().split(/\s+/).every(t => hay.includes(t))) return false;
      }
      return true;
    }
    // Wire an <input> + suggestion <ul> to call onApply(text, allowPrefix).
    function attach(input, sug, onApply) {
      const show = () => {
        const list = suggestions(input.value);
        sug.hidden = !list.length; input.setAttribute("aria-expanded", String(!!list.length));
        sug.innerHTML = list.map((x, i) => `<li role="option" id="sg${i}"><button type="button" data-name="${esc(x.name)}">
          ${esc(x.name)}<small>${esc(x.kind)}</small></button></li>`).join("");
      };
      let timer;
      input.addEventListener("input", () => {
        show(); clearTimeout(timer);
        timer = setTimeout(() => {
          const r = classify(input.value.trim(), false);
          if (!input.value.trim() || ((r.places.length || r.on.length) && !r.unknown.length)) onApply(input.value, false);
        }, 450);
      });
      sug.addEventListener("click", e => {
        const b = e.target.closest("button[data-name]");
        if (!b) return;
        const parts = input.value.split(/(\s*(?:,|;|&|\+|\band\b|\bat\b|\bor\b|\bplus\b)\s*)/i);
        parts[parts.length - 1] = b.dataset.name;
        input.value = parts.join(""); sug.hidden = true; onApply(input.value, true); input.focus();
      });
      input.form && input.form.addEventListener("submit", e => { e.preventDefault(); sug.hidden = true; onApply(input.value, true); });
      input.addEventListener("keydown", e => { if (e.key === "Escape") sug.hidden = true; });
      document.addEventListener("click", e => { if (!e.target.closest("form")) sug.hidden = true; });
    }
    return { resolveCorridor, classify, suggestions, matches, attach };
  }

  // ---------- project map layers: same look on every page ----------
  // Band (soft corridor) → site areas → white casing → line → highlight → wide invisible hit line → meeting pins.
  const SEA = "#1b6b88";
  const W = (a, b, c) => ["interpolate", ["linear"], ["zoom"], 8, a, 12, b, 16, c];
  const isLayer = k => ["==", ["get", "layer"], k];
  const DASH = ["case", ["==", ["get", "quality"], "approximate"], ["literal", [2, 1.2]], ["literal", [1, 0]]];
  function projectLayers(map, src) {
    map.addLayer({ id: "p-area", type: "fill", source: src, filter: isLayer("area"), paint: { "fill-color": SEA, "fill-opacity": 0.07 } });
    map.addLayer({ id: "p-area-line", type: "line", source: src, filter: isLayer("area"), paint: { "line-color": SEA, "line-width": 1.5, "line-dasharray": [3, 2] } });
    map.addLayer({ id: "p-band", type: "fill", source: src, filter: isLayer("band"), paint: { "fill-color": SEA, "fill-opacity": W(0.10, 0.12, 0.10) } });
    map.addLayer({ id: "p-site", type: "fill", source: src, filter: isLayer("site"), paint: { "fill-color": SEA, "fill-opacity": 0.18 } });
    map.addLayer({ id: "p-site-line", type: "line", source: src, filter: isLayer("site"), paint: { "line-color": SEA, "line-width": 2 } });
    map.addLayer({ id: "p-case", type: "line", source: src, filter: isLayer("project"), layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": W(4.5, 7.5, 13), "line-opacity": 0.95 } });
    map.addLayer({ id: "p-line", type: "line", source: src, filter: isLayer("project"), layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": SEA, "line-width": W(2.5, 4.5, 8), "line-dasharray": DASH } });
    map.addLayer({ id: "p-hl", type: "line", source: src, filter: ["==", ["get", "project_id"], "__none__"], layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#15171a", "line-width": W(4, 6.5, 11) } });
    map.addLayer({ id: "p-hit", type: "line", source: src, filter: isLayer("project"), paint: { "line-width": 24, "line-opacity": 0 } });
    map.addLayer({ id: "p-stop", type: "circle", source: src, filter: isLayer("stop"),
      paint: { "circle-radius": W(2.5, 4.5, 6.5), "circle-color": "#ffffff", "circle-stroke-color": SEA, "circle-stroke-width": W(1.5, 2.2, 3) } });
    if (!map.hasImage("meeting-pin")) map.addImage("meeting-pin", pinImage(), { pixelRatio: 2 });
    map.addLayer({ id: "venues", type: "symbol", source: src, filter: isLayer("venue"),
      layout: { "icon-image": "meeting-pin", "icon-anchor": "bottom", "icon-allow-overlap": true,
                "icon-size": ["interpolate", ["linear"], ["zoom"], 8, 0.75, 13, 1] } });
  }
  // A map pin (teardrop, white ring, white center) drawn once on a canvas: no image files to load.
  function pinImage() {
    const w = 44, h = 58, c = document.createElement("canvas"); c.width = w; c.height = h;
    const g = c.getContext("2d"), r = 18, cx = w / 2, cy = r + 3;
    g.shadowColor = "rgba(0,0,0,.28)"; g.shadowBlur = 4; g.shadowOffsetY = 2;
    g.beginPath(); g.arc(cx, cy, r, Math.PI * 0.82, Math.PI * 0.18, false);
    g.quadraticCurveTo(cx + r * 0.55, cy + r * 1.25, cx, h - 3);
    g.quadraticCurveTo(cx - r * 0.55, cy + r * 1.25, cx + r * Math.cos(Math.PI * 0.82), cy + r * Math.sin(Math.PI * 0.82));
    g.closePath(); g.fillStyle = "#d13f3f"; g.fill();
    g.shadowColor = "transparent"; g.lineWidth = 3; g.strokeStyle = "#fff"; g.stroke();
    g.beginPath(); g.arc(cx, cy, 6.5, 0, Math.PI * 2); g.fillStyle = "#fff"; g.fill();
    return g.getImageData(0, 0, w, h);
  }
  const PROJECT_LAYERS = { "p-area": "area", "p-area-line": "area", "p-band": "band", "p-site": "site", "p-site-line": "site", "p-case": "project", "p-line": "project", "p-hit": "project", "p-stop": "stop", "venues": "venue" };
  // Show only these projects (null = all).
  function showProjects(map, ids) {
    for (const [lid, kind] of Object.entries(PROJECT_LAYERS)) {
      if (!map.getLayer(lid)) continue;
      map.setFilter(lid, ids ? ["all", isLayer(kind), ["in", ["get", "project_id"], ["literal", ids]]] : isLayer(kind));
    }
  }
  // Keep everything visible but fade what's outside the current results.
  function fadeOthers(map, ids) {
    const on = ids ? ["in", ["get", "project_id"], ["literal", ids]] : true;
    const o = (hi, lo) => ids ? ["case", on, hi, lo] : hi;
    if (!map.getLayer("p-line")) return;
    map.setPaintProperty("p-line", "line-opacity", o(1, 0.3));
    map.setPaintProperty("p-case", "line-opacity", o(0.95, 0.3));
    map.setPaintProperty("p-band", "fill-opacity", o(0.11, 0.03));
    map.setPaintProperty("p-site", "fill-opacity", o(0.18, 0.05));
    map.setPaintProperty("p-area", "fill-opacity", o(0.07, 0.02));
    if (map.getLayer("p-stop")) map.setPaintProperty("p-stop", "circle-opacity", o(1, 0.3)), map.setPaintProperty("p-stop", "circle-stroke-opacity", o(1, 0.3));
    if (map.getLayer("venues")) map.setPaintProperty("venues", "icon-opacity", o(1, 0.3));
  }
  function highlightProject(map, id) {
    if (map.getLayer("p-hl")) map.setFilter("p-hl", ["all", isLayer("project"), ["==", ["get", "project_id"], id || "__none__"]]);
  }
  const CLICKABLE = ["p-hit", "p-site"];

  // ---------- dates ----------
  const TZ = { timeZone: "America/Los_Angeles" };
  const fmt = {
    day: iso => new Date(iso).toLocaleDateString("en-US", { ...TZ, weekday: "short", month: "short", day: "numeric" }),
    long: iso => new Date(iso).toLocaleDateString("en-US", { ...TZ, weekday: "long", month: "long", day: "numeric", year: "numeric" }),
    // "10 am", "6:30 pm" — how people say it
    time: iso => new Date(iso).toLocaleTimeString("en-US", { ...TZ, hour: "numeric", minute: "2-digit" })
      .replace(":00", "").replace(/\s?([AP])M/, (m, a) => " " + a.toLowerCase() + "m"),
    month: iso => new Date(iso).toLocaleDateString("en-US", { ...TZ, month: "short" }),
    dom: iso => new Date(iso).toLocaleDateString("en-US", { ...TZ, day: "numeric" }),
    weekday: iso => new Date(iso).toLocaleDateString("en-US", { ...TZ, weekday: "long" }),
  };
  // An event's time of day: "10 am", "6–8 pm", or "Time not posted yet" when the agency hasn't published one.
  fmt.hours = e => e.time_tbd ? "Time not posted yet" : fmt.time(e.start) + (e.end ? "–" + fmt.time(e.end) : "");
  // "Tue, Jan 6 · 10 am"; a comment deadline is just its day.
  fmt.when = e => e.kind === "comment_deadline" ? fmt.day(e.start) : `${fmt.day(e.start)} · ${fmt.hours(e)}`;
  const eventLabel = e => e.kind === "comment_deadline" ? "Comments due" : e.kind === "hearing" ? "Public hearing" : "Public meeting";
  const inDays = iso => typeof CivicCalendar !== "undefined" ? CivicCalendar.inDays(iso)
    : (n => n <= 0 ? "Today" : n === 1 ? "Tomorrow" : `In ${n} days`)(Math.ceil((new Date(iso) - new Date()) / 864e5));
  const upcomingOf = events => typeof CivicCalendar !== "undefined" ? CivicCalendar.upcoming(events)
    : events.filter(e => e.status !== "cancelled" && new Date(e.end || e.start) >= new Date()).sort((a, b) => a.start.localeCompare(b.start));
  const listNames = list => list.length <= 2 ? list.join(" and ") : list.slice(0, -1).join(", ") + " and " + list.at(-1);

  return { projectLayers, showProjects, fadeOthers, highlightProject, CLICKABLE, makeSearch, fmt, eventLabel, inDays, upcomingOf, listNames, KIND, esc, norm, getJSON, placeIndex, phaseIcon, PHASES, hoverTip, reduceMotion, miles, circle, mask, bounds, tidy, fc, mapReady, keepPopupInView, frame };
})();

// Footer: when the data was last checked against the sources (and a note if the daily update has stalled).
(function () {
  const el = document.querySelector("[data-built]");
  if (!el || !window.Civic) return;
  Civic.getJSON("data/meta.json").then(m => {
    const t = new Date(m.built_at);
    const when = t.toLocaleString("en-US", { timeZone: "America/Los_Angeles", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    const stale = Date.now() - t > 2 * 864e5;
    el.textContent = ` · Data checked ${when}` + (stale ? " (the daily update is late; check dates with the source)" : "");
  }).catch(() => {});
})();

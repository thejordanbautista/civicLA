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

  // ---------- one search, shared by Home, Projects and the Calendar ----------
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
    // Grouped suggestions: projects (by name, case number or agency), places, then freeways, lines and streets.
    const projIdx = projects.map(p => ({ p, name: norm(p.name),
      hay: norm([p.name, p.case, p.agency, ...(p.county_ids || [])].filter(Boolean).join(" ")) }));
    function suggestions(text) {
      const t = norm(text);
      if (t.length < 2) return [];
      const words = t.split(" ");
      const proj = projIdx.filter(x => words.every(w => x.hay.includes(w)))
        .map(x => ({ x, r: x.name.startsWith(t) ? 0 : x.name.includes(t) ? 1 : words.every(w => x.name.includes(w)) ? 2 : 3 }))
        .filter(o => o.r < 3 || t.length >= 4).sort((a, b) => a.r - b.r || a.x.p.name.length - b.x.p.name.length).slice(0, 4)
        .map(o => ({ type: "project", id: o.x.p.id, name: o.x.p.name, kind: o.x.p.agency }));
      const places = P.suggest(text, 4).map(f => ({ type: "place", name: f.properties.name,
        kind: f.properties.kind === "city" ? "City" : f.properties.kind === "neighborhood" ? "Neighborhood · " + f.properties.parent : "Unincorporated area" }));
      const seen = new Set(), cs = [];
      for (const [k, v] of corr) if (k.startsWith(t) && !seen.has(v.key) && cs.length < 3) {
        seen.add(v.key); cs.push({ type: "corridor", name: v.key, kind: KIND[v.kind] + (v.kind === "freeways" ? " · " + corridorDefs.freeways[v.key].name : "") });
      }
      return [{ group: "Places", items: places }, { group: "Freeways, lines and streets", items: cs }, { group: "Projects", items: proj }]
        .filter(g => g.items.length);
    }
    // Exact name of a place or corridor, for Enter without picking from the list.
    function exact(text) {
      const pl = P.resolve(text, false);
      if (pl) return { type: "place", name: pl.feature.properties.name };
      const c = resolveCorridor(text);
      return c ? { type: "corridor", name: c.key } : null;
    }
    // Wire an <input> + suggestion <ul>. handlers.pick(item) for a place, line or street;
    // a project opens its page; handlers.text(words) when Enter is pressed on words that name no place.
    function attach(input, sug, handlers) {
      let flat = [], active = -1;
      const paint = () => sug.querySelectorAll("[data-i]").forEach(b => b.classList.toggle("active", Number(b.dataset.i) === active));
      const show = () => {
        const groups = suggestions(input.value);
        flat = groups.flatMap(g => g.items); active = -1;
        sug.hidden = !flat.length; input.setAttribute("aria-expanded", String(!!flat.length));
        let i = 0;
        sug.innerHTML = groups.map(g => `<li class="sg-head" role="presentation">${esc(g.group)}</li>` + g.items.map(x =>
          `<li role="option" id="sg${i}"><button type="button" data-i="${i++}">${esc(x.name)}<small>${esc(x.kind)}</small></button></li>`).join("")).join("");
      };
      const choose = x => {
        sug.hidden = true;
        if (x.type === "project") { location.href = "project.html?id=" + encodeURIComponent(x.id); return; }
        input.value = ""; handlers.pick(x);
      };
      input.addEventListener("input", () => { show(); if (!input.value.trim() && handlers.text) handlers.text(""); });
      input.addEventListener("focus", () => { if (input.value.trim()) show(); });
      sug.addEventListener("click", e => { const b = e.target.closest("[data-i]"); if (b) choose(flat[Number(b.dataset.i)]); });
      input.addEventListener("keydown", e => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          if (!flat.length) return;
          e.preventDefault();
          active = (active + (e.key === "ArrowDown" ? 1 : -1) + flat.length) % flat.length; paint();
          input.setAttribute("aria-activedescendant", "sg" + active);
        } else if (e.key === "Escape") sug.hidden = true;
      });
      const submit = e => {
        e.preventDefault();
        if (active >= 0 && flat[active]) return choose(flat[active]);
        const t = input.value.trim();
        if (!t) return;
        const x = exact(t);
        if (x) return choose(x);
        sug.hidden = true;
        if (handlers.text) handlers.text(t);
      };
      input.form && input.form.addEventListener("submit", submit);
      document.addEventListener("click", e => { if (!e.target.closest("form")) sug.hidden = true; });
    }
    // ---------- your places: one list shared by every page (in the link, and in this browser only) ----------
    const KEY = "coplanla.mine.v1";
    function loadMine() {
      const u = new URLSearchParams(location.search);
      let names = [], on = [];
      if (u.has("place") || u.has("on")) {
        names = (u.get("place") || "").split(",").filter(Boolean); on = (u.get("on") || "").split(",").filter(Boolean);
      } else {
        try { const m = JSON.parse(localStorage.getItem(KEY) || "{}"); names = m.places || []; on = m.on || []; } catch (e) { /* storage off */ }
      }
      if (u.has("add")) names = [...new Set([...names, ...u.get("add").split(",").filter(Boolean)])];
      const places = names.map(n => P.resolve(n, false)).filter(Boolean).map(r => r.feature);
      const out = { places: [...new Set(places)], on: on.map(resolveCorridor).filter(Boolean) };
      if (u.has("add")) { u.delete("add"); history.replaceState(null, "", u.toString() ? "?" + u : location.pathname); saveMine(out); }
      return out;
    }
    function saveMine(sel) {
      const m = { places: sel.places.map(f => f.properties.name), on: sel.on.map(c => c.key) };
      try { localStorage.setItem(KEY, JSON.stringify(m)); } catch (e) { /* storage off */ }
      const u = new URLSearchParams(location.search);
      m.places.length ? u.set("place", m.places.join(",")) : u.delete("place");
      m.on.length ? u.set("on", m.on.join(",")) : u.delete("on");
      history.replaceState(null, "", u.toString() ? "?" + u : location.pathname);
      keepLinks(sel);
    }
    // Links to the other pages carry the same places, so moving between pages keeps them.
    function keepLinks(sel) {
      const m = { places: sel.places.map(f => f.properties.name), on: sel.on.map(c => c.key) };
      document.querySelectorAll("a[data-keep]").forEach(a => {
        const base = a.getAttribute("href").split("?")[0], q = new URLSearchParams();
        if (m.places.length) q.set("place", m.places.join(","));
        if (m.on.length) q.set("on", m.on.join(","));
        a.setAttribute("href", base + (q.toString() ? "?" + q : ""));
      });
    }
    // Chips for the chosen places, lines and streets; "All of LA County" when there are none.
    function chips(el, sel, onChange, opts = {}) {
      const items = [...sel.places.map(f => ({ label: f.properties.name, rm: () => sel.places.splice(sel.places.indexOf(f), 1) })),
                     ...sel.on.map(c => ({ label: c.key, rm: () => sel.on.splice(sel.on.indexOf(c), 1) }))];
      el.innerHTML = (items.length
        ? items.map((c, i) => `<span class="mchip">${esc(c.label)}<button type="button" data-rm="${i}" aria-label="Remove ${esc(c.label)}">×</button></span>`).join("")
          + (items.length > 1 ? `<button type="button" class="linkish mchip-clear" data-clear>Clear</button>` : "")
        : `<span class="mchip-all">${esc(opts.empty || "Showing all of LA County")}</span>`)
        + `<button type="button" class="mchip-add" data-add>+ ${items.length ? "Add a place" : "Add your place"}</button>`
        + `<a class="mchip-map" href="places.html">or pick on a map</a>`;
      el.onclick = e => {
        const r = e.target.closest("[data-rm]");
        if (r) { items[Number(r.dataset.rm)].rm(); onChange(); }
        if (e.target.closest("[data-clear]")) { sel.places.length = 0; sel.on.length = 0; onChange(); }
        if (e.target.closest("[data-add]") && opts.input) { opts.input.focus(); opts.input.scrollIntoView({ block: "center", behavior: "smooth" }); }
      };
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
    return { resolveCorridor, classify, suggestions, matches, attach, loadMine, saveMine, keepLinks, chips, exact };
  }

  // ---------- project map layers: same look on every page ----------
  // Colour says what kind of project it is; the shape says how exact it is:
  //   a solid line = the agency's own linework · a soft band = where it runs (no official route published)
  //   a filled outline = the site or parcels · a dashed outline = the area it covers.
  const SEA = "#1b6b88";
  const CATS = [
    { key: "transit", label: "Transit", color: "#6447c9" },
    { key: "highway", label: "Freeways and highways", color: "#e07a00" },
    { key: "street", label: "Streets and roads", color: "#1b7fa8" },
    { key: "water", label: "Water and drainage", color: "#0f9b84" },
    { key: "development", label: "Building and land use", color: "#c2407a" },
  ];
  const COLOR = ["match", ["get", "cat"], ...CATS.flatMap(c => [c.key, c.color]), SEA];
  const W = (a, b, c) => ["interpolate", ["linear"], ["zoom"], 8, a, 12, b, 16, c];
  const isLayer = k => Array.isArray(k) ? ["in", ["get", "layer"], ["literal", k]] : ["==", ["get", "layer"], k];
  const LINES = ["project", "route_area"];
  const catDot = key => { const c = CATS.find(x => x.key === key); return c ? `<i class="catdot" style="background:${c.color}" title="${c.label}" aria-hidden="true"></i>` : ""; };
  // Lines are drawn like the road or track they follow, highlighted in the project's colour:
  //   road  = white casing, colour, thin white centre line (reads as "this freeway / this street")
  //   rail  = white casing, colour, white dashes (reads as "these tracks")
  const isStyle = k => ["all", isLayer("project"), ["==", ["get", "style"], k]];
  function projectLayers(map, src) {
    map.addLayer({ id: "p-area", type: "fill", source: src, filter: isLayer("area"), paint: { "fill-color": COLOR, "fill-opacity": 0.05 } });
    map.addLayer({ id: "p-area-line", type: "line", source: src, filter: isLayer("area"), paint: { "line-color": COLOR, "line-width": 1.6, "line-dasharray": [3, 2] } });
    map.addLayer({ id: "p-band", type: "fill", source: src, filter: isLayer("band"), paint: { "fill-color": COLOR, "fill-opacity": W(0.14, 0.16, 0.12) } });
    // where a project runs, without an official route: a wide soft band in its colour
    map.addLayer({ id: "p-route-area", type: "line", source: src, filter: isLayer("route_area"), layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": COLOR, "line-width": W(7, 16, 48), "line-opacity": 0.26, "line-blur": W(1, 3, 8) } });
    map.addLayer({ id: "p-site", type: "fill", source: src, filter: isLayer("site"), paint: { "fill-color": COLOR, "fill-opacity": 0.28 } });
    map.addLayer({ id: "p-site-line", type: "line", source: src, filter: isLayer("site"), paint: { "line-color": COLOR, "line-width": 2 } });
    // soft glow so a highlighted road stands out from the basemap's own roads
    map.addLayer({ id: "p-glow", type: "line", source: src, filter: isLayer("project"), layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": COLOR, "line-width": W(9, 16, 30), "line-opacity": 0.18, "line-blur": W(2, 4, 8) } });
    map.addLayer({ id: "p-case", type: "line", source: src, filter: isLayer("project"), layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": W(5, 9, 17), "line-opacity": 0.95 } });
    map.addLayer({ id: "p-line", type: "line", source: src, filter: isLayer("project"), layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": COLOR, "line-width": W(3.5, 6.5, 13) } });
    map.addLayer({ id: "p-center", type: "line", source: src, filter: isStyle("road"), minzoom: 10, layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": W(0.6, 1.4, 2.6), "line-opacity": 0.9 } });
    map.addLayer({ id: "p-ties", type: "line", source: src, filter: isStyle("rail"), minzoom: 10,
      paint: { "line-color": "#ffffff", "line-width": W(0.8, 2, 4), "line-dasharray": [1.2, 1.6] } });
    map.addLayer({ id: "p-hl", type: "line", source: src, filter: ["==", ["get", "project_id"], "__none__"], layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#15171a", "line-width": W(4, 7, 13), "line-opacity": 0.85 } });
    map.addLayer({ id: "p-hit", type: "line", source: src, filter: isLayer(LINES), paint: { "line-width": 26, "line-opacity": 0 } });
    map.addLayer({ id: "p-stop", type: "circle", source: src, filter: isLayer("stop"),
      paint: { "circle-radius": W(2.5, 4.5, 6.5), "circle-color": "#ffffff", "circle-stroke-color": COLOR, "circle-stroke-width": W(1.5, 2.2, 3) } });
    const LABEL = { "symbol-placement": "line", "text-font": ["DIN Pro Medium", "Arial Unicode MS Regular"], "text-max-angle": 30, "text-padding": 6 };
    const LPAINT = { "text-color": ["match", ["get", "cat"], ...CATS.flatMap(c => [c.key, c.color]), "#15171a"], "text-halo-color": "#ffffff", "text-halo-width": 2.2 };
    // Every line names its project once you're zoomed in, so it's clear what each highlighted road is.
    map.addLayer({ id: "p-name", type: "symbol", source: src, filter: isLayer(LINES), minzoom: 12.5,
      layout: { ...LABEL, "text-field": ["get", "name"], "text-size": 12.5, "symbol-spacing": 500 }, paint: LPAINT });
    // Names along the lines of the projects being shown (set by fadeOthers / highlightProject), from further out.
    map.addLayer({ id: "p-label", type: "symbol", source: src, filter: ["==", ["get", "project_id"], "__none__"], minzoom: 10, maxzoom: 12.5,
      layout: { ...LABEL, "text-field": ["get", "name"], "text-size": 12.5, "symbol-spacing": 420 }, paint: LPAINT });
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
  const PROJECT_LAYERS = ["p-area", "p-area-line", "p-band", "p-route-area", "p-site", "p-site-line", "p-glow", "p-case", "p-line",
    "p-center", "p-ties", "p-hit", "p-stop", "p-name", "venues"];
  const BASE = new WeakMap();
  // Show only these projects (null = all).
  function showProjects(map, ids) {
    if (!BASE.has(map)) BASE.set(map, Object.fromEntries(PROJECT_LAYERS.filter(l => map.getLayer(l)).map(l => [l, map.getFilter(l)])));
    for (const [lid, base] of Object.entries(BASE.get(map))) {
      map.setFilter(lid, ids ? ["all", base, ["in", ["get", "project_id"], ["literal", ids]]] : base);
    }
  }
  // Keep everything visible but fade what's outside the current results.
  function fadeOthers(map, ids) {
    const on = ids ? ["in", ["get", "project_id"], ["literal", ids]] : true;
    const o = (hi, lo) => ids ? ["case", on, hi, lo] : hi;
    if (!map.getLayer("p-line")) return;
    map.setPaintProperty("p-line", "line-opacity", o(1, 0.3));
    map.setPaintProperty("p-case", "line-opacity", o(0.95, 0.3));
    map.setPaintProperty("p-glow", "line-opacity", o(0.18, 0));
    map.setPaintProperty("p-center", "line-opacity", o(0.9, 0.3));
    map.setPaintProperty("p-ties", "line-opacity", o(1, 0.3));
    map.setPaintProperty("p-name", "text-opacity", o(1, 0.35));
    map.setPaintProperty("p-band", "fill-opacity", o(0.16, 0.04));
    map.setPaintProperty("p-site", "fill-opacity", o(0.28, 0.06));
    map.setPaintProperty("p-area", "fill-opacity", o(0.05, 0.02));
    if (map.getLayer("p-route-area")) map.setPaintProperty("p-route-area", "line-opacity", o(0.3, 0.08));
    if (map.getLayer("p-stop")) map.setPaintProperty("p-stop", "circle-opacity", o(1, 0.3)), map.setPaintProperty("p-stop", "circle-stroke-opacity", o(1, 0.3));
    if (map.getLayer("venues")) map.setPaintProperty("venues", "icon-opacity", o(1, 0.3));
    labelProjects(map, ids && ids.length <= 15 ? ids : null);
  }
  function labelProjects(map, ids) {
    if (map.getLayer("p-label")) map.setFilter("p-label", ids && ids.length
      ? ["all", isLayer(LINES), ["in", ["get", "project_id"], ["literal", ids]]] : ["==", ["get", "project_id"], "__none__"]);
  }
  function highlightProject(map, id) {
    if (map.getLayer("p-hl")) map.setFilter("p-hl", ["all", isLayer(LINES), ["==", ["get", "project_id"], id || "__none__"]]);
    if (id) labelProjects(map, [id]);
  }
  // Areas first and lines last, so a tap on a line over an area opens the line's project.
  const CLICKABLE = ["p-area", "p-band", "p-site", "p-hit"];
  // Everything under a tap (with some slack for fingers): the meeting pin if there is one, else every project there.
  function pickAt(map, point) {
    const pad = matchMedia("(pointer: coarse)").matches ? 14 : 6;
    const box = [[point.x - pad, point.y - pad], [point.x + pad, point.y + pad]];
    const layers = [...CLICKABLE, "venues"].filter(l => map.getLayer(l));
    const fs = map.queryRenderedFeatures(box, { layers });
    const venue = fs.find(f => f.layer.id === "venues");
    // lines before areas: a tap on a road inside a big area means the road
    const rank = f => f.layer.id === "p-hit" ? 0 : f.layer.id === "p-site" ? 1 : 2;
    const ids = [...new Set(fs.filter(f => f.layer.id !== "venues").sort((a, b) => rank(a) - rank(b)).map(f => f.properties.project_id))];
    return { venue, ids, features: fs };
  }
  // The map key, shared by every map: what each mark means, and that tapping one opens it.
  const legendHTML = (opts = {}) => `<div class="legend">
      <div class="lg-cats">${CATS.map(c => `<span><i class="sw dot" style="background:${c.color}"></i>${c.label}</span>`).join("")}</div>
      <div class="lg-shapes">
        <span><i class="sw road"></i>Road or track the project is on</span>
        <span><i class="sw soft"></i>Where it runs (exact route not published)</span>
        <span><i class="sw site"></i>Site or area</span>
        <span><i class="sw pin"></i>Meeting place</span>
        ${opts.places ? `<span><i class="sw yours"></i>Your places</span>` : ""}
      </div>
      <span class="legend-tip">Tap a highlighted road, line or shape to see its project</span>
    </div>`;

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

  return { CATS, catDot, pickAt, projectLayers, showProjects, fadeOthers, highlightProject, labelProjects, legendHTML, CLICKABLE, makeSearch, fmt, eventLabel, inDays, upcomingOf, listNames, KIND, esc, norm, getJSON, placeIndex, phaseIcon, PHASES, hoverTip, reduceMotion, miles, circle, mask, bounds, tidy, fc, mapReady, keepPopupInView, frame };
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

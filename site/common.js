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

  return { esc, norm, getJSON, placeIndex, phaseIcon, PHASES, hoverTip, reduceMotion, miles, circle, mask, bounds, tidy, fc, mapReady, keepPopupInView, frame };
})();

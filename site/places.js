// All places: a big list of buttons, or a map to look around and pick places or a radius.
(async function () {
  const C = window.Civic, esc = C.esc, cfg = window.CIVICLA_CONFIG || {};
  const [data, placesFC] = await Promise.all([C.getJSON("data/places.json"), C.getJSON("data/places.geojson")]);

  // ---------- list view: categories first, then big place buttons with outlines ----------
  const shapeOf = new Map(placesFC.features.map(f => [f.properties.name, f.geometry]));
  const groupOf = new Map(data.groups.flatMap(g => g.places.map(p => [p.name, g])));

  // Small SVG outline of one or more shapes, scaled to fit (with a latitude correction).
  function outline(geoms, size = 64, stroke = 1.4, fill = "#eef0ee") {
    const rings = geoms.flatMap(g => g.type === "Polygon" ? [g.coordinates[0]] : g.type === "MultiPolygon" ? g.coordinates.map(p => p[0]) : []);
    if (!rings.length) return "";
    let [x0, y0, x1, y1] = [180, 90, -180, -90];
    rings.forEach(r => r.forEach(([x, y]) => { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }));
    const k = Math.cos(((y0 + y1) / 2) * Math.PI / 180);
    const w = (x1 - x0) * k || 1e-6, h = (y1 - y0) || 1e-6, pad = 3;
    const s = (size - pad * 2) / Math.max(w, h);
    const ox = pad + ((size - pad * 2) - w * s) / 2, oy = pad + ((size - pad * 2) - h * s) / 2;
    const d = rings.map(r => {
      const step = Math.max(1, Math.floor(r.length / 90));
      const pts = r.filter((_, i) => i % step === 0);
      return "M" + pts.map(([x, y]) => `${(ox + (x - x0) * k * s).toFixed(1)},${(oy + (y1 - y) * s).toFixed(1)}`).join("L") + "Z";
    }).join("");
    return `<svg class="shape" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" aria-hidden="true">
      <path d="${d}" fill="${fill}" stroke="#15171a" stroke-width="${stroke}" stroke-linejoin="round" fill-rule="evenodd"/></svg>`;
  }

  const root = document.getElementById("groups");
  const pf = document.getElementById("pf");
  const placeButton = (p, showGroup) => `
    <a class="place" href="./?place=${encodeURIComponent(p.name)}">
      ${outline([shapeOf.get(p.name)].filter(Boolean), 56, 1.3)}
      <span class="pl-text"><span class="pl-name">${esc(p.name)}</span>
        ${showGroup ? `<small class="muted">${esc(groupOf.get(p.name).title)}</small>` : ""}
        ${p.projects ? `<small class="count">${p.projects} project${p.projects > 1 ? "s" : ""}</small>` : ""}</span>
    </a>`;

  function renderList() {
    const q = C.norm(pf.value || "");
    const gid = location.hash.slice(1);
    const g = data.groups.find(x => x.id === gid);
    if (q) {
      const hits = data.groups.flatMap(x => x.places).filter(p => C.norm(p.name).includes(q));
      root.innerHTML = `<p class="crumb">${hits.length} place${hits.length === 1 ? "" : "s"} match “${esc(pf.value)}”</p>
        <div class="grid">${hits.map(p => placeButton(p, true)).join("")}</div>`;
    } else if (g) {
      root.innerHTML = `<p class="crumb"><a href="#">← All categories</a></p>
        <h2 class="group-title">${esc(g.title)} <span>· ${g.places.length}</span></h2>
        <div class="grid">${g.places.map(p => placeButton(p, false)).join("")}</div>`;
    } else {
      root.innerHTML = `<div class="cats">${data.groups.map(x => `
        <a class="cat" href="#${x.id}">
          ${outline(x.places.map(p => shapeOf.get(p.name)).filter(Boolean), 132, 0.6, "#f4f2ed")}
          <span class="cat-text"><b>${esc(x.title)}</b><span class="count">${x.places.length} places</span></span>
          <span class="pc-go" aria-hidden="true">→</span>
        </a>`).join("")}</div>`;
    }
  }
  pf.addEventListener("input", renderList);
  window.addEventListener("hashchange", () => { pf.value = ""; renderList(); window.scrollTo(0, 0); });
  renderList();

  // ---------- map view ----------
  const vList = document.getElementById("v-list"), vMap = document.getElementById("v-map");
  const mapview = document.getElementById("mapview");
  if (!C.mapReady(cfg)) { document.querySelector(".seg").hidden = true; return; }

  let map = null, picked = [], lastSpot = null;
  // Pick the most specific area: neighborhoods instead of all of Los Angeles / Long Beach.
  const pickable = C.fc(placesFC.features.filter(f => !f.properties.split));

  function show(view) {
    const isMap = view === "map";
    vList.setAttribute("aria-pressed", String(!isMap));
    vMap.setAttribute("aria-pressed", String(isMap));
    root.hidden = isMap; mapview.hidden = !isMap;
    pf.hidden = isMap;
    if (isMap && !map) initMap();
    if (isMap && map) map.resize();
    history.replaceState(null, "", isMap ? "?view=map" : location.pathname + location.hash);
  }
  vList.addEventListener("click", () => show("list"));
  vMap.addEventListener("click", () => show("map"));

  function updatePanel() {
    const body = document.getElementById("pick-body");
    document.getElementById("pick-help").hidden = picked.length > 0;
    body.hidden = !picked.length;
    const list = picked.map(f => f.properties.name);
    const named = list.length <= 2 ? list.join(" and ") : list.slice(0, -1).join(", ") + " and " + list.at(-1);
    document.getElementById("pick-names").innerHTML = picked.map((f, i) =>
      `<span class="chip">${esc(f.properties.name)}<button type="button" data-remove="${i}" aria-label="Remove ${esc(f.properties.name)}">×</button></span>`).join("");
    const go = document.getElementById("pick-go");
    go.href = "./?place=" + encodeURIComponent(list.join(","));
    go.textContent = `See projects in ${list.length > 1 ? "these " + list.length + " places" : list[0] || ""}`;
    document.querySelectorAll("#pick [data-mi]").forEach(a => {
      a.href = lastSpot ? `./?near=${lastSpot[1].toFixed(5)},${lastSpot[0].toFixed(5)},${a.dataset.mi}` : "#";
    });
    if (!map || !map.getSource("sel")) return;
    map.getSource("sel").setData(C.fc(picked));
    map.getSource("mask").setData(C.fc(picked.length ? [C.mask(picked)] : []));
  }

  function initMap() {
    mapboxgl.accessToken = cfg.mapboxToken;
    try {
      map = new mapboxgl.Map({ container: "pmap", style: "mapbox://styles/mapbox/light-v11",
        center: [-118.36, 34.08], zoom: 9.6, cooperativeGestures: true });
    } catch (err) {
      console.warn("map failed:", err); document.querySelector(".seg").hidden = true; show("list"); return;
    }
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      map.addSource("places", { type: "geojson", data: pickable, promoteId: "id" });
      map.addSource("mask", { type: "geojson", data: C.fc([]) });
      map.addSource("sel", { type: "geojson", data: C.fc([]) });
      map.addLayer({ id: "places-hit", type: "fill", source: "places", paint: { "fill-color": "#000", "fill-opacity": 0 } });
      map.addLayer({ id: "places-hover-fill", type: "fill", source: "places",
        paint: { "fill-color": "#1f6f8b", "fill-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.12, 0] } });
      map.addLayer({ id: "places-hover", type: "line", source: "places",
        paint: { "line-color": "#1f6f8b", "line-width": 2, "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.9, 0] } });
      map.addLayer({ id: "mask", type: "fill", source: "mask", paint: { "fill-color": "#1b1d21", "fill-opacity": 0.1 } });
      map.addLayer({ id: "sel-fill", type: "fill", source: "sel", paint: { "fill-color": "#ffffff", "fill-opacity": 0.25 } });
      map.addLayer({ id: "sel-line", type: "line", source: "sel", paint: { "line-color": "#111111", "line-width": 1.5 } });
      map.addSource("pulse", { type: "geojson", data: C.fc([]) });
      map.addLayer({ id: "pulse", type: "line", source: "pulse", paint: { "line-color": "#111111", "line-width": 6, "line-opacity": 0 } });
      const tip = C.hoverTip(map.getContainer());
      const countOf = new Map(data.groups.flatMap(g => g.places.map(p => [p.name, p.projects])));
      const kindLabel = q => q.kind === "city" ? "City" : q.kind === "neighborhood" ? `Neighborhood · ${q.parent}` : "Unincorporated community";
      function pulse(f) {
        if (C.reduceMotion()) return;
        map.getSource("pulse").setData(C.fc([f]));
        const t0 = performance.now();
        (function step(t) {
          const k = Math.min(1, (t - t0) / 450);
          map.setPaintProperty("pulse", "line-width", 6 - 4.5 * k);
          map.setPaintProperty("pulse", "line-opacity", 0.8 * (1 - k));
          if (k < 1) requestAnimationFrame(step);
        })(t0);
      }

      let hovered = null;
      map.on("mousemove", "places-hit", e => {
        const id = e.features[0].id;
        if (hovered !== null && hovered !== id) map.setFeatureState({ source: "places", id: hovered }, { hover: false });
        hovered = id; map.setFeatureState({ source: "places", id }, { hover: true });
        map.getCanvas().style.cursor = "pointer";
        const q = e.features[0].properties, n = countOf.get(q.name) || 0;
        const isPicked = picked.some(f => f.properties.name === q.name);
        tip.show(`<b>${esc(q.name)}</b><span>${esc(kindLabel(q))}${n ? ` · ${n} project${n > 1 ? "s" : ""}` : ""}</span>
          <span class="tip-act">${isPicked ? "Click to remove" : picked.length ? "Click to add" : "Click to pick"}</span>`, e.point);
      });
      map.on("mouseleave", "places-hit", () => {
        if (hovered !== null) map.setFeatureState({ source: "places", id: hovered }, { hover: false });
        hovered = null; map.getCanvas().style.cursor = ""; tip.hide();
      });
      map.on("click", "places-hit", e => {
        const name = e.features[0].properties.name;
        const f = placesFC.features.find(x => x.properties.name === name);
        lastSpot = [e.lngLat.lng, e.lngLat.lat];
        const i = picked.indexOf(f);
        if (i >= 0) picked.splice(i, 1); else { picked.push(f); pulse(f); }
        updatePanel();
        tip.hide();
        // Keep every picked place in view (clear of the panel), without zooming in on its own.
        const panel = document.getElementById("pick").getBoundingClientRect();
        const wide = map.getContainer().clientWidth > 700;
        C.frame(map, picked, { maxZoom: map.getZoom(),
          padding: wide ? { top: 48, bottom: 48, right: 48, left: panel.width + 48 } : { top: 32, right: 24, left: 24, bottom: panel.height + 32 } });
      });
      updatePanel();
    });
  }
  document.getElementById("pick-names").addEventListener("click", e => {
    const b = e.target.closest("[data-remove]");
    if (!b) return;
    picked.splice(Number(b.dataset.remove), 1);
    updatePanel();
  });
  document.getElementById("pick-clear").addEventListener("click", () => { picked = []; lastSpot = null; updatePanel(); });

  if (new URLSearchParams(location.search).get("view") === "map") show("map");
})();

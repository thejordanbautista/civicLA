// All places: a big list of buttons, or a map to look around and pick places or a radius.
(async function () {
  const C = window.Civic, esc = C.esc, cfg = window.CIVICLA_CONFIG || {};
  const [data, placesFC] = await Promise.all([C.getJSON("data/places.json"), C.getJSON("data/places.geojson")]);

  // ---------- list view ----------
  const root = document.getElementById("groups");
  root.innerHTML = data.groups.map(g => `
    <section class="group">
      <h2>${esc(g.title)} <span>· ${g.places.length}</span></h2>
      ${g.places.length ? `<div class="grid">${g.places.map(p => `
        <a class="place" data-name="${esc(C.norm(p.name))}" href="./?place=${encodeURIComponent(p.name)}">
          ${esc(p.name)}${p.projects ? `<small>${p.projects} project${p.projects > 1 ? "s" : ""}</small>` : ""}
        </a>`).join("")}</div>` : `<p class="fine">Added as projects list them.</p>`}
    </section>`).join("");
  const pf = document.getElementById("pf");
  pf.addEventListener("input", () => {
    const q = C.norm(pf.value);
    document.querySelectorAll(".place").forEach(a => { a.hidden = q && !a.dataset.name.includes(q); });
    document.querySelectorAll(".group").forEach(g => { g.hidden = q && !g.querySelector(".place:not([hidden])"); });
  });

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
    history.replaceState(null, "", isMap ? "?view=map" : location.pathname);
  }
  vList.addEventListener("click", () => show("list"));
  vMap.addEventListener("click", () => show("map"));

  function updatePanel() {
    const body = document.getElementById("pick-body");
    document.getElementById("pick-help").hidden = picked.length > 0;
    body.hidden = !picked.length;
    const list = picked.map(f => f.properties.name);
    const named = list.length <= 2 ? list.join(" and ") : list.slice(0, -1).join(", ") + " and " + list.at(-1);
    document.getElementById("pick-names").innerHTML = `<b>${esc(named)}</b>`;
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
      map.addLayer({ id: "places-hover", type: "line", source: "places",
        paint: { "line-color": "#111", "line-width": 1, "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.6, 0] } });
      map.addLayer({ id: "mask", type: "fill", source: "mask", paint: { "fill-color": "#1b1d21", "fill-opacity": 0.1 } });
      map.addLayer({ id: "sel-line", type: "line", source: "sel", paint: { "line-color": "#111111", "line-width": 1.5 } });

      let hovered = null;
      map.on("mousemove", "places-hit", e => {
        const id = e.features[0].id;
        if (hovered !== null && hovered !== id) map.setFeatureState({ source: "places", id: hovered }, { hover: false });
        hovered = id; map.setFeatureState({ source: "places", id }, { hover: true });
        map.getCanvas().style.cursor = "pointer";
        map.getCanvas().title = e.features[0].properties.name;
      });
      map.on("mouseleave", "places-hit", () => {
        if (hovered !== null) map.setFeatureState({ source: "places", id: hovered }, { hover: false });
        hovered = null; map.getCanvas().style.cursor = ""; map.getCanvas().title = "";
      });
      map.on("click", "places-hit", e => {
        const name = e.features[0].properties.name;
        const f = placesFC.features.find(x => x.properties.name === name);
        lastSpot = [e.lngLat.lng, e.lngLat.lat];
        const i = picked.indexOf(f);
        if (i >= 0) picked.splice(i, 1); else picked.push(f);
        updatePanel();
        // Keep every picked place in view (clear of the panel), without zooming in on its own.
        const panel = document.getElementById("pick").getBoundingClientRect();
        const wide = map.getContainer().clientWidth > 700;
        C.frame(map, picked, { maxZoom: map.getZoom(),
          padding: wide ? { top: 48, bottom: 48, right: 48, left: panel.width + 48 } : { top: 32, right: 24, left: 24, bottom: panel.height + 32 } });
      });
      updatePanel();
    });
  }
  document.getElementById("pick-clear").addEventListener("click", () => { picked = []; lastSpot = null; updatePanel(); });

  if (new URLSearchParams(location.search).get("view") === "map") show("map");
})();

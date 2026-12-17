// CivicLA: one search box, a map, and an upcoming list. No AI, no accounts.
(async function () {
  const cfg = window.CIVICLA_CONFIG || {};
  const [projects, events, geo] = await Promise.all([
    fetch("data/projects.json").then(r => r.json()),
    fetch("data/events.json").then(r => r.json()),
    fetch("data/map.geojson").then(r => r.json()),
  ]);
  const byId = Object.fromEntries(projects.map(p => [p.id, p]));
  const now = new Date();
  const upcoming = events.filter(e => new Date(e.end || e.start) >= now);
  const place = new URLSearchParams(location.search).get("place") || "";
  let query = "";

  // ---------- wording (keep it neutral and factual) ----------
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const tz = { timeZone: "America/Los_Angeles" };
  const day = iso => new Date(iso).toLocaleDateString("en-US", { ...tz, weekday: "short", month: "short", day: "numeric" });
  const time = iso => new Date(iso).toLocaleTimeString("en-US", { ...tz, hour: "numeric", minute: "2-digit" });
  const label = e => e.kind === "comment_deadline" ? "Comments due" : "Public meeting";
  const when = e => e.kind === "comment_deadline" ? day(e.start)
    : `${day(e.start)} · ${time(e.start)}${e.end ? "–" + time(e.end) : ""}`;

  // ---------- filtering ----------
  const placesOf = p => (p.affected_places || []).map(a => a.place);
  function matches(p) {
    if (place && !placesOf(p).some(n => n.toLowerCase() === place.toLowerCase())
        && !(p.affected_parents || []).includes(place)) return false;
    if (!query) return true;
    const hay = [p.name, p.agency, p.summary, ...placesOf(p)].join(" ").toLowerCase();
    return query.toLowerCase().split(/\s+/).every(t => hay.includes(t));
  }
  const reasonFor = p => {
    const hit = (p.affected_places || []).find(a => a.place.toLowerCase() === place.toLowerCase());
    return hit ? `Listed for ${hit.place} because: ${hit.reason}` : "";
  };

  // ---------- one project card, used in the map popup and the dialog ----------
  function projectCard(p, headingId) {
    const next = upcoming.find(e => e.project_id === p.id);
    return `<div class="card-body">
      <span class="tag">${esc(p.phase)}</span>
      <h3${headingId ? ` id="${headingId}"` : ""}>${esc(p.name)}</h3>
      <p>${esc(p.summary)}</p>
      ${place && reasonFor(p) ? `<p class="muted">${esc(reasonFor(p))}</p>` : ""}
      <dl>
        <dt>Decision by</dt><dd>${esc(p.decided_by)}</dd>
        <dt>Listed for</dt><dd>${esc(placesOf(p).join(", "))}</dd>
      </dl>
      <p class="next">${next ? `<span class="muted">Next: ${label(next)}</span><br><b>${when(next)}</b>${next.venue ? "<br>" + esc(next.venue) : ""}`
        : `<span class="muted">No upcoming meeting found in the sources checked.</span>`}</p>
      <a class="go" href="${esc(p.official_url)}" target="_blank" rel="noopener">Official project page →</a>
    </div>`;
  }

  // ---------- render ----------
  function render() {
    const ids = new Set(projects.filter(matches).map(p => p.id));
    const items = upcoming.filter(e => ids.has(e.project_id));
    document.getElementById("list").innerHTML = items.map(e => `
      <li><a href="#" data-project="${esc(e.project_id)}">
        <b class="d">${day(e.start)}</b>
        <span><b>${label(e)}</b> · ${esc(e.project_name)}<br>
          <span class="muted">${e.kind === "comment_deadline" ? "Comment period closes" : esc(when(e).split(" · ")[1] || "") + (e.venue ? " · " + esc(e.venue) : "")}</span></span>
        <span class="arrow" aria-hidden="true">→</span>
      </a></li>`).join("")
      || `<li class="empty">No upcoming meeting found in the sources checked.</li>`;
    if (map && map.isStyleLoaded()) {
      const f = ["in", ["get", "project_id"], ["literal", [...ids]]];
      map.setFilter("project-line", ["all", ["==", ["get", "layer"], "project"], f]);
      map.setFilter("venue-pins", ["all", ["==", ["get", "layer"], "venue"], f]);
    }
  }

  if (place) {
    const s = document.getElementById("showing");
    s.hidden = false;
    s.innerHTML = `Showing <b>${esc(place)}</b> · <a href="./">Clear</a>`;
  }

  // ---------- map ----------
  let map = null;
  const mapEl = document.getElementById("map");
  if (!window.mapboxgl || !cfg.mapboxToken || cfg.mapboxToken.includes("REPLACE")) {
    mapEl.innerHTML = '<div class="map-off">The map appears once a Mapbox token is added. The list below still works.</div>';
  } else if (mapboxgl.supported && !mapboxgl.supported()) {
    mapEl.innerHTML = '<div class="map-off">This browser can\'t show the map. The list below has everything.</div>';
  } else try {
    mapboxgl.accessToken = cfg.mapboxToken;
    map = new mapboxgl.Map({ container: "map", style: "mapbox://styles/mapbox/light-v11",
      center: cfg.center || [-118.40, 34.10], zoom: cfg.zoom || 10.2, cooperativeGestures: true });
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      map.addSource("civic", { type: "geojson", data: geo });
      map.addLayer({ id: "project-line", type: "line", source: "civic",
        filter: ["==", ["get", "layer"], "project"],
        paint: { "line-color": "#1f6f8b", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 4, 14, 10],
          "line-dasharray": ["case", ["==", ["get", "quality"], "approximate"], ["literal", [2, 1]], ["literal", [1, 0]]] } });
      map.addLayer({ id: "venue-pins", type: "circle", source: "civic",
        filter: ["==", ["get", "layer"], "venue"],
        paint: { "circle-radius": 8, "circle-color": "#d64545", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
      map.on("click", "project-line", e => {
        new mapboxgl.Popup({ maxWidth: "340px" }).setLngLat(e.lngLat)
          .setHTML(projectCard(byId[e.features[0].properties.project_id])).addTo(map);
      });
      map.on("click", "venue-pins", e => {
        const ev = events.find(x => x.id === e.features[0].properties.event_id);
        new mapboxgl.Popup({ maxWidth: "300px" }).setLngLat(e.features[0].geometry.coordinates).setHTML(
          `<div class="card-body"><span class="tag">Meeting location</span><h3>${esc(ev.title)}</h3>
           <p><b>${when(ev)}</b><br>${esc(ev.venue)}<br>${esc(ev.address || "")}</p>
           <p class="muted">For: ${esc(ev.project_name)}</p>
           <a class="go" href="${esc(ev.source_url)}" target="_blank" rel="noopener">Official notice →</a></div>`).addTo(map);
      });
      ["project-line", "venue-pins"].forEach(l => {
        map.on("mouseenter", l, () => map.getCanvas().style.cursor = "pointer");
        map.on("mouseleave", l, () => map.getCanvas().style.cursor = "");
      });
      render();
    });
    map.on("error", e => console.warn("map:", e && e.error));
  } catch (err) {
    console.warn("map failed:", err);
    map = null;
    mapEl.innerHTML = '<div class="map-off">The map couldn\'t load. The list below has everything.</div>';
  }

  // ---------- wiring ----------
  const q = document.getElementById("q");
  q.addEventListener("input", () => { query = q.value.trim(); render(); });
  document.getElementById("search").addEventListener("submit", e => e.preventDefault());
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
  render();
})();

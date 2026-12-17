// Projects page: one search + Community / Type / Phase filters, a list and a map side by side.
// Every filter lives in the URL, so any view can be shared.
(async function () {
  const C = window.Civic, esc = C.esc, cfg = window.CIVICLA_CONFIG || {};
  const [projects, events, geo, placesFC, aliases, corridorDefs, placesData] = await Promise.all([
    C.getJSON("data/projects.json"), C.getJSON("data/events.json"), C.getJSON("data/map.geojson"),
    C.getJSON("data/places.geojson"), C.getJSON("data/aliases.json"), C.getJSON("data/corridors.json"),
    C.getJSON("data/places.json"),
  ]);
  const P = C.placeIndex(placesFC, aliases);
  const S = C.makeSearch(projects, P, corridorDefs);
  const now = new Date();
  const upcoming = events.filter(e => new Date(e.end || e.start) >= now);
  const nextFor = id => upcoming.find(e => e.project_id === id);
  const isOpen = id => upcoming.some(e => e.project_id === id && ["comment_deadline", "listening_session", "hearing"].includes(e.kind));

  // Types: topic, then mode within transportation. Topics with nothing yet are shown, but can't be picked.
  const TOPICS = [
    { key: "transportation", label: "Transportation" },
    { key: "development", label: "Development & housing" },
    { key: "planning", label: "Planning & zoning" },
    { key: "water", label: "Water" },
    { key: "energy", label: "Energy" },
    { key: "data-centers", label: "Data centers" },
  ];
  const MODES = ["Rail", "Bus", "Freeway", "Mixed-mode", "Program"];
  const PHASES = ["Planning", "Design", "Construction", "Operations"];

  // ---------- state + URL ----------
  const st = { sel: { places: [], on: [], near: null, text: "" }, types: new Set(), phases: new Set(), open: false, sort: "next", page: 1, streetsAll: true };
  function readURL() {
    const u = new URLSearchParams(location.search);
    if (u.get("place")) st.sel.places = P.parse(u.get("place").split(",").join(" and "), true).found;
    if (u.get("on")) st.sel.on = u.get("on").split(",").map(S.resolveCorridor).filter(Boolean);
    if (u.get("q")) st.sel.text = u.get("q");
    (u.get("type") || "").split(",").filter(Boolean).forEach(t => st.types.add(t));
    (u.get("phase") || "").split(",").filter(Boolean).forEach(t => st.phases.add(t));
    st.open = u.get("open") === "1";
    st.sort = u.get("sort") || "next";
  }
  function writeURL() {
    const u = new URLSearchParams();
    if (st.sel.places.length) u.set("place", st.sel.places.map(f => f.properties.name).join(","));
    if (st.sel.on.length) u.set("on", st.sel.on.map(c => c.key).join(","));
    if (st.sel.text) u.set("q", st.sel.text);
    if (st.types.size) u.set("type", [...st.types].join(","));
    if (st.phases.size) u.set("phase", [...st.phases].join(","));
    if (st.open) u.set("open", "1");
    if (st.sort !== "next") u.set("sort", st.sort);
    history.replaceState(null, "", u.toString() ? "?" + u : location.pathname);
  }

  // ---------- filtering ----------
  const typeOK = p => !st.types.size || [...st.types].some(t => {
    const [topic, mode] = t.split(":");
    return (p.topics || []).includes(topic) && (!mode || p.mode === mode);
  });
  const phaseOK = p => !st.phases.size || st.phases.has(p.phase);
  function results() {
    st.streetsAll = true;
    let list = projects.filter(p => S.matches(p, st.sel, true));
    if (!list.length && st.sel.on.filter(c => c.kind === "streets").length > 1) {
      st.streetsAll = false; list = projects.filter(p => S.matches(p, st.sel, false));
    }
    list = list.filter(p => typeOK(p) && phaseOK(p) && (!st.open || isOpen(p.id)));
    const nextT = p => { const n = nextFor(p.id); return n ? Date.parse(n.start) : Infinity; };
    const cmp = {
      next: (a, b) => nextT(a) - nextT(b),
      updated: (a, b) => (Date.parse(b.last_checked || 0) || 0) - (Date.parse(a.last_checked || 0) || 0),
      az: () => 0,
    }[st.sort];
    return list.sort((a, b) => cmp(a, b) || a.name.localeCompare(b.name));
  }
  // Counts shown next to each option, given the other filters.
  function countWith(override) {
    const saved = { types: st.types, phases: st.phases };
    Object.assign(st, override);
    const n = projects.filter(p => S.matches(p, st.sel, true) && typeOK(p) && phaseOK(p) && (!st.open || isOpen(p.id))).length;
    Object.assign(st, saved);
    return n;
  }

  // ---------- filter panels ----------
  function renderPanels() {
    // Community: places that have projects, plus anything already picked.
    const picked = new Set(st.sel.places.map(f => f.properties.name));
    const withProjects = placesData.groups.flatMap(g => g.places).filter(p => p.projects > 0 || picked.has(p.name));
    const cq = C.norm(document.getElementById("cq").value || "");
    let opts = withProjects.filter(p => !cq || C.norm(p.name).includes(cq));
    if (cq.length >= 2) P.suggest(cq, 6).forEach(f => { if (!opts.some(o => o.name === f.properties.name)) opts.push({ name: f.properties.name, projects: 0 }); });
    document.getElementById("c-list").innerHTML = opts.map(p => `
      <label class="opt"><input type="checkbox" data-place="${esc(p.name)}" ${picked.has(p.name) ? "checked" : ""}>
        <span>${esc(p.name)}</span><small>${p.projects || ""}</small></label>`).join("")
      || `<p class="muted small-l">No match. Try another name.</p>`;

    document.getElementById("t-list").innerHTML = TOPICS.map(t => {
      const n = countWith({ types: new Set([t.key]) });
      const sub = t.key === "transportation" ? MODES.map(m => {
        const k = `transportation:${m}`, c = countWith({ types: new Set([k]) });
        return c || st.types.has(k) ? `<label class="opt sub"><input type="checkbox" data-type="${k}" ${st.types.has(k) ? "checked" : ""}><span>${m}</span><small>${c}</small></label>` : "";
      }).join("") : "";
      return `<label class="opt ${n ? "" : "off"}"><input type="checkbox" data-type="${t.key}" ${st.types.has(t.key) ? "checked" : ""} ${n || st.types.has(t.key) ? "" : "disabled"}>
        <span>${t.label}</span><small>${n || "none yet"}</small></label>${sub}`;
    }).join("");

    document.getElementById("ph-list").innerHTML = PHASES.map(ph => {
      const n = countWith({ phases: new Set([ph]) });
      return `<label class="opt ${n ? "" : "off"}"><input type="checkbox" data-phase="${ph}" ${st.phases.has(ph) ? "checked" : ""} ${n || st.phases.has(ph) ? "" : "disabled"}>
        ${C.phaseIcon(ph, 24)}<span>${ph}</span><small>${n || "none"}</small></label>`;
    }).join("");

    const sumC = document.querySelector("#dd-community summary"), sumT = document.querySelector("#dd-type summary"), sumP = document.querySelector("#dd-phase summary");
    sumC.textContent = st.sel.places.length ? `Community · ${st.sel.places.length}` : "Community";
    sumT.textContent = st.types.size === 1 ? `Type · ${labelType([...st.types][0])}` : st.types.size ? `Type · ${st.types.size}` : "Type";
    sumP.textContent = st.phases.size === 1 ? `Phase · ${[...st.phases][0]}` : st.phases.size ? `Phase · ${st.phases.size}` : "Phase";
    [[sumC, st.sel.places.length], [sumT, st.types.size], [sumP, st.phases.size]].forEach(([el, on]) => el.classList.toggle("on", !!on));
    document.getElementById("open").checked = st.open;
    document.getElementById("sort").value = st.sort;
  }
  const labelType = k => { const [t, m] = k.split(":"); return m || TOPICS.find(x => x.key === t).label; };

  // ---------- chips + summary + cards ----------
  function renderChips() {
    const chips = [
      ...st.sel.places.map((f, i) => ({ label: f.properties.name, rm: () => st.sel.places.splice(i, 1) })),
      ...st.sel.on.map((c, i) => ({ label: c.key, rm: () => st.sel.on.splice(i, 1) })),
      ...(st.sel.text ? [{ label: `“${st.sel.text}”`, rm: () => { st.sel.text = ""; } }] : []),
      ...[...st.types].map(t => ({ label: labelType(t), rm: () => st.types.delete(t) })),
      ...[...st.phases].map(p => ({ label: p, rm: () => st.phases.delete(p) })),
      ...(st.open ? [{ label: "Open for comment", rm: () => { st.open = false; } }] : []),
    ];
    const el = document.getElementById("chips");
    el.innerHTML = chips.map((c, i) => `<span class="fchip">${esc(c.label)}<button type="button" data-chip="${i}" aria-label="Remove ${esc(c.label)}">×</button></span>`).join("")
      + (chips.length > 1 ? `<button type="button" class="linkish" id="clearall">Clear all</button>` : "");
    el.onclick = e => {
      const b = e.target.closest("[data-chip]");
      if (b) { chips[Number(b.dataset.chip)].rm(); syncBox(); update(); }
      if (e.target.id === "clearall") clearAll();
    };
  }
  function summaryText(n) {
    const bits = [];
    if (st.sel.places.length) bits.push(`listed for ${C.listNames(st.sel.places.map(f => f.properties.name))}`);
    if (st.sel.on.length) bits.push(`${st.streetsAll || st.sel.on.length < 2 ? "on" : "on any of"} ${C.listNames(st.sel.on.map(c => c.key))}`);
    if (st.sel.text) bits.push(`matching “${esc(st.sel.text)}”`);
    if (st.types.size) bits.push([...st.types].map(labelType).join(", "));
    if (st.phases.size) bits.push([...st.phases].join(", "));
    if (st.open) bits.push("open for comment");
    return `<b>${n} project${n === 1 ? "" : "s"}</b>${bits.length ? " " + bits.join(" · ") : ""}`;
  }
  const PAGE = 20;
  function card(p) {
    const n = nextFor(p.id);
    const along = [...(p.corridors?.freeways || []), ...(p.corridors?.transit || []), ...(p.corridors?.streets || [])].slice(0, 3).join(" · ");
    const places = p.mapped ? (p.places.length > 2 ? `${p.places.slice(0, 2).map(x => x.place).join(", ")} +${p.places.length - 2}` : p.places.map(x => x.place).join(", ")) : "Not on the map yet";
    return `<a class="pcard" href="project.html?id=${encodeURIComponent(p.id)}" data-id="${esc(p.id)}">
      ${C.phaseIcon(p.phase, 44)}
      <span class="pc-body">
        <span class="pc-top"><b>${esc(p.name)}</b><span class="muted pc-ph">${esc(p.phase || "")}</span></span>
        ${p.summary ? `<span class="pc-sum">${esc(p.summary)}</span>` : ""}
        <span class="pc-meta"><span>${esc(p.agency)}</span><span>${esc(places)}</span>${along ? `<span>${esc(along)}</span>` : ""}</span>
        <span class="pc-next ${n ? "" : "none"}">${n ? `${C.fmt.day(n.start)} · ${C.eventLabel(n)}` : "No upcoming dates found"}</span>
      </span></a>`;
  }
  function renderList(list) {
    document.getElementById("summary").innerHTML = summaryText(list.length);
    const shown = list.slice(0, st.page * PAGE);
    document.getElementById("cards").innerHTML = shown.map(card).join("")
      || `<div class="empty-box">No projects match these filters. <button type="button" class="linkish" id="clear2">Clear filters</button></div>`;
    const more = document.getElementById("more");
    more.hidden = list.length <= shown.length;
    more.textContent = `Show more (${list.length - shown.length})`;
    const unm = list.filter(p => !p.mapped).length;
    document.getElementById("mapnote").textContent = unm ? `${unm} of these ${unm === 1 ? "isn't" : "aren't"} on the map yet` : "";
    const c2 = document.getElementById("clear2");
    if (c2) c2.onclick = clearAll;
  }

  // ---------- map ----------
  let map = null, ready = false;
  if (C.mapReady(cfg)) try {
    mapboxgl.accessToken = cfg.mapboxToken;
    map = new mapboxgl.Map({ container: "map", style: "mapbox://styles/mapbox/light-v11", center: [-118.3, 34.05], zoom: 9, cooperativeGestures: true });
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      map.addSource("mask", { type: "geojson", data: C.fc([]) });
      map.addSource("sel", { type: "geojson", data: C.fc([]) });
      map.addSource("civic", { type: "geojson", data: geo });
      map.addLayer({ id: "mask", type: "fill", source: "mask", paint: { "fill-color": "#1b1d21", "fill-opacity": 0.1 } });
      map.addLayer({ id: "sel-line", type: "line", source: "sel", paint: { "line-color": "#111", "line-width": 1.5 } });
      map.addLayer({ id: "pl", type: "line", source: "civic", filter: ["==", ["get", "layer"], "project"], layout: { "line-cap": "round" },
        paint: { "line-color": "#1f6f8b", "line-width": 5, "line-opacity": 0.9,
          "line-dasharray": ["case", ["==", ["get", "quality"], "approximate"], ["literal", [2, 1]], ["literal", [1, 0]]] } });
      map.addLayer({ id: "pl-hl", type: "line", source: "civic", filter: ["==", ["get", "project_id"], ""], layout: { "line-cap": "round" },
        paint: { "line-color": "#15171a", "line-width": 9 } });
      map.addLayer({ id: "pl-hit", type: "line", source: "civic", filter: ["==", ["get", "layer"], "project"], paint: { "line-width": 24, "line-opacity": 0 } });
      map.addLayer({ id: "vp", type: "circle", source: "civic", filter: ["==", ["get", "layer"], "venue"],
        paint: { "circle-radius": 7, "circle-color": "#d64545", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
      const tip = C.hoverTip(map.getContainer());
      map.on("mousemove", "pl-hit", e => {
        map.getCanvas().style.cursor = "pointer";
        const p = projects.find(x => x.id === e.features[0].properties.project_id);
        tip.show(`<b>${esc(p.name)}</b><span>Click to open</span>`, e.point);
        highlight(p.id);
      });
      map.on("mouseleave", "pl-hit", () => { map.getCanvas().style.cursor = ""; tip.hide(); highlight(null); });
      map.on("click", "pl-hit", e => { location.href = "project.html?id=" + encodeURIComponent(e.features[0].properties.project_id); });
      ready = true; drawMap(results(), true);
    });
  } catch (err) { console.warn("map failed:", err); map = null; }
  if (!map) document.getElementById("map").innerHTML = '<div class="map-off">The map isn\'t available here. The list has everything.</div>';

  function highlight(id) {
    if (!ready) return;
    map.setFilter("pl-hl", ["all", ["==", ["get", "layer"], "project"], ["==", ["get", "project_id"], id || ""]]);
    document.querySelectorAll(".pcard").forEach(c => c.classList.toggle("hl", c.dataset.id === id));
  }
  function drawMap(list, frameIt) {
    if (!ready) return;
    const ids = list.map(p => p.id);
    const f = ["in", ["get", "project_id"], ["literal", ids]];
    map.setFilter("pl", ["all", ["==", ["get", "layer"], "project"], f]);
    map.setFilter("pl-hit", ["all", ["==", ["get", "layer"], "project"], f]);
    map.setFilter("vp", ["all", ["==", ["get", "layer"], "venue"], f]);
    const shapes = C.tidy(st.sel.places);
    map.getSource("sel").setData(C.fc(shapes));
    map.getSource("mask").setData(C.fc(shapes.length ? [C.mask(shapes)] : []));
    if (!frameIt) return;
    const feats = shapes.length ? shapes : geo.features.filter(g => g.properties.layer === "project" && ids.includes(g.properties.project_id));
    if (feats.length) C.frame(map, feats, { maxZoom: 13 });
  }

  // ---------- wiring ----------
  const q = document.getElementById("q");
  function syncBox() {
    q.value = [...st.sel.places.map(f => f.properties.name), ...st.sel.on.map(c => c.key), ...(st.sel.text ? [st.sel.text] : [])].join(" and ");
  }
  function applySearch(text, allowPrefix) {
    const t = text.trim();
    if (!t) st.sel = { places: [], on: [], near: null, text: "" };
    else {
      const r = S.classify(t, allowPrefix);
      st.sel = (r.places.length || r.on.length) ? { places: r.places, on: r.on, near: null, text: "" } : { places: [], on: [], near: null, text: t };
    }
    update();
  }
  S.attach(q, document.getElementById("suggest"), applySearch);

  function clearAll() {
    st.sel = { places: [], on: [], near: null, text: "" }; st.types.clear(); st.phases.clear(); st.open = false;
    syncBox(); update();
  }
  function update() {
    st.page = 1;
    const list = results();
    writeURL(); renderPanels(); renderChips(); renderList(list); drawMap(list, true);
  }
  document.getElementById("c-list").addEventListener("change", e => {
    const name = e.target.dataset.place; if (!name) return;
    const f = placesFC.features.find(x => x.properties.name === name);
    if (e.target.checked) st.sel.places.push(f); else st.sel.places = st.sel.places.filter(x => x.properties.name !== name);
    syncBox(); update();
  });
  document.getElementById("cq").addEventListener("input", renderPanels);
  document.getElementById("t-list").addEventListener("change", e => {
    const k = e.target.dataset.type; if (!k) return;
    e.target.checked ? st.types.add(k) : st.types.delete(k); update();
  });
  document.getElementById("ph-list").addEventListener("change", e => {
    const k = e.target.dataset.phase; if (!k) return;
    e.target.checked ? st.phases.add(k) : st.phases.delete(k); update();
  });
  document.getElementById("open").addEventListener("change", e => { st.open = e.target.checked; update(); });
  document.getElementById("sort").addEventListener("change", e => { st.sort = e.target.value; update(); });
  document.getElementById("more").addEventListener("click", () => {
    st.page++; const list = results(); renderList(list);
  });
  // Only one dropdown open at a time; close on outside click or Escape.
  const dds = [...document.querySelectorAll("details.dd")];
  dds.forEach(d => d.addEventListener("toggle", () => { if (d.open) dds.forEach(o => o !== d && (o.open = false)); }));
  document.addEventListener("click", e => { if (!e.target.closest("details.dd")) dds.forEach(d => d.open = false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") dds.forEach(d => d.open = false); });
  // Hover a card → highlight on the map
  const cards = document.getElementById("cards");
  cards.addEventListener("mouseover", e => { const c = e.target.closest(".pcard"); if (c) highlight(c.dataset.id); });
  cards.addEventListener("mouseleave", () => highlight(null));
  // Phone: list / map toggle
  const mt = document.getElementById("maptoggle");
  mt.addEventListener("click", () => {
    const on = !document.body.classList.contains("show-map");
    document.body.classList.toggle("show-map", on);
    mt.setAttribute("aria-pressed", String(on)); mt.textContent = on ? "List" : "Map";
    if (map) setTimeout(() => { map.resize(); drawMap(results(), true); }, 50);
  });

  readURL(); syncBox(); update();
})();

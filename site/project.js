// One project, top to bottom: what it is → next chance to take part → where → where it is in
// the process → all dates, what changed, sources → also listed for these places.
(async function () {
  const C = window.Civic, esc = C.esc, cfg = window.CIVICLA_CONFIG || {}, F = C.fmt;
  const [projects, events, geo] = await Promise.all([
    C.getJSON("data/projects.json"), C.getJSON("data/events.json"), C.getJSON("data/map.geojson"),
  ]);
  const id = new URLSearchParams(location.search).get("id");
  const p = projects.find(x => x.id === id);
  const root = document.getElementById("page");
  if (!p) {
    root.innerHTML = `<h1>Project not found</h1><p>It may have been renamed or removed. <a href="projects.html">See all projects</a>.</p>`;
    return;
  }
  document.title = `${p.name} · coplanla`;
  const now = new Date();
  const evs = events.filter(e => e.project_id === p.id).sort((a, b) => a.start.localeCompare(b.start));
  const upcoming = C.upcomingOf(evs);
  const meet = upcoming.find(e => e.kind !== "comment_deadline");
  const due = upcoming.find(e => e.kind === "comment_deadline");
  const first = meet || due;
  const typeLabel = [(p.topics || [])[0] && ({ transportation: "Transportation", development: "Development & housing", planning: "Planning & zoning", water: "Water", energy: "Energy", "data-centers": "Data centers" }[(p.topics || [])[0]] || p.topics[0]), p.mode].filter(Boolean).join(" · ");
  const corr = [...(p.corridors?.freeways || []), ...(p.corridors?.transit || []), ...(p.corridors?.streets || [])];

  // ---------- 1 + 2: what it is, and the next chance to take part ----------
  const status = first ? (due ? "Comments open" : "Upcoming public meeting") : "No upcoming dates found";
  const facts = [
    ["Type", typeLabel],
    ["Lead agencies", (p.lead_agencies || [p.agency]).join(", ")],
    ["Decision by", p.decided_by],
    ["Est. completion", p.completion ? `${p.completion} (per ${p.lead_agencies?.[0] || p.agency})` : ""],
    ["Address", p.address ? p.address.replace(/, CA\s*\d*$/, "") : ""],
    ["Community plan area", p.plan_area],
    ["Case number", p.case],
    ["Being asked for", (p.requests || []).length ? C.listNames(p.requests) : ""],
    ...milestoneRows(p.milestones),
  ].filter(([, v]) => v);

  function milestoneRows(m) {
    // Public Works' own milestone dates, in the order a project goes through them
    if (!m) return [];
    // [key, label once it has happened, label while it is still ahead]
    const L = [["design_plans_signed", "Design plans signed", "Design plans due"], ["board_adopt", "Board adopted", "Board vote planned"],
               ["advertise", "Bids advertised", "Bids to be advertised"], ["award", "Contract awarded", "Contract award planned"],
               ["actual_start", "Construction started", "Construction starts"], ["projected_finish", "Expected finish", "Expected finish"],
               ["construction_end", "Construction ended", "Construction ends"], ["actual_finish", "Finished", "Finished"],
               ["board_accept", "Board accepted", "Board acceptance planned"]];
    const today = new Date().toISOString().slice(0, 10);
    const seen = new Set();
    return L.filter(([k]) => m[k]).map(([k, done, ahead]) => {
      const label = m[k] <= today ? done : ahead;
      const when = new Date(m[k] + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
      return [label, when];
    }).filter(([l, w]) => !seen.has(w + l.split(" ")[0]) && seen.add(w + l.split(" ")[0]))
      // "Expected finish" and "Construction ends" on the same day say the same thing once
      .filter((row, i, all) => !(row[0] === "Expected finish" && all.some(r => r[0] === "Construction ends" && r[1] === row[1])));
  }
  const tpLinks = !first ? [] : [
    first.agenda_url && first.agenda_url !== first.source_url ? `<a href="${esc(first.agenda_url)}" target="_blank" rel="noopener">Agenda ↗</a>` : "",
    first.online_link ? `<a href="${esc(first.online_link)}" target="_blank" rel="noopener">Join online ↗</a>` : "",
    first.comment_url ? `<a href="${esc(first.comment_url)}" target="_blank" rel="noopener">Send a written comment ↗</a>` : ""].filter(Boolean);
  const takePart = first ? `
    <aside class="takepart" aria-labelledby="tp">
      <h2 id="tp" class="sr">Next chance to take part</h2>
      <div class="tp-date">
        <span class="nd"><span class="nd-m">${F.month(first.start)}</span><span class="nd-d">${F.dom(first.start)}</span></span>
        <span><span class="muted small">${F.weekday(first.start)} · ${C.inDays(first.start).toLowerCase()}</span><br>
          <b class="tp-what">${C.eventLabel(first)}</b><br>
          ${first.kind !== "comment_deadline" ? F.hours(first) : "Comment period closes"}</span>
      </div>
      ${first.item_text ? `<p class="tp-item"><span class="muted small">${esc(first.title)}</span><br>${esc(first.item_text)}</p>` : ""}
      ${first.venue ? `<p class="tp-where">${esc(first.venue)}${first.address ? `<br><span class="muted">${esc(first.address)}</span>` : ""}</p>` : ""}
      <p class="tp-how">${first.kind === "comment_deadline" ? "Send a written comment by the end of this day. Comments go into the official record."
        : first.kind === "hearing" ? "The decision-maker hears from the public before deciding. The notice says how to speak or send a written comment."
        : "A chance to learn about the project and share your input. The notice has the details."}</p>
      <a class="btn" href="${esc(first.source_url || first.agenda_url)}" target="_blank" rel="noopener">${first.kind === "comment_deadline" ? "Official notice" : first.kind === "hearing" ? "Hearing notice" : "Meeting notice"} ↗</a>
      <div class="tp-actions">
        <button type="button" class="btn ghost" id="tp-save">Save to my calendar</button>
        <button type="button" class="btn ghost" id="tp-share">Share</button>
      </div>
      ${tpLinks.length ? `<p class="tp-links">${tpLinks.join("")}</p>` : ""}
      ${first.time_tbd ? `<p class="muted small">The agency hasn't posted a start time yet. The notice will have it.</p>` : ""}
      ${due && due !== first ? `<div class="tp-due"><span><b>Comments due ${F.day(due.start)}</b><br><span class="muted small">${C.inDays(due.start)}</span></span>
        <a href="${esc(due.source_url)}" target="_blank" rel="noopener">How to comment ↗</a></div>` : ""}
      ${upcoming.length > 2 || (upcoming.length === 2 && !(due && due !== first)) ? `<a class="small-link" href="#dates">${upcoming.length - (due && due !== first ? 2 : 1)} more upcoming date${upcoming.length > 3 ? "s" : ""}</a>` : ""}
    </aside>` : `
    <aside class="takepart quiet" aria-labelledby="tp">
      <h2 id="tp" class="sr">Next chance to take part</h2>
      <p>No upcoming meetings or comment periods yet.</p>
      <a class="btn ghost" href="${esc(p.official_url)}" target="_blank" rel="noopener">Official project page ↗</a>
    </aside>`;

  // ---------- 4: where it is in the process ----------
  const GENERIC = ["Planning", "Design", "Construction", "Operations"];
  let steps = p.steps;
  if (!steps && GENERIC.includes(p.phase)) {
    const i = GENERIC.indexOf(p.phase);
    steps = GENERIC.map((name, k) => ({ name, when: k === i ? "Current phase" : "", status: k < i ? "done" : k === i ? "current" : "next" }));
    if (p.completion) steps[steps.length - 1].when = `Est. ${p.completion}`;
  }
  const process = steps ? `
    <div aria-labelledby="proc">
      <h2 id="proc">How it gets decided</h2>
      <ol class="steps">${steps.map(s => `
        <li class="step ${s.status}">
          <span class="dot" aria-hidden="true">${s.status === "done" ? "✓" : s.status === "current" ? "●" : ""}</span>
          <b>${esc(s.name)}</b><span class="sr"> (${s.status === "done" ? "done" : s.status === "current" ? "current step" : "later"})</span>
          ${s.when ? `<span class="muted small">${esc(s.when)}</span>` : ""}
          ${s.note ? `<span class="step-note">${esc(s.note)}</span>` : ""}
        </li>`).join("")}</ol>
    </div>` : `
    <div><h2>How it gets decided</h2><p class="muted">${esc(p.agency)} lists this as an ongoing ${esc((p.phase || "program").toLowerCase())}, without set steps.</p></div>`;

  // ---------- 5: dates, what changed, sources ----------
  const changes = [
    ...(p.timeline || []).map(t => ({ date: t.date, text: t.change, src: t.source && t.source !== "manual" ? t.source : "" })),
    ...evs.flatMap(e => (e.history || []).map(h => ({ date: (h.changed_at || "").slice(0, 10),
      text: `${e.title}: ${Object.entries(h.previous).map(([k, v]) => `${k === "start" ? "time" : k} changed (was ${k === "start" || k === "end" ? F.day(v) + " " + F.time(v) : v})`).join(", ")}`, src: h.source }))),
  ].filter(c => c.date).sort((a, b) => b.date.localeCompare(a.date));
  const dateRow = e => {
    const past = !upcoming.includes(e) && e.status !== "cancelled";
    const cancelled = e.status === "cancelled";
    return `<li class="${past || cancelled ? "past" : ""}"><b>${F.day(e.start)}</b><span><a href="${esc(e.source_url || e.agenda_url || "")}" target="_blank" rel="noopener"><b>${esc(e.kind === "comment_deadline" ? C.eventLabel(e) : e.title || C.eventLabel(e))}</b></a>${e.status === "rescheduled" ? ` <span class="flag">Rescheduled</span>` : ""}${cancelled ? ` <span class="flag">Cancelled</span>` : ""}<br>
      ${e.item_text ? `<span>${esc(e.item_text)}</span><br>` : ""}
      <span class="muted">${e.kind === "comment_deadline" ? "Comment period closes" : esc([e.venue, F.hours(e)].filter(Boolean).join(" · "))}</span>
      ${past ? `<span class="muted small"> · past</span>` : ""}</span></li>`;
  };

  // ---------- nearby: shares a place or a corridor ----------
  const mine = new Set(p.places.map(x => x.place));
  const myCorr = new Set(corr);
  const related = projects.filter(o => o.id !== p.id).map(o => {
    const sharedPlaces = o.places.filter(x => mine.has(x.place)).map(x => x.place);
    const oc = [...(o.corridors?.freeways || []), ...(o.corridors?.transit || []), ...(o.corridors?.streets || [])].filter(c => myCorr.has(c));
    return { o, why: sharedPlaces.length ? `Also listed for ${sharedPlaces.slice(0, 2).join(", ")}` : oc.length ? `Also along ${oc.slice(0, 2).join(", ")}` : "", score: sharedPlaces.length * 2 + oc.length };
  }).filter(x => x.score).sort((a, b) => b.score - a.score).slice(0, 3);

  // ---------- page ----------
  const shownPlaces = p.places.slice(0, 3);
  const placeRow = x => `<li><a href="./?place=${encodeURIComponent(x.place)}">${esc(x.place)}</a><span>${x.basis === "official" ? "Named by the agency" : "Inside the project area"}</span></li>`;
  root.innerHTML = `
    <nav class="crumbs" aria-label="Breadcrumb"><a href="projects.html">Projects</a> › <a href="projects.html?type=${esc((p.topics || [])[0] || "")}">${esc(typeLabel.split(" · ")[0] || "All")}</a> › <span>${esc(p.name)}</span></nav>
    <section class="pj-hero">
      <div class="pj-what">
        <div class="phase-row">${C.phaseIcon(p.phase, 34)}<span><b>${esc(p.phase || "Phase not listed")}</b> · ${esc(p.agency)}</span></div>
        <h1>${esc(p.name)}</h1>
        ${p.summary ? `<p class="lede clamp" id="lede">${esc(p.summary)}${p.summary_source ? ` <span class="muted small">${esc(p.summary_source)}</span>` : ""}</p>
          <button type="button" class="readmore" id="readmore" hidden>Read more</button>` : ""}
      </div>
      ${takePart}
    </section>

    <section class="pj-sec" aria-label="Where">
      <div class="where-grid">
        <div class="pj-mapcol"><div class="pj-mapwrap"><div id="map" aria-label="Map of the project area and meeting locations"></div>
          ${p.mapped ? (() => {
            const col = (C.CATS.find(c => c.key === p.map_cat) || {}).color || "#1b6b88";
            const site = (p.limits || "").startsWith("Site:");
            const shape = p.route_shown_as_area ? [`soft`, "Where it runs (exact route not published)"]
              : site ? ["site", "Project site"] : p.geometry_quality === "approximate" ? ["area", "Project area"]
              : p.named_route ? ["road", p.named_route === "the existing tracks" ? "The tracks it's on" : `${p.named_route}, where the project is`] : ["road", "Project route"];
            const mine = geo.features.filter(f => f.properties.project_id === p.id);
            const rail = mine.some(f => f.properties.style === "rail");
            const sty = shape[0] === "road" ? `background:${rail ? `repeating-linear-gradient(90deg,#fff 0 3px,transparent 3px 6px) center/100% 2px no-repeat` : `linear-gradient(#fff,#fff) center/100% 1.5px no-repeat`}, ${col}` : shape[0] === "soft" ? `background:${col}55;box-shadow:0 0 4px ${col}66` : `background:${col}33;box-shadow:inset 0 0 0 2px ${col}`;
            return `<div class="legend one" aria-hidden="true"><span><i class="sw ${shape[0]}" style="${sty}"></i>${shape[1]}</span>${p.stop_label ? `<span><i class="sw stop" style="border-color:${col}"></i>${esc(p.stop_label)}</span>` : ""}${mine.some(f => f.properties.layer === "venue") ? `<span><i class="sw pin"></i>Meeting place</span>` : ""}</div>`;
          })() : ""}
        </div>
          ${p.mapped && !p.limits && p.route_shown_as_area ? `<p class="limits muted">${esc(p.shape_note.split(" Based on:")[0])}</p>` : ""}${p.mapped && p.limits ? `<p class="limits">${p.limits.startsWith("Site:") ? `<b>Site:</b> ${esc(p.limits.slice(5).trim())}` : `<b>Limits:</b> ${esc(p.limits)}`}${p.shape_note ? `<br><span class="muted">${esc(p.shape_note)}</span>` : p.geometry_quality === "mapped" ? `<br><span class="muted">Shape follows the actual ${/rail|track|subway|line|busway/i.test(p.limits) ? "tracks" : "road"} from OpenStreetMap between those limits.</span>` : ""}</p>` : ""}</div>

        <div class="where-side">
          ${p.mapped ? `<p class="where-note"><b>Listed for ${p.places.length} place${p.places.length === 1 ? "" : "s"}</b></p>
            <ul class="why-list" id="whylist">${shownPlaces.map(placeRow).join("")}</ul>
            ${p.places.length > shownPlaces.length ? `<button type="button" class="linkish" id="allplaces">Show all ${p.places.length}</button>` : ""}`
            : `<p class="where-note"><b>${esc(p.scope || "Not on the map yet")}</b></p><p class="muted small">${{
                "Countywide": "A countywide plan or study, so it isn't drawn on the map or listed for one place.",
                "Route not decided yet": `${esc(p.agency)} is still studying where this would go. A line appears once a route is chosen.`,
                "Several locations": `${esc(p.agency)} hasn't listed exact locations yet.`,
              }[p.scope] || "No mapped area yet, so it isn't listed for a place."} Search still finds it by name, freeway, line or street.</p>`}
          ${corr.length ? `<div class="along-row"><span>Along</span>${corr.map(c => `<a class="along-a" href="projects.html?on=${encodeURIComponent(c)}">${esc(c)}</a>`).join("")}</div>` : ""}
        </div>
      </div>
    </section>

    <section class="pj-sec folds" id="dates">
      <details class="fold" ${upcoming.length ? "open" : ""}>
        <summary><span class="fold-t">Dates</span><span class="fold-s">${upcoming.length ? `${upcoming.length} upcoming · next ${F.day(upcoming[0].start)}` : evs.length ? `${evs.length} past` : "None found yet"}</span></summary>
        <div class="fold-b">
          ${evs.length ? `<ul class="dates">${evs.map(dateRow).join("")}</ul>${upcoming.length ? `<button type="button" class="linkish" id="ics">Add upcoming dates to my calendar (.ics)</button>` : ""}`
            : `<p class="muted">No meetings or comment periods found in the sources checked.</p>`}
        </div>
      </details>
      <details class="fold">
        <summary><span class="fold-t">How it gets decided</span><span class="fold-s">${esc((steps || []).find(s => s.status === "current")?.name || p.phase || "")}</span></summary>
        <div class="fold-b">${process.replace(/<h2 id="proc">How it gets decided<\/h2>|<h2>How it gets decided<\/h2>/, "")}</div>
      </details>
      <details class="fold">
        <summary><span class="fold-t">Project details</span><span class="fold-s">${esc(typeLabel)}</span></summary>
        <div class="fold-b"><dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
          ${p.outreach ? `<h3 class="fold-h">Community outreach</h3><p>${esc(p.outreach)}</p>` : ""}</div>
      </details>
    </section>

    <details class="fold pj-sec">
      <summary><span class="fold-t">Sources and history</span><span class="fold-s">${(p.sources || []).length} source${(p.sources || []).length === 1 ? "" : "s"}</span></summary>
      <div class="cols">
        <div><b>Sources</b>
          <ul class="sources">${(p.sources || []).map(s => `<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.label)} ↗</a><br><span class="muted small">Used for ${esc(s.used_for || "")}</span></li>`).join("")}</ul>
          <p class="muted small">Last checked ${p.last_checked ? esc(F.day(p.last_checked)) : "recently"}. See something wrong? <a href="https://github.com/thejordanbautista/civicLA/issues/new?title=${encodeURIComponent("Correction: " + p.name)}">Report a correction</a></p>
        </div>
        <div><b>What's changed</b>
          <ul class="changes">${changes.map(c => `<li><span class="muted small">${esc(new Date(c.date + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }))}</span><br>${esc(c.text)}${c.src ? ` <a href="${esc(c.src)}" target="_blank" rel="noopener">source</a>` : ""}</li>`).join("") || `<li class="muted">Nothing recorded yet.</li>`}</ul>
        </div>
      </div>
    </details>

    ${related.length ? `<section class="pj-sec"><h2>Related projects</h2><div class="related">${related.map(r => `
      <a class="rcard" href="project.html?id=${encodeURIComponent(r.o.id)}">${C.phaseIcon(r.o.phase, 38)}<span><b>${esc(r.o.name)}</b><br><span class="muted small">${esc(r.why)} · ${esc(r.o.phase || "")}</span></span></a>`).join("")}</div></section>` : ""}
  `;

  const lede = document.getElementById("lede"), rm = document.getElementById("readmore");
  if (lede && rm && lede.scrollHeight > lede.clientHeight + 2) {
    rm.hidden = false;
    rm.onclick = () => { const open = lede.classList.toggle("clamp"); rm.textContent = open ? "Read more" : "Show less"; };
  }
  const ap = document.getElementById("allplaces");
  if (ap) ap.onclick = () => {
    document.getElementById("whylist").innerHTML = p.places.map(placeRow).join("");
    ap.remove();
  };

  // Calendar file for upcoming dates (no account, nothing stored)
  const ics = document.getElementById("ics");
  if (ics) ics.onclick = () => CivicCalendar.download(upcoming, p.id, C.eventLabel);
  const tpSave = document.getElementById("tp-save");
  if (tpSave) {
    tpSave.textContent = upcoming.length > 1 ? `Save all ${upcoming.length} dates` : "Save to my calendar";
    tpSave.onclick = () => CivicCalendar.download(upcoming, p.id, C.eventLabel);
  }
  // Share: the phone's share sheet where there is one, otherwise copy the link.
  const tpShare = document.getElementById("tp-share");
  if (tpShare) tpShare.onclick = async () => {
    const data = { title: p.name, text: `${p.name}: next chance to take part ${F.day(first.start)}`, url: location.href };
    try {
      if (navigator.share) await navigator.share(data);
      else { await navigator.clipboard.writeText(location.href); tpShare.textContent = "Link copied"; setTimeout(() => tpShare.textContent = "Share", 2000); }
    } catch (e) { /* closed the share sheet */ }
  };

  // ---------- map ----------
  const mapEl = document.getElementById("map");
  const feats = geo.features.filter(f => f.properties.project_id === p.id);
  if (!feats.length) { mapEl.innerHTML = `<div class="map-off">No map area yet for this project.</div>`; return; }
  if (!C.mapReady(cfg)) { mapEl.innerHTML = `<div class="map-off">The map isn't available here.</div>`; return; }
  try {
    mapboxgl.accessToken = cfg.mapboxToken;
    const map = new mapboxgl.Map({ container: "map", style: "mapbox://styles/mapbox/light-v11", center: [-118.3, 34.05], zoom: 9, cooperativeGestures: true });
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      map.addSource("p", { type: "geojson", data: C.fc(feats) });
      C.projectLayers(map, "p");
      C.labelProjects(map, [p.id]);
      const tip = C.hoverTip(map.getContainer());
      map.on("mousemove", "venues", e => {
        const ev = evs.find(x => x.id === e.features[0].properties.event_id);
        map.getCanvas().style.cursor = "default";
        tip.show(`<b>${esc(ev.title)}</b><span>${F.day(ev.start)} · ${esc(ev.venue || "")}</span>`, e.point);
      });
      map.on("mouseleave", "venues", () => tip.hide());
      // Frame the project, plus any upcoming meeting pin within ~25 km of it, so meetings are on screen.
      const shapes = feats.filter(f => ["project", "site", "band", "area"].includes(f.properties.layer));
      const today = new Date().toISOString().slice(0, 10);
      const [[x0, y0], [x1, y1]] = shapes.length ? C.bounds(shapes) : [[-119, 33.6], [-117.6, 34.8]];
      const near = feats.filter(f => f.properties.layer === "venue" && (f.properties.start || "").slice(0, 10) >= today &&
        f.geometry.coordinates[0] > x0 - 0.27 && f.geometry.coordinates[0] < x1 + 0.27 &&
        f.geometry.coordinates[1] > y0 - 0.22 && f.geometry.coordinates[1] < y1 + 0.22);
      C.frame(map, shapes.concat(near), { maxZoom: 15 });
    });
  } catch (err) { console.warn("map failed:", err); mapEl.innerHTML = `<div class="map-off">The map couldn't load.</div>`; }
})();

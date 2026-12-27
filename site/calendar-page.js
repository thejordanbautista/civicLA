// The calendar: every upcoming date, day by day. Project dates (hearings, comment deadlines, outreach meetings)
// and agency meetings (councils, boards, commissions). A meeting that has a tracked project on its agenda
// lists that project, so the same date isn't shown twice.
(async function () {
  const C = window.Civic, esc = C.esc, F = C.fmt;
  const [projects, events, meetings, placesFC, aliases, corridorDefs] = await Promise.all([
    C.getJSON("data/projects.json"), C.getJSON("data/events.json"),
    C.getJSON("data/meetings.json").catch(() => []),
    C.getJSON("data/places.geojson"), C.getJSON("data/aliases.json"), C.getJSON("data/corridors.json"),
  ]);
  const P = C.placeIndex(placesFC, aliases);
  const S = C.makeSearch(projects, P, corridorDefs);
  const byId = Object.fromEntries(projects.map(p => [p.id, p]));
  const agencyOf = e => byId[e.project_id]?.agency || "Other";

  // One list of entries, each {start, kind, agency, ...}; a project date that belongs to a meeting rides on the meeting.
  const meetingIds = new Set(meetings.map(m => m.id));
  const onAgenda = {};
  for (const e of events) if (e.meeting_id && meetingIds.has(e.meeting_id)) (onAgenda[e.meeting_id] ||= []).push(e);
  const entries = [
    ...C.upcomingOf(events.filter(e => !(e.meeting_id && meetingIds.has(e.meeting_id))))
      .map(e => ({ type: "date", e, start: e.start, agency: agencyOf(e), speak: e.kind !== "public_meeting", project: true })),
    ...C.upcomingOf(meetings.map(m => ({ ...m, status: m.cancelled ? "cancelled" : "scheduled" })))
      .map(m => ({ type: "meeting", m, start: m.start, agency: m.agency, items: onAgenda[m.id] || [], nc: !!m.nc,
                   speak: !!m.deadline || /hearing|commission|zoning|planning and land use/i.test(m.body), project: !!(onAgenda[m.id] || []).length })),
  ].sort((a, b) => a.start.localeCompare(b.start));

  // ---------- filters (kept in the URL so a filtered calendar can be shared) ----------
  const qs = new URLSearchParams(location.search);
  const state = { kind: qs.get("show") || "all", agencies: new Set((qs.get("agency") || "").split("|").filter(Boolean)), q: qs.get("q") || "",
                  scope: qs.get("scope") === "all" ? "all" : "mine", ...S.loadMine() };
  if (state.kind === "projects") state.kind = "all";
  const qbox = document.getElementById("q");
  qbox.value = state.q;
  S.attach(qbox, document.getElementById("suggest"), {
    pick: x => {
      if (x.type === "place") { const f = P.byName(x.name); if (f && !state.places.includes(f)) state.places.push(f); }
      else { const c = S.resolveCorridor(x.name); if (c && !state.on.some(o => o.key === c.key)) state.on.push(c); }
      state.scope = "mine"; state.q = ""; S.saveMine(state); render();
    },
    text: t => { state.q = t; render(); },
  });
  document.getElementById("scope").addEventListener("click", e => {
    const b = e.target.closest("[data-s]"); if (!b) return;
    state.scope = b.dataset.s; render();
  });
  // Is an entry in the chosen places? By map area: the project's places, a council's boundary, or a project on the agenda.
  const projIn = (pid, sel, on) => {
    const p = byId[pid]; if (!p) return false;
    if (sel.size && (p.places || []).some(x => sel.has(x.place))) return true;
    return on.some(c => ((p.corridors || {})[c.kind] || []).includes(c.key));
  };
  const inPlaces = (x, sel, on) => x.type === "date" ? projIn(x.e.project_id, sel, on)
    : (x.m.places || []).some(n => sel.has(n)) || x.items.some(i => projIn(i.project_id, sel, on));
  const agencies = [...new Set(entries.map(x => x.agency))].sort();
  const aList = document.getElementById("a-list");
  aList.innerHTML = agencies.map(a => `<label class="opt"><input type="checkbox" value="${esc(a)}" ${state.agencies.has(a) ? "checked" : ""}>
    <span>${esc(a)}</span><small>${entries.filter(x => x.agency === a).length}</small></label>`).join("");
  aList.addEventListener("change", e => {
    if (e.target.checked) state.agencies.add(e.target.value); else state.agencies.delete(e.target.value);
    render();
  });
  const seg = document.getElementById("kind");
  seg.addEventListener("click", e => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    state.kind = b.dataset.k;
    render();
  });

  // ---------- rendering ----------
  const link = (url, text) => url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${text} ↗</a>` : "";
  const projLink = id => byId[id] ? `<a class="cal-proj" href="project.html?id=${encodeURIComponent(id)}">${esc(byId[id].name)} <span aria-hidden="true">→</span></a>` : "";

  function dateCard({ e }) {
    const p = byId[e.project_id];
    const kind = C.eventLabel(e);
    return `<article class="cal-item ${e.kind === "comment_deadline" ? "due" : e.kind === "hearing" ? "hear" : ""}">
      <div class="ci-time">${e.kind === "comment_deadline" ? "By end of day" : esc(F.hours(e))}</div>
      <div class="ci-body">
        <span class="pc-kind">${esc(kind)} · ${esc(p?.agency || "")}</span>
        <a class="ci-title" href="project.html?id=${encodeURIComponent(e.project_id)}">${esc(e.project_name)}</a>
        ${e.kind !== "comment_deadline" && e.title && e.title !== kind ? `<span class="ci-sub">${esc(e.title)}</span>` : ""}
        ${e.kind !== "comment_deadline" && e.venue ? `<span class="muted">${esc(e.venue)}${e.address ? " · " + esc(e.address) : ""}</span>` : ""}
        <span class="ci-links">${link(e.source_url, e.kind === "comment_deadline" ? "How to comment" : "Notice")}${link(e.agenda_url !== e.source_url && e.agenda_url, "Agenda")}${link(e.online_link, "Join online")}</span>
      </div></article>`;
  }

  function meetingCard({ m, items }) {
    const where = m.venue || (m.online ? "Online" : "");
    const topics = (m.topics || []).filter(Boolean);
    const shown = new Set();
    return `<article class="cal-item meet ${m.deadline ? "due" : ""} ${m.nc ? "nc" : ""} ${m.cancelled ? "off" : ""}">
      <div class="ci-time">${m.deadline ? "By end of day" : esc(F.hours(m))}</div>
      <div class="ci-body">
        <span class="pc-kind">${esc(m.label || (m.nc ? "Neighborhood council" : "Agency meeting"))}${m.nc ? "" : " · " + esc(m.agency)}${m.cancelled ? " · Cancelled" : ""}</span>
        <span class="ci-title">${esc(m.body)}</span>
        ${where ? `<span class="muted">${esc(where)}${m.address && !where.includes(m.address.split(",")[0]) ? " · " + esc(m.address) : ""}</span>` : ""}
        ${items.length ? `<div class="ci-agenda"><span class="muted small">${m.agency.startsWith("Caltrans") ? "About" : "On the agenda"}</span>${items.filter(i => !shown.has(i.project_id) && shown.add(i.project_id)).map(i => projLink(i.project_id)).join("")}</div>`
          : topics.length ? `<details class="ci-more"><summary>${m.items} agenda item${m.items === 1 ? "" : "s"}</summary><ul>${topics.map(t => `<li>${esc(t)}</li>`).join("")}</ul></details>` : ""}
        ${m.note ? `<span class="muted small">${esc(m.note)}</span>` : ""}
        <span class="ci-links">${link(m.agenda_url, "Agenda")}${link(m.detail_url, m.agency.startsWith("Caltrans") ? "Announcement" : "Meeting details")}${link(m.comment_url, "Send a comment")}${m.place ? `<a href="./?place=${encodeURIComponent(m.place)}">Projects in ${esc(m.place)} →</a>` : ""}</span>
      </div></article>`;
  }

  function render() {
    for (const b of seg.querySelectorAll("button")) b.setAttribute("aria-checked", String(b.dataset.k === state.kind));
    const sm = document.querySelector("#dd-agency summary");
    sm.textContent = state.agencies.size ? `Agency (${state.agencies.size})` : "Agency";
    sm.classList.toggle("on", !!state.agencies.size);
    const q = state.q.trim().toLowerCase();
    const hay = x => (x.type === "date"
      ? [x.e.project_name, x.e.title, x.e.venue, x.e.address, x.agency, ...((byId[x.e.project_id]?.places || []).map(p => p.place))]
      : [x.m.body, x.m.agency, x.m.venue, x.m.address, x.m.council, x.m.place, ...(x.m.topics || []), ...(x.m.routes || []),
         ...x.items.map(i => i.project_name)]).filter(Boolean).join(" ").toLowerCase();
    // Neighborhood council meetings number in the hundreds: they show when asked for, searched for,
    // picked as an agency, or when a tracked project is on their agenda.
    const sel = new Set(state.places.map(f => f.properties.name));
    const hasPlaces = sel.size || state.on.length;
    const byPlace = hasPlaces && state.scope === "mine";
    S.chips(document.getElementById("mine"), state, () => { S.saveMine(state); render(); }, { input: qbox });
    const sc = document.getElementById("scope");
    sc.hidden = !hasPlaces;
    sc.querySelectorAll("[data-s]").forEach(b => b.setAttribute("aria-checked", String(b.dataset.s === state.scope)));
    const wantNc = state.kind === "nc" || q || state.agencies.has("Neighborhood councils") || byPlace;
    const list = entries.filter(x => (state.kind === "all" ? true : state.kind === "speak" ? x.speak : x.nc)
      && (!byPlace || inPlaces(x, sel, state.on))
      && (!x.nc || wantNc || x.project)
      && (!state.agencies.size || state.agencies.has(x.agency))
      && (!q || q.split(/\s+/).every(w => hay(x).includes(w))));
    const hiddenNc = wantNc ? 0 : entries.filter(x => x.nc && !x.project).length;
    void hiddenNc;
    const u = new URLSearchParams();
    if (state.kind !== "all") u.set("show", state.kind);
    if (state.agencies.size) u.set("agency", [...state.agencies].join("|"));
    if (q) u.set("q", state.q.trim());
    if (hasPlaces) u.set("place", state.places.map(f => f.properties.name).join(","));
    if (state.on.length) u.set("on", state.on.map(c => c.key).join(","));
    if (hasPlaces && state.scope === "all") u.set("scope", "all");
    history.replaceState(null, "", u.toString() ? "?" + u : location.pathname);
    S.keepLinks(state);

    const days = new Map();
    for (const x of list) {
      const k = F.long(x.start);
      if (!days.has(k)) days.set(k, []);
      days.get(k).push(x);
    }
    const nProj = new Set(list.flatMap(x => x.type === "date" ? [x.e.project_id] : x.items.map(i => i.project_id))).size;
    const where = byPlace ? ` in ${esc(C.listNames([...sel, ...state.on.map(c => c.key)]))}` : hasPlaces ? " across LA County" : "";
    document.getElementById("summary").innerHTML = (list.length
      ? `<b>${list.length}</b> upcoming date${list.length === 1 ? "" : "s"}${where}${nProj ? `, <b>${nProj}</b> on tracked projects` : ""}.`
      : `No upcoming dates${where} match.`)
      + (byPlace ? `<br><span class="muted">Countywide meetings, like the Board of Supervisors and Metro Board, show under <button type="button" class="linkish" id="go-all">All of LA County</button>.</span>` : "");
    const ga = document.getElementById("go-all");
    if (ga) ga.onclick = () => { state.scope = "all"; render(); };
    if (hiddenNc && !hasPlaces) document.getElementById("summary").innerHTML += ` · <button type="button" class="linkish" id="show-nc">${hiddenNc} neighborhood council meetings</button> <span class="muted">(add your neighborhood to see its council)</span>`;
    const sn = document.getElementById("show-nc");
    if (sn) sn.onclick = () => { state.kind = "nc"; render(); };
    document.getElementById("days").innerHTML = [...days].map(([k, xs]) => `
      <section class="cal-day">
        <h2 class="cal-date"><span class="nd"><span class="nd-m">${F.month(xs[0].start)}</span><span class="nd-d">${F.dom(xs[0].start)}</span></span>
          <span><b>${esc(F.weekday(xs[0].start))}</b><span class="muted">${esc(C.inDays(xs[0].start))}</span></span></h2>
        <div class="cal-items">${xs.map(x => x.type === "date" ? dateCard(x) : meetingCard(x)).join("")}</div>
      </section>`).join("");

    // The calendar file holds exactly what's on screen.
    const save = document.getElementById("save");
    const icsItems = list.flatMap(x => x.type === "date" ? [x.e] : [{
      id: x.m.id, start: x.m.start, time_tbd: x.m.time_tbd, kind: x.m.deadline ? "comment_deadline" : "public_meeting", status: x.m.cancelled ? "cancelled" : "scheduled",
      title: `${x.m.agency}: ${x.m.body}`, venue: x.m.venue, address: x.m.address, agenda_url: x.m.agenda_url,
      comment_url: x.m.comment_url, source_url: x.m.detail_url || x.m.agenda_url,
      item_text: x.items.length ? "On the agenda: " + [...new Set(x.items.map(i => i.project_name))].join("; ") : "",
    }]);
    save.hidden = !icsItems.length;
    save.textContent = icsItems.length === 1 ? "Save this date to my calendar" : `Save ${icsItems.length} dates to my calendar`;
    save.onclick = () => CivicCalendar.download(icsItems, "coplanla-calendar", e => e.project_name || e.kind === "comment_deadline" ? C.eventLabel(e) : "Meeting");
  }
  render();
})();

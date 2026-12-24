// Dates in Los Angeles time, and calendar files people can add to their own calendar app.
// Nothing is stored and nothing is sent anywhere: the .ics file is built in the browser.
const CivicCalendar = (() => {
  const local = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles", year: "numeric", month: "numeric", day: "numeric",
  });
  function dayNumber(date) {
    const [month, day, year] = local.format(new Date(date)).split("/").map(Number);
    return Date.UTC(year, month - 1, day) / 86400000;
  }
  function inDays(iso, now = new Date()) {
    const n = dayNumber(iso) - dayNumber(now);
    return n <= 0 ? "Today" : n === 1 ? "Tomorrow" : `In ${n} days`;
  }
  // Upcoming = not cancelled, and not over. A date with no known time stays "upcoming" through that whole day.
  function upcoming(events, now = new Date()) {
    return events.filter(e => !/^(cancelled|canceled|postponed)$/i.test(e.status || "") && !e.cancelled &&
      Number.isFinite(Date.parse(e.start)) &&
      (e.time_tbd ? dayNumber(e.start) >= dayNumber(now) : new Date(e.end || e.start) >= now))
      .sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  }

  const stamp = date => new Date(date).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const ymd = date => { const [m, d, y] = local.format(new Date(date)).split("/"); return y + m.padStart(2, "0") + d.padStart(2, "0"); };
  const nextDay = date => ymd(new Date(Date.parse(date) + 864e5));
  const escape = text => String(text ?? "").replace(/[\\,;]/g, "\\$&").replace(/\r\n?|\n/g, "\\n");
  const encoder = new TextEncoder();
  function fold(line) {
    let output = "", bytes = 0;
    for (const character of line) {
      const size = encoder.encode(character).length;
      if (bytes + size > 75) { output += "\r\n "; bytes = 1; }
      output += character;
      bytes += size;
    }
    return output;
  }
  const isUrl = u => /^https?:\/\/[^\s]+$/i.test(u || "");

  function calendar(events, label, now = new Date()) {
    const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//coplanla//LA public projects//EN", "CALSCALE:GREGORIAN",
      "X-WR-CALNAME:coplanla dates", "X-WR-TIMEZONE:America/Los_Angeles"];
    const seen = new Set();
    for (const e of upcoming(events, now)) {
      if (seen.has(e.id)) continue;
      seen.add(e.id);
      lines.push("BEGIN:VEVENT", "UID:" + escape(e.id) + "@coplanla", "DTSTAMP:" + stamp(now));
      if (e.time_tbd) {
        // The time isn't published yet: an all-day entry, never a made-up hour.
        lines.push("DTSTART;VALUE=DATE:" + ymd(e.start), "DTEND;VALUE=DATE:" + nextDay(e.start));
      } else {
        lines.push("DTSTART:" + stamp(e.start));
        // A deadline is a point in time. Never invent a one-hour meeting.
        if (e.end && Date.parse(e.end) > Date.parse(e.start)) lines.push("DTEND:" + stamp(e.end));
      }
      lines.push("SUMMARY:" + escape(label(e) + ": " + (e.project_name || e.title)));
      const place = [e.venue, e.address].filter(Boolean).join(", ");
      if (place) lines.push("LOCATION:" + escape(place));
      const notes = [e.title && e.project_name ? e.title : "", e.item_text || "",
        e.time_tbd ? "Time not published yet. Check the notice before you go." : "",
        isUrl(e.agenda_url) ? "Agenda: " + e.agenda_url : "",
        isUrl(e.online_link) ? "Join online: " + e.online_link : "",
        isUrl(e.comment_url) ? "Send a comment: " + e.comment_url : "",
        e.project_id ? "On coplanla: https://thejordanbautista.github.io/civicLA/project.html?id=" + encodeURIComponent(e.project_id) : ""]
        .filter(Boolean);
      if (notes.length) lines.push("DESCRIPTION:" + escape(notes.join("\n")));
      if (isUrl(e.source_url)) lines.push("URL:" + e.source_url);
      lines.push("END:VEVENT");
    }
    lines.push("END:VCALENDAR");
    return lines.map(fold).join("\r\n") + "\r\n";
  }
  function download(events, name, label) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([calendar(events, label)], { type: "text/calendar;charset=utf-8" }));
    a.download = name + ".ics";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  return { inDays, upcoming, calendar, download, dayNumber };
})();
if (typeof module !== "undefined") module.exports = CivicCalendar;

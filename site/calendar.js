// Keep date labels in Los Angeles time even when the visitor is elsewhere.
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
  function upcoming(events, now = new Date()) {
    return events.filter(e => !/^(cancelled|canceled|postponed)$/i.test(e.status) &&
      Number.isFinite(Date.parse(e.start)) && new Date(e.end || e.start) >= now)
      .sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  }

  const stamp = date => new Date(date).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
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

  function calendar(events, label, now = new Date()) {
    const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//coplanla//LA public projects//EN"];
    const seen = new Set();
    for (const e of upcoming(events, now)) {
      if (seen.has(e.id)) continue;
      seen.add(e.id);
      lines.push("BEGIN:VEVENT", "UID:" + escape(e.id) + "@coplanla",
        "DTSTAMP:" + stamp(now), "DTSTART:" + stamp(e.start));
      // A deadline is a point in time. Never invent a one-hour meeting.
      if (e.end && Date.parse(e.end) > Date.parse(e.start)) lines.push("DTEND:" + stamp(e.end));
      lines.push("SUMMARY:" + escape(label(e) + ": " + (e.project_name || e.title)));
      const place = [e.venue, e.address].filter(Boolean).join(", ");
      if (place) lines.push("LOCATION:" + escape(place));
      if (/^https?:\/\/[^\s]+$/i.test(e.source_url)) lines.push("URL:" + e.source_url);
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
  return { inDays, upcoming, calendar, download };
})();
if (typeof module !== "undefined") module.exports = CivicCalendar;

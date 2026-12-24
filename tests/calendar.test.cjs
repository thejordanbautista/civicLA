const assert = require("node:assert/strict");
const { test } = require("node:test");
const { calendar, inDays, upcoming } = require("../site/calendar.js");
const now = new Date("2026-12-17T19:00Z");
const event = {id:"one", start:"2027-01-19T23:59:00-08:00", project_name:"Central, East; West", status:"scheduled"};
const label = () => "Comments due";

test("Los Angeles days use local midnight across DST and same-day evenings", () => {
  assert.equal(inDays("2026-12-17T23:00:00-08:00", now), "Today");
  assert.equal(inDays("2026-12-18T00:01:00-08:00", now), "Tomorrow");
  assert.equal(inDays("2026-11-01T23:50:00-08:00", "2026-11-01T00:01:00-07:00"), "Today");
});
test("excludes past and cancelled dates, keeps in-progress meetings and sorts by start", () => {
  const meeting = {...event, id:"two", start:"2026-12-17T18:30Z", end:"2026-12-17T20:00Z"};
  const events = [event, {...event, status:"cancelled"}, {...event, start:"2020-01-01"}, meeting];
  assert.deepEqual(upcoming(events, now), [meeting,event]);
});
test("calendar escapes text, uses UTC, deduplicates and does not extend deadlines", () => {
  const ics = calendar([event,event], label, now);
  assert.match(ics, /DTSTART:20270120T075900Z/);
  assert.ok(!ics.includes("DTEND"));
  assert.ok(ics.includes("Central\\, East\\; West"));
  assert.equal(ics.split("BEGIN:VEVENT").length,2);
});
test("folded UTF-8 text round trips and does not insert new fields", () => {
  const project_name = "é".repeat(90) + "\nDESCRIPTION:hello";
  const ics = calendar([{...event, project_name}], label, now);
  assert.ok(ics.split("\r\n").every(line => Buffer.byteLength(line) <= 75));
  assert.ok(ics.replaceAll("\r\n ", "").includes("é".repeat(90) + "\\nDESCRIPTION:hello"));
});
test("a date with no published time is an all-day entry and stays upcoming all day", () => {
  const tbd = {id:"tbd", start:"2026-12-17T12:00:00-08:00", time_tbd:true, title:"Zoning Administrator public hearing", project_name:"Alcohol sales permit at 5901 W Sunset Blvd"};
  assert.deepEqual(upcoming([tbd], new Date("2026-12-17T22:00:00-08:00")), [tbd]);
  const ics = calendar([tbd], label, now);
  assert.match(ics, /DTSTART;VALUE=DATE:20261217/);
  assert.match(ics, /DTEND;VALUE=DATE:20261218/);
  assert.match(ics.replaceAll("\r\n ", ""), /Time not published yet/);
});
test("cancelled flag is respected", () => {
  assert.deepEqual(upcoming([{...event, cancelled:true}], now), []);
});

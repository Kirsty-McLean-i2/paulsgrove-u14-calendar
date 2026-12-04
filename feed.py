#!/usr/bin/env python3
"""Turn a team's FA Full-Time fixture list into a subscribable .ics calendar.

    python feed.py              # scrape Full-Time, then build the calendar
    python feed.py --offline    # rebuild from the saved fixtures.json only

Full-Time blocks plain HTTP clients, so the scrape uses a real headless
browser (Playwright + Chromium). Every event's UID is the Full-Time fixture
ID, so a moved kick-off or new venue updates the existing calendar event
instead of adding a second one.
"""
import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---- settings -------------------------------------------------------------
TEAM_URL = ("https://fulltime.thefa.com/displayTeam.html"
            "?divisionseason=537718831&teamID=157853390")
TEAM_MATCH = "Paulsgrove"            # text that identifies our team in a row
SHORT_NAME = "Paulsgrove U14"        # how our team appears in event titles
CAL_NAME = "Paulsgrove Athletic Youth U14"
LEAGUE = "Hampshire Girls Youth Football League"
MATCH_MINUTES = 90                   # how long each calendar event lasts
ALARM_MINUTES = 120                  # reminder before kick-off (0 = none)
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "fixtures.json"
STATE = ROOT / "state.json"
DETAILS = ROOT / "match-details.csv"
OUT = ROOT / "docs" / "paulsgrove-u14.ics"

DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{2}(\s+\d{2}:\d{2})?$")

EXTRACT_JS = r"""
() => [...document.querySelectorAll('tr')].map(tr => {
  const a = tr.querySelector('a[href*="displayFixture.html"]');
  const m = a && a.getAttribute('href').match(/id=(\d+)/);
  return {
    faId: m ? m[1] : null,
    cells: [...tr.querySelectorAll('td')]
      .map(td => td.textContent.replace(/\s+/g, ' ').trim())
      .filter(c => c !== ''),
  };
}).filter(r => r.cells.some(c => /^\d{2}\/\d{2}\/\d{2}/.test(c)))
"""


def scrape():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"))
        page.goto(TEAM_URL, wait_until="networkidle", timeout=60000)
        rows = page.evaluate(EXTRACT_JS)
        if not rows:
            # A bot check can resolve after a few seconds; try once more.
            page.wait_for_timeout(8000)
            rows = page.evaluate(EXTRACT_JS)
        if not rows:
            html = page.content()
            (ROOT / "debug.html").write_text(html, encoding="utf-8")
            text = page.inner_text("body")
            print(f"DEBUG title={page.title()!r} url={page.url} html={len(html)} "
                  f"rows={html.count('<tr')} fixture_links={html.count('displayFixture')}")
            print("DEBUG text:", " | ".join(l.strip() for l in text.splitlines() if l.strip())[:3000])
        browser.close()
    return rows


def save_rows(rows):
    """Keep the last good scrape unless the new one looks broken."""
    if not rows:
        sys.exit("Scrape found no fixtures (page blocked or layout changed); "
                 "keeping the existing calendar. See debug.html.")
    old = json.loads(DATA.read_text()) if DATA.exists() else []
    if old and len(rows) < len(old) * 0.5:
        sys.exit(f"Scrape found {len(rows)} fixtures, down from {len(old)}; "
                 "looks like a bad scrape, keeping the existing calendar.")
    DATA.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")


def esc(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def fold(line):
    raw = line.encode("utf-8")
    parts, limit = [], 75
    while len(raw) > limit:
        cut = limit
        while (raw[cut] & 0xC0) == 0x80:   # don't split a UTF-8 character
            cut -= 1
        parts.append(raw[:cut].decode("utf-8"))
        raw, limit = raw[cut:], 74
    parts.append(raw.decode("utf-8"))
    return "\r\n ".join(parts)


def dedupe(text):
    """Cup rows can repeat a club name: 'Paulsgrove FC Paulsgrove U14'."""
    w = text.split()
    for n in range(len(w) // 2, 1, -1):
        for i in range(n, len(w) - n + 1):
            if w[i:i + n] == w[:n]:
                return " ".join(w[i:])
    return text


def parse(row):
    cells = row["cells"]
    i = next(k for k, c in enumerate(cells) if DATE_RE.match(c))
    comp = " ".join(cells[:i]) or "L"
    rest = cells[i + 1:] + [""] * 4
    home, marker, away, venue = rest[0], rest[1], rest[2], " ".join(rest[3:]).strip()
    when = cells[i] if " " in cells[i] else cells[i] + " 00:00"
    return {
        "id": row.get("faId"),
        "when": datetime.strptime(when, "%d/%m/%y %H:%M"),
        "comp": "League" if comp == "L" else dedupe(comp.removeprefix("CC ")),
        "home": dedupe(home), "away": dedupe(away),
        "marker": marker, "venue": venue,
    }


def load_details():
    """Extra details typed in by hand, keyed by match date (DD/MM/YYYY)."""
    details = {}
    if not DETAILS.exists():
        return details
    with DETAILS.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            try:
                day = datetime.strptime(row.get("date", ""), "%d/%m/%Y").date()
            except ValueError:
                continue
            details[day] = row
    return details


def build(rows):
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    details = load_details()
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    events, seen = [], set()

    for f in sorted(map(parse, rows), key=lambda f: f["when"]):
        key = f["id"] or hashlib.sha1(
            f"{f['when']}|{f['home']}|{f['away']}".encode()).hexdigest()[:12]
        uid = f"fa-{key}@fulltime.thefa.com"
        if uid in seen:
            continue
        seen.add(uid)

        at_home = TEAM_MATCH.lower() in f["home"].lower()
        opponent = f["away"] if at_home else f["home"]
        cancelled = "C - C" in f["marker"] or f["venue"].lower() == "cancelled"
        postponed = "P - P" in f["marker"] or "postponed" in f["venue"].lower()
        played = not (cancelled or postponed) and re.match(r"^\d+\s*-\s*\d+", f["marker"])
        tbc = f["when"].hour == 0 and f["when"].minute == 0
        venue = "" if cancelled or postponed else f["venue"]
        extra = details.get(f["when"].date(), {})
        if extra.get("location") and not (cancelled or postponed):
            venue = extra["location"]

        summary = (f"{SHORT_NAME} v {opponent} (H)" if at_home
                   else f"{opponent} v {SHORT_NAME} (A)")
        if f["comp"] != "League":
            summary += f" - {f['comp']}"
        if cancelled:
            summary = "CANCELLED: " + summary
        elif postponed:
            summary = "POSTPONED: " + summary
        elif tbc:
            summary += " - KO TBC"

        desc = [f"Competition: {f['comp']}",
                f"{'Home' if at_home else 'Away'} v {opponent}"]
        if played:
            desc.append(f"Result: {f['home']} {f['marker']} {f['away']}")
        if tbc:
            desc.append("Kick-off time not yet confirmed on FA Full-Time.")
        if extra.get("meet_time"):
            desc.append(f"Meet: {extra['meet_time']}")
        if extra.get("notes"):
            desc.append(extra["notes"])
        if f["id"]:
            desc.append("Match details: https://fulltime.thefa.com/"
                        f"displayFixture.html?id={f['id']}")
        desc = "\n".join(desc)

        digest = hashlib.sha1(f"{summary}|{f['when']}|{venue}|{desc}".encode()).hexdigest()
        prev = state.get(uid)
        seq = (prev["seq"] if prev["hash"] == digest else prev["seq"] + 1) if prev else 0
        state[uid] = {"hash": digest, "seq": seq}

        ev = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now}", f"SEQUENCE:{seq}"]
        if tbc:
            ev += [f"DTSTART;VALUE=DATE:{f['when']:%Y%m%d}",
                   f"DTEND;VALUE=DATE:{f['when'] + timedelta(days=1):%Y%m%d}"]
        else:
            end = f["when"] + timedelta(minutes=MATCH_MINUTES)
            ev += [f"DTSTART;TZID=Europe/London:{f['when']:%Y%m%dT%H%M%S}",
                   f"DTEND;TZID=Europe/London:{end:%Y%m%dT%H%M%S}"]
        ev += [f"SUMMARY:{esc(summary)}", f"DESCRIPTION:{esc(desc)}"]
        if venue:
            ev.append(f"LOCATION:{esc(venue)}")
        ev.append("STATUS:CANCELLED" if cancelled or postponed else "STATUS:CONFIRMED")
        if ALARM_MINUTES and not (cancelled or postponed or played or tbc):
            ev += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{esc(summary)}",
                   f"TRIGGER:-PT{ALARM_MINUTES}M", "END:VALARM"]
        ev.append("END:VEVENT")
        events += ev

    cal = ["BEGIN:VCALENDAR", "VERSION:2.0",
           "PRODID:-//fulltime-feed//Paulsgrove U14//EN",
           "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
           f"X-WR-CALNAME:{esc(CAL_NAME)}",
           f"X-WR-CALDESC:{esc(LEAGUE + ' fixtures from FA Full-Time')}",
           "X-WR-TIMEZONE:Europe/London",
           "REFRESH-INTERVAL;VALUE=DURATION:PT3H", "X-PUBLISHED-TTL:PT3H",
           "BEGIN:VTIMEZONE", "TZID:Europe/London",
           "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0000", "TZOFFSETTO:+0100",
           "TZNAME:BST", "DTSTART:19700329T010000",
           "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
           "BEGIN:STANDARD", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0000",
           "TZNAME:GMT", "DTSTART:19701025T020000",
           "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
           "END:VTIMEZONE", *events, "END:VCALENDAR"]
    body = "\r\n".join(fold(line) for line in cal) + "\r\n"

    # Only rewrite when something real changed, so the repo isn't
    # committed to on every run just because DTSTAMP moved.
    strip = lambda s: [l for l in s.splitlines() if not l.startswith("DTSTAMP")]
    old = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    if strip(body) == strip(old):
        print(f"No change ({len(seen)} fixtures).")
        return
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(body, encoding="utf-8", newline="")
    STATE.write_text(json.dumps(state, indent=1) + "\n")
    print(f"Updated calendar: {len(seen)} fixtures.")


if __name__ == "__main__":
    if "--offline" not in sys.argv:
        save_rows(scrape())
    build(json.loads(DATA.read_text()))

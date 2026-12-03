# Paulsgrove U14 fixtures calendar

A scheduled GitHub Action reads the team's fixture list on
[FA Full-Time](https://fulltime.thefa.com/displayTeam.html?divisionseason=537718831&teamID=157853390)
five times a day and publishes it as a calendar file, `docs/paulsgrove-u14.ics`.
Subscribe to that file's address in any calendar app and changes (new
fixtures, moved kick-offs, cancellations) appear automatically.

- Each event's ID is the Full-Time fixture ID, so a changed match updates
  the existing event rather than adding a duplicate.
- If a scrape fails or looks wrong, the last good calendar is kept and the
  Action run shows as failed (GitHub emails you).
- To change event length, reminders or the team, edit the settings at the
  top of `feed.py`.
- Run it by hand from the Actions tab: "Update calendar" → "Run workflow".

Full-Time blocks plain HTTP requests, so this uses a headless browser. It
can break if the FA changes the page or its bot protection.

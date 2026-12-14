Use exact paths with forward slashes. Focused edits, new files under 250 lines. Run no commands. Tests offline.

TASK (planned): star ratings (0-5) for places and runs as a weak preference signal.
1. Store a rating (0-5) per place and per route in the learning store; migration keeps old data.
2. A rating counts with a low weight: at most OCCASIONAL_WEIGHT-like factor (<= 0.3 of a confirmed answer); stars never override a confirmed label, never make an edge blocked.
3. UI: tap-to-rate stars next to a learned place and on a finished run; optional, never required.
4. Report: add "Oblíbené" / "Nelíbí se" sentences from ratings; add acceptance criteria AC-18+ and tests.

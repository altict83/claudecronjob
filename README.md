# window anchor schedule

Four windows a day, nominally **06:00 / 11:00 / 16:00 / 21:00 (UTC+8)**.

## Drift-following, with a daily reset

Within a day the windows are not pinned to the wall clock. Each run schedules
the next one 5 hours after when *it* actually fired, so drift chains off the
most recent trigger:

```
06:10 fired -> due 11:10, fired 11:13 -> due 16:13, fired 16:16 -> due 21:16
```

The last window does not chain. The day's accumulated drift is dropped and the
next day starts clean at 06:00.

## Usage

```sh
python3 window_anchor.py            # run the current window, schedule the next
python3 window_anchor.py --dry-run  # run the anchor, print the next time only
python3 window_anchor.py --show     # inspect state.json
```

`state.json` holds the slot index, the last fire time, and the next due time.
It is gitignored — the sequence is local to wherever the job runs.

On a cold start (no state) the script snaps to whichever nominal window is
closest to the current time, then follows the sequence from there.

## Kickoff

Run it once at (or near) one of the four windows; from then on it re-arms
itself via `at`. If `at` is unavailable, the script prints the next due time
instead of failing, and an external scheduler can consume `next_due_at` from
`state.json`.

## Anchor work

`run_anchor()` in `window_anchor.py` is the hook for the actual procedure —
currently a logging placeholder, pending the spec.

# window anchor schedule

Four windows a day, nominally **06:00 / 11:00 / 16:00 / 21:00 (UTC+8)**.

## Drift-following

The windows are not pinned to the wall clock. Each run schedules the next one
relative to when it actually fired, so a late trigger carries the rest of the
day with it:

```
06:10 -> 11:10 -> 16:10 -> 21:10 -> 06:10 (next day)
```

Gaps are 5h / 5h / 5h / 9h — the last one wraps the night, so the cycle still
closes on exactly 24 hours and drift never compounds beyond one lap.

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

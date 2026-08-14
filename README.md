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

## Setup (Windows)

```
python window_anchor.py --install
```

That registers a **WindowAnchor** task that ticks every 10 minutes. Each tick is
cheap: the script checks whether the next window is due and returns immediately
if it isn't. Only when a window comes due does it anchor and record the next
one.

Ticking on a fixed cadence rather than self-scheduling one-shot tasks is
deliberate — `schtasks` parses one-shot dates according to the system locale,
which is a reliable source of breakage, and a ticking task also survives reboots
and sleep. If the PC was off when a window came due, the first tick after it
wakes anchors immediately and the rest of the day chains off that time.

### A locked screen is fine; sleep is the thing to check

Locking does not log you out, so the task runs normally in a locked session and
reads the same Claude Code credentials.

Sleep is different — a sleeping machine runs nothing. The task is registered
with `-WakeToRun`, which asks Windows to wake for a tick, but that depends on
wake timers being enabled in the active power plan and does not resume from full
hibernation on every system. Check the power settings and confirm the first
morning rather than assuming:

```
powercfg /q SCHEME_CURRENT SUB_SLEEP STANDBYIDLE
```

`0x00000000` means never sleep. Otherwise, verify against `state.json` that the
06:00 window actually fired.

## Usage

```
python window_anchor.py             # a tick: anchor if due, otherwise do nothing
python window_anchor.py --force     # anchor now regardless of schedule
python window_anchor.py --dry-run   # report what would happen; change nothing
python window_anchor.py --show      # inspect state.json
```

`state.json` holds the slot index, the last fire time, and the next due time.
It is gitignored — the sequence is local to wherever the job runs.

On a cold start (no state) the script snaps to whichever nominal window is
closest to the current time, anchors, and follows the sequence from there.

## Anchor work

`run_anchor()` runs `claude -p "hi"` and throws the reply away. The window
starts on the request, not on its size, so one word is enough.

**It has to go through Claude Code, not the API.** The subscription's 5-hour
usage window only starts on a request billed to the subscription; API traffic is
a separate quota (and separate money) that never touches it. So Claude Code on
the machine running this must be logged in with the subscription account —
`claude /login` with the Anthropic account, not an API key. An API key in
`ANTHROPIC_API_KEY` will silently take precedence and bill the wrong quota.

A failed anchor (`claude` missing, not logged in, timeout) is logged and recorded
in `state.json` as `last_exit_code`, and the next window is still scheduled — one
bad call doesn't stall the chain.

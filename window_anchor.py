#!/usr/bin/env python3
"""Window anchor runner with drift-following self-rescheduling.

The four daily windows are nominally 06:00 / 11:00 / 16:00 / 21:00 (UTC+8).
Instead of pinning them to the wall clock, each run schedules the next one
relative to when this run actually fired, so a late trigger carries the whole
rest of the day with it:

    06:10 fires  ->  next at 11:10  ->  16:10  ->  21:10  ->  06:10 next day

Gaps between consecutive windows are 5h, 5h, 5h, 9h (21:00 -> 06:00 wraps the
night), so the cycle still closes on exactly 24 hours.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))

# Nominal start of each window, and the gap to the window that follows it.
WINDOWS = [
    {"name": "morning", "hour": 6, "gap_hours": 5},
    {"name": "midday", "hour": 11, "gap_hours": 5},
    {"name": "afternoon", "hour": 16, "gap_hours": 5},
    {"name": "evening", "hour": 21, "gap_hours": 9},
]

STATE_PATH = Path(__file__).with_name("state.json")


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n")


def pick_slot(now: datetime, state: dict) -> int:
    """Which window is this run? Follow the stored sequence when we have one."""
    last = state.get("slot")
    if last is not None:
        return (last + 1) % len(WINDOWS)
    # Cold start: snap to whichever nominal window we are closest to.
    return min(
        range(len(WINDOWS)),
        key=lambda i: abs(now.hour * 60 + now.minute - WINDOWS[i]["hour"] * 60),
    )


def next_fire(now: datetime, slot: int) -> datetime:
    return now + timedelta(hours=WINDOWS[slot]["gap_hours"])


def run_anchor(window: dict, now: datetime) -> int:
    """Do the actual window anchor work.

    Placeholder until the anchor procedure is specified — it logs the window and
    exits clean so the scheduling loop can be exercised end to end.
    """
    print(f"[{now.isoformat()}] window anchor: {window['name']}")
    return 0


def schedule_next(when: datetime, dry_run: bool) -> None:
    """Hand the next fire time to the scheduler.

    Uses `at` if available; otherwise prints the time for an external scheduler
    (a one-shot Routine, systemd timer, etc.) to pick up.
    """
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
    ]
    if dry_run:
        print(f"would schedule next run at {when.isoformat()}")
        return
    try:
        subprocess.run(
            ["at", when.astimezone().strftime("%H:%M %m/%d/%Y")],
            input=" ".join(cmd) + "\n",
            text=True,
            check=True,
            capture_output=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        print(f"could not self-schedule via `at` ({exc}); next run due {when.isoformat()}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="run the anchor but do not schedule")
    parser.add_argument("--show", action="store_true", help="print current state and exit")
    args = parser.parse_args()

    state = load_state()
    if args.show:
        print(json.dumps(state, indent=2) if state else "no state yet")
        return 0

    now = datetime.now(TZ)
    slot = pick_slot(now, state)
    window = WINDOWS[slot]

    rc = run_anchor(window, now)

    upcoming = next_fire(now, slot)
    state.update(
        {
            "slot": slot,
            "window": window["name"],
            "last_fired_at": now.isoformat(),
            "last_exit_code": rc,
            "next_due_at": upcoming.isoformat(),
        }
    )
    save_state(state)
    schedule_next(upcoming, args.dry_run)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

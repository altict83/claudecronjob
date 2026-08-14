#!/usr/bin/env python3
"""Window anchor runner with drift-following self-rescheduling.

The four daily windows are nominally 06:00 / 11:00 / 16:00 / 21:00 (UTC+8).
Within a day they are not pinned to the wall clock: each run schedules the next
one 5 hours after when *it* actually fired, so drift chains forward from the
most recent trigger rather than from the nominal time.

    06:10 fires -> next due 11:10, actually fires 11:13 -> next due 16:13 -> ...

The last window of the day does not chain. The day's drift is dropped and the
first window of the next day goes back to a clean 06:00.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))

# Nominal start of each window. `gap_hours` chains the next run off this run's
# actual fire time; None means "stop chaining and reset to the first window".
WINDOWS = [
    {"name": "morning", "hour": 6, "gap_hours": 5},
    {"name": "midday", "hour": 11, "gap_hours": 5},
    {"name": "afternoon", "hour": 16, "gap_hours": 5},
    {"name": "evening", "hour": 21, "gap_hours": None},
]

STATE_PATH = Path(__file__).with_name("state.json")

# The anchor exists only to start the usage window, so it runs the smallest
# request the API accepts: cheapest model, one-token prompt, one-token cap.
ANCHOR_MODEL = "claude-haiku-4-5"
ANCHOR_PROMPT = "hi"
ANCHOR_MAX_TOKENS = 1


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
    """Chain off this run's actual fire time, except at the end of the day.

    After the last window the drift is discarded: the next run is the nominal
    start of the first window, tomorrow.
    """
    gap = WINDOWS[slot]["gap_hours"]
    if gap is not None:
        return now + timedelta(hours=gap)
    tomorrow = now.date() + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time(), tzinfo=TZ).replace(
        hour=WINDOWS[0]["hour"]
    )


def run_anchor(window: dict, now: datetime) -> int:
    """Send a one-token message so the usage window starts counting from here.

    The reply is discarded — only the fact that a request landed matters.
    """
    import anthropic

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY, or an `ant auth login` profile
    try:
        response = client.messages.create(
            model=ANCHOR_MODEL,
            max_tokens=ANCHOR_MAX_TOKENS,
            messages=[{"role": "user", "content": ANCHOR_PROMPT}],
        )
    except (anthropic.APIError, TypeError) as exc:
        # TypeError covers the no-credentials case, which the SDK raises before
        # it ever builds a request.
        print(f"[{now.isoformat()}] {window['name']}: anchor failed — {exc}")
        return 1

    usage = response.usage
    print(
        f"[{now.isoformat()}] {window['name']}: anchored on {response.model} "
        f"({usage.input_tokens} in / {usage.output_tokens} out)"
    )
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

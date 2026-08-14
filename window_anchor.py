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

# The anchor goes through the Claude Code CLI, not the API: the subscription's
# 5-hour usage window only starts on a request billed to the subscription, and
# API traffic is a separate quota that never touches it. Claude Code on this
# machine must therefore be logged in with the subscription account, not an API
# key. The prompt is one word — the window starts on the request, not its size.
ANCHOR_CMD = ["claude", "-p", "hi"]
ANCHOR_TIMEOUT_SECONDS = 120

# Windows Task Scheduler ticks the script on this cadence; the script itself
# decides whether a window is actually due.
TASK_NAME = "WindowAnchor"
TICK_MINUTES = 10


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
    """Send one prompt through Claude Code so the usage window starts here.

    The reply is discarded — only the fact that a request landed matters.
    """
    try:
        result = subprocess.run(
            ANCHOR_CMD,
            capture_output=True,
            text=True,
            timeout=ANCHOR_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        print(f"[{now.isoformat()}] {window['name']}: `claude` not on PATH")
        return 1
    except subprocess.TimeoutExpired:
        print(f"[{now.isoformat()}] {window['name']}: timed out")
        return 1

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        print(
            f"[{now.isoformat()}] {window['name']}: anchor failed — "
            f"{detail[-1] if detail else f'exit {result.returncode}'}"
        )
        return result.returncode

    print(f"[{now.isoformat()}] {window['name']}: anchored")
    return 0


def is_due(now: datetime, state: dict) -> bool:
    """Has the next window arrived? No stored due time means a cold start."""
    due = state.get("next_due_at")
    return due is None or now >= datetime.fromisoformat(due)


INSTALL_PS1 = r"""
$action  = New-ScheduledTaskAction -Execute '{python}' -Argument '"{script}"'
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) `
    -RepetitionInterval (New-TimeSpan -Minutes {tick})
$settings = New-ScheduledTaskSettingsSet `
    -WakeToRun `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName '{task}' -Action $action -Trigger $trigger `
    -Settings $settings -Force | Out-Null
Write-Output 'Registered scheduled task: {task}'
"""


def install_task() -> int:
    """Register the Windows scheduled task that ticks this script.

    Registered via PowerShell rather than schtasks for two reasons: schtasks
    parses one-shot dates by system locale, and it cannot set WakeToRun. The
    task ticks on a fixed interval and each tick returns immediately unless a
    window is due.

    WakeToRun brings the machine out of sleep for a tick. It is harmless on a
    machine that never sleeps, and it depends on wake timers being enabled in
    the active power plan — it cannot resume from full hibernation on every
    system, so verify the first morning rather than assuming.
    """
    script = INSTALL_PS1.format(
        python=sys.executable,
        script=Path(__file__).resolve(),
        tick=TICK_MINUTES,
        task=TASK_NAME,
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
    )
    print((result.stdout or result.stderr).strip())
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="anchor now even if the window is not due")
    parser.add_argument("--dry-run", action="store_true", help="report what would happen; change nothing")
    parser.add_argument("--show", action="store_true", help="print current state and exit")
    parser.add_argument("--install", action="store_true", help="register the Windows scheduled task")
    args = parser.parse_args()

    if args.install:
        return install_task()

    state = load_state()
    if args.show:
        print(json.dumps(state, indent=2) if state else "no state yet")
        return 0

    now = datetime.now(TZ)
    if not (args.force or is_due(now, state)):
        # The common case: a tick between windows. Say nothing worth logging.
        return 0

    slot = pick_slot(now, state)
    window = WINDOWS[slot]
    upcoming = next_fire(now, slot)

    if args.dry_run:
        print(f"would anchor {window['name']} now; next due {upcoming.isoformat()}")
        return 0

    rc = run_anchor(window, now)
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
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

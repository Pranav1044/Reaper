"""Prepare or remove the Reaper login task. Does not change Windows until asked."""

from __future__ import annotations

import argparse
import subprocess
import sys

from core.runtime import main_script, pythonw_path, write_log

TASK_NAME = "Reaper"


def task_command() -> str:
    pythonw = pythonw_path()
    script = main_script()
    return f'"{pythonw}" "{script}"'


def install_script() -> str:
    pythonw = str(pythonw_path()).replace("'", "''")
    script = str(main_script()).replace("'", "''")
    workdir = str(main_script().parent).replace("'", "''")
    return f"""
$action = New-ScheduledTaskAction -Execute '{pythonw}' -Argument '"{script}"' -WorkingDirectory '{workdir}'
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = 'PT20S'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -StartWhenAvailable
Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
"""


def remove_script() -> str:
    return f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false"


def run_powershell(command: str) -> int:
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.stdout.strip():
        print(completed.stdout.strip())
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "scheduled task command failed").strip()
        print(detail)
        write_log(f"autostart failed: {detail}")
    return completed.returncode


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Show, install, or remove Reaper auto-start.")
    parser.add_argument("--install", action="store_true", help="Create the login task. Ask first.")
    parser.add_argument("--remove", action="store_true", help="Delete the login task.")
    parser.add_argument("--status", action="store_true", help="Show whether the login task exists.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    print(f"pythonw: {pythonw_path()}")
    print(f"script: {main_script()}")
    print(f"command: {task_command()}")
    if args.install:
        if not pythonw_path().exists():
            print("FAIL: .venv\\Scripts\\pythonw.exe was not found.")
            return 1
        return run_powershell(install_script())
    if args.remove:
        return run_powershell(remove_script())
    if args.status:
        return run_powershell(f"Get-ScheduledTask -TaskName '{TASK_NAME}' | Format-List TaskName, State")
    print("No Windows setting was changed. Pass --install only after you approve auto-start.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

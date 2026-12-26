"""Read the current Windows media session without a new library."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
Function Await($WinRtTask, $ResultType) {
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime] | Out-Null
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$session = $mgr.GetCurrentSession()
if (-not $session) {
  $sessions = @($mgr.GetSessions())
  if ($sessions.Count -gt 0) { $session = $sessions[0] }
}
if (-not $session) {
  @{ title = ''; artist = ''; status = ''; app = '' } | ConvertTo-Json -Compress
  exit 0
}
$props = Await ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
$info = $session.GetPlaybackInfo()
@{
  title = [string]$props.Title
  artist = [string]$props.Artist
  status = [string]$info.PlaybackStatus
  app = [string]$session.SourceAppUserModelId
} | ConvertTo-Json -Compress
"""


CONTROL_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$action = '__ACTION__'
Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
Function Await($WinRtTask, $ResultType) {
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime] | Out-Null
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$session = $mgr.GetCurrentSession()
if (-not $session) {
  $sessions = @($mgr.GetSessions())
  if ($sessions.Count -gt 0) { $session = $sessions[0] }
}
if (-not $session) {
  @{ ok = $false; reason = 'no-session' } | ConvertTo-Json -Compress
  exit 0
}
$ok = $false
if ($action -eq 'pause') {
  $ok = Await ($session.TryPauseAsync()) ([bool])
} elseif ($action -eq 'resume') {
  $ok = Await ($session.TryPlayAsync()) ([bool])
} elseif ($action -eq 'next') {
  $ok = Await ($session.TrySkipNextAsync()) ([bool])
} elseif ($action -eq 'previous') {
  $ok = Await ($session.TrySkipPreviousAsync()) ([bool])
}
@{ ok = [bool]$ok; reason = '' } | ConvertTo-Json -Compress
"""

CONTROL_ACTIONS = {"pause", "resume", "next", "previous"}


def _run_powershell(script: str) -> str:
    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if completed.returncode != 0:
        return ""
    return (completed.stdout or "").strip()


def current_session() -> dict[str, str]:
    empty = {"title": "", "artist": "", "status": "", "app": ""}
    if sys.platform != "win32":
        return empty
    text = _run_powershell(SCRIPT)
    if not text:
        return empty
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return empty
    if not isinstance(data, dict):
        return empty
    return {
        "title": str(data.get("title") or ""),
        "artist": str(data.get("artist") or ""),
        "status": str(data.get("status") or ""),
        "app": str(data.get("app") or ""),
    }


def session_command(action: str) -> bool:
    """Ask the current Windows media session to pause, play, skip, or go back."""
    if action not in CONTROL_ACTIONS:
        raise RuntimeError(f"No media session command is mapped for action {action!r}.")
    if sys.platform != "win32":
        return False
    text = _run_powershell(CONTROL_SCRIPT.replace("__ACTION__", action))
    if not text:
        return False
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    return bool(data.get("ok"))


def session_label(session: dict[str, Any] | None = None) -> str:
    current = session or current_session()
    title = str(current.get("title") or "").strip()
    artist = str(current.get("artist") or "").strip()
    status = str(current.get("status") or "").strip()
    if title and artist:
        return f"{title} by {artist} ({status or 'unknown'})"
    if title:
        return f"{title} ({status or 'unknown'})"
    return status or "(no media session)"

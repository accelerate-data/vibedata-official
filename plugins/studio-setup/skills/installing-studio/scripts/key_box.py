"""The operating system's own password box, so `create` can ask for the bootstrap key when Claude runs it.

The key goes from the box straight into this process. It is never printed, logged or passed as an argument:
the message text travels as an argument or environment value, the answer comes back on the box's stdout.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from collections.abc import Callable

TITLE = "Vibedata install"
# A box left open this long gives up, so an unattended run does not wait for ever.
WAIT_SECONDS = 600

_MAC_ASK = [
    "osascript",
    "-e", "on run argv",
    "-e", f'display dialog (item 1 of argv) with title "{TITLE}" default answer "" with hidden answer '
          'buttons {"Cancel", "OK"} default button "OK" with icon note',
    "-e", "return text returned of result",
    "-e", "end run",
]  # fmt: skip
_MAC_CONFIRM = [
    "osascript",
    "-e", "on run argv",
    "-e", f'display dialog (item 1 of argv) with title "{TITLE}" buttons {{"No", "Yes"}} default button "Yes"',
    "-e", "return button returned of result",
    "-e", "end run",
]  # fmt: skip
# Windows PowerShell 5.1 shows Get-Credential as a window; the message arrives in an environment value.
_WINDOWS_ASK = [
    "powershell.exe", "-NoProfile", "-Command",
    "$c = Get-Credential -UserName 'bootstrap key' -Message $env:VD_KEY_BOX_MESSAGE; "
    "if ($c) { $c.GetNetworkCredential().Password } else { exit 1 }",
]  # fmt: skip
_WINDOWS_CONFIRM = [
    "powershell.exe", "-NoProfile", "-Command",
    "Add-Type -AssemblyName System.Windows.Forms; "
    f"[System.Windows.Forms.MessageBox]::Show($env:VD_KEY_BOX_MESSAGE, '{TITLE}', 'YesNo')",
]  # fmt: skip


def _system() -> str:
    return platform.system()


def available(system: str = "", which: Callable[[str], str | None] | None = None, env=None) -> bool:
    """Whether a box can open on this computer's screen."""
    system, env, which = system or _system(), os.environ if env is None else env, which or shutil.which
    if system == "Darwin":
        # Over SSH, osascript runs but cannot reach the logged-in screen, and its failure reads as a cancel.
        over_ssh = bool(env.get("SSH_CONNECTION") or env.get("SSH_TTY"))
        return which("osascript") is not None and not over_ssh
    if system == "Windows":
        return which("powershell.exe") is not None
    return which("zenity") is not None and bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def _commands(kind: str, message: str, system: str) -> tuple[list[str], dict | None]:
    if system == "Darwin":
        return ([*(_MAC_ASK if kind == "ask" else _MAC_CONFIRM), message], None)
    if system == "Windows":
        return (
            _WINDOWS_ASK if kind == "ask" else _WINDOWS_CONFIRM,
            {**os.environ, "VD_KEY_BOX_MESSAGE": message},
        )
    if kind == "ask":
        return (["zenity", "--entry", "--hide-text", f"--title={TITLE}", f"--text={message}"], None)
    return (["zenity", "--question", f"--title={TITLE}", f"--text={message}"], None)


def ask(message: str, system: str = "", run=subprocess.run) -> str | None:
    """The typed text, or None when the user cancels or the box gives up."""
    args, env = _commands("ask", message, system or _system())
    try:
        done = run(args, capture_output=True, text=True, timeout=WAIT_SECONDS, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.rstrip("\r\n")


def confirm(message: str, system: str = "", run=subprocess.run) -> bool:
    system = system or _system()
    args, env = _commands("confirm", message, system)
    try:
        done = run(args, capture_output=True, text=True, timeout=WAIT_SECONDS, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if system == "Linux":
        return done.returncode == 0
    return done.returncode == 0 and done.stdout.strip() == "Yes"

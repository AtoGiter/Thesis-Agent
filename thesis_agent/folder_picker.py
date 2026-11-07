"""Open the macOS 'Choose Folder' dialog (the server runs on the owner's Mac, so it can)."""
import subprocess
import sys
from typing import Callable

SCRIPT = (
    'POSIX path of (choose folder with prompt "Choose the folder with your papers" '
    "default location (path to desktop))"
)


def pick_folder(
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    platform: str = sys.platform,
) -> str | None:
    """Return the chosen folder path, or None if the owner cancelled."""
    if platform != "darwin":
        raise NotImplementedError("Folder dialog is only available on macOS.")
    result = runner(["osascript", "-e", SCRIPT], capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        if "-128" in result.stderr or "canceled" in result.stderr.lower():
            return None
        raise RuntimeError(result.stderr.strip() or "Folder dialog failed.")
    path = result.stdout.strip()
    return path.rstrip("/") or "/" if path else None

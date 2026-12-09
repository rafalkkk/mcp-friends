import ctypes
import os
import re
import winreg
from datetime import datetime
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("path-fixer")

KEYS = {
    "user": (winreg.HKEY_CURRENT_USER, r"Environment"),
    "machine": (
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
    ),
}
BACKUP_DIR = Path(__file__).parent / "path-backups"

LEADING_COLON = re.compile(r"^:[\\/]")  # ":\Users\..." -> drive letter lost
MISSING_LEADING_PCT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)%(.*)$")  # "USERPROFILE%\x"
MISSING_TRAILING_PCT = re.compile(r"^%([A-Za-z_][A-Za-z0-9_]*)([\\/].*)?$")  # "%USERPROFILE\x"


def _read(scope: str) -> tuple[str, int]:
    root, sub = KEYS[scope]
    with winreg.OpenKey(root, sub) as key:
        try:
            return winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            return "", winreg.REG_EXPAND_SZ


def _known_vars() -> set[str]:
    return {k.upper() for k in os.environ}


def _repair(entry: str, drive: str) -> tuple[str, str] | None:
    """Return (fixed_entry, reason) or None when the entry looks fine."""
    stripped = entry.strip()
    if not stripped:
        return None
    known = _known_vars()

    if LEADING_COLON.match(stripped):
        return f"{drive}{stripped}", f"missing drive letter (assumed {drive})"

    m = MISSING_LEADING_PCT.match(stripped)
    if m and m.group(1).upper() in known:
        return f"%{m.group(1)}%{m.group(2)}", "missing leading % sign"

    m = MISSING_TRAILING_PCT.match(stripped)
    if m and m.group(1).upper() in known and "%" not in stripped[1:]:
        return f"%{m.group(1)}%{m.group(2) or ''}", "missing closing % sign"

    return None


def _analyze(raw: str, drive: str) -> list[dict]:
    result = []
    for entry in raw.split(";"):
        fix = _repair(entry, drive)
        result.append(
            {
                "original": entry,
                "fixed": fix[0] if fix else entry,
                "reason": fix[1] if fix else None,
            }
        )
    return result


def _default_drive() -> str:
    return os.environ.get("SystemDrive", "C:")[0].upper()


def _check_args(scope: str, drive: str) -> str:
    if scope not in KEYS:
        raise ValueError("scope must be 'user' or 'machine'")
    drive = drive.strip().rstrip(":").upper() or _default_drive()
    if not re.fullmatch(r"[A-Z]", drive):
        raise ValueError("drive must be a single letter, e.g. 'C'")
    return drive


@mcp.tool()
def inspect_path(scope: str = "user", drive: str = "") -> dict:
    """Show damaged entries in the Windows PATH variable without changing anything.

    Detects entries that lost their drive letter (":\\Users\\...") or a % sign
    ("USERPROFILE%\\...", "%USERPROFILE\\...") and proposes a fix.

    Args:
        scope: "user" (default) or "machine".
        drive: drive letter to restore; defaults to the system drive.
    """
    drive = _check_args(scope, drive)
    raw, _ = _read(scope)
    entries = _analyze(raw, drive)
    return {
        "scope": scope,
        "total_entries": len(entries),
        "damaged": [e for e in entries if e["reason"]],
    }


@mcp.tool()
def fix_path(scope: str = "user", drive: str = "", apply: bool = False) -> dict:
    """Repair damaged PATH entries (missing drive letter or % sign).

    Runs as a dry run unless apply=true. When applying, the previous value is
    saved to a backup file and the registry value type (REG_EXPAND_SZ) is kept.
    Newly opened terminals/apps pick up the change. The "machine" scope needs
    administrator rights.

    Args:
        scope: "user" (default) or "machine".
        drive: drive letter to restore; defaults to the system drive.
        apply: write the corrected value to the registry.
    """
    drive = _check_args(scope, drive)
    raw, value_type = _read(scope)
    entries = _analyze(raw, drive)
    changes = [e for e in entries if e["reason"]]
    out = {"scope": scope, "applied": False, "changes": changes}
    if not changes or not apply:
        return out

    BACKUP_DIR.mkdir(exist_ok=True)
    backup = BACKUP_DIR / f"path-{scope}-{datetime.now():%Y%m%d-%H%M%S}.txt"
    backup.write_text(raw, encoding="utf-8")

    new_value = ";".join(e["fixed"] for e in entries)
    root, sub = KEYS[scope]
    with winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ, new_value)

    ctypes.windll.user32.SendMessageTimeoutW(
        0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(ctypes.c_ulong())
    )
    out.update(applied=True, backup=str(backup))
    return out


if __name__ == "__main__":
    mcp.run(transport="stdio")

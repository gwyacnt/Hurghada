"""Optional per-user timers. No units are written or started during discovery.

Each explicit opt-in authorizes the exact archived prompt and recurrence. Units
contain only a local opaque identifier. Changing the source invalidates consent.
No archived command, URL, title or prompt is interpreted as code or a unit option.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import importer

_ROOT = Path(__file__).resolve().parent
_STATE = _ROOT / "data/workflows"
_UNITS = Path.home() / ".config/systemd/user"
_SOURCE = importer.ARCHIVE / "private/schedules.json"
_DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_ID = re.compile(r"[a-f0-9]{24}")
_UTC = dt.timezone.utc


def _now():
    return dt.datetime.now(_UTC)


def _parse(event, zone):
    """Support plain daily/weekly UTC events only. Never approximate unknown recurrences."""
    match = re.fullmatch(
        r"BEGIN:VEVENT\nDTSTART:(\d{8}T\d{6}Z)\nRRULE:FREQ=(DAILY|WEEKLY;BYDAY=[A-Z,]+)\nEND:VEVENT",
        event.replace("\r\n", "\n").strip())
    if not match:
        raise ValueError("Unsupported recurrence")
    start = dt.datetime.strptime(match[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=_UTC)
    now = _now()
    if start > now:
        raise ValueError("Future start dates are not supported")
    daily = match[2] == "DAILY"
    days = list(range(7)) if daily else sorted({_DAYS.index(d) for d in match[2].split("=")[1].split(",")})
    names = ",".join(_NAMES[i] for i in days)
    clock = start.strftime("%H:%M:%S")
    calendar = ("" if daily else names + " ") + "*-*-* " + clock + " UTC"
    upcoming = dt.datetime.combine(now.date(), start.timetz())
    while upcoming <= now or upcoming.weekday() not in days:
        upcoming += dt.timedelta(days=1)
    local = upcoming.astimezone(ZoneInfo(zone or "UTC"))
    label = ("Daily" if daily else names) + " at " + clock + " UTC · Next " + local.strftime("%a %d %b %Y, %H:%M:%S %Z")
    return calendar, label, days, start.timetz()


def _rows():
    try:
        entries = json.loads(_SOURCE.read_bytes())
    except FileNotFoundError:
        entries = []
    if not isinstance(entries, list):
        raise ValueError("The workflow archive is invalid")
    rows = {}
    seen = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title, prompt, event = (entry.get(k) for k in ("title", "prompt", "schedule"))
        if not all(isinstance(s, str) and s.strip() for s in (title, prompt, event)):
            continue
        digest = hashlib.sha256(json.dumps([title, prompt, event], ensure_ascii=False).encode()).hexdigest()
        key = digest[:24]
        fingerprint = " ".join(prompt.split()).casefold()
        try:
            cal, label, days, clock = _parse(event, entry.get("default_timezone"))
        except (ValueError, KeyError, TypeError, ZoneInfoNotFoundError):
            cal, label, days, clock = "", "Unsupported schedule", [], None
        row = dict(id=key, title=title, prompt=prompt, schedule=label, digest=digest,
                   supported=bool(cal) and entry.get("is_enabled") is False,
                   calendar=cal, days=days, clock=clock)
        if fingerprint in seen:
            # Even a renamed or differently timed copy is ambiguous. Do not duplicate it.
            previous = seen[fingerprint]
            if previous == key and rows[key]["supported"] and row["supported"]:
                continue
            rows[previous]["supported"] = row["supported"] = False
        seen[fingerprint] = key
        rows[key] = row
    # Locally authored schedules are independent of any imported archive. Reject
    # symlinks, invalid file names and records that no longer pass validation.
    for path in sorted(_STATE.glob("*.json")):
        if not _ID.fullmatch(path.stem) or path.stem in rows or path.is_symlink() or not path.is_file():
            continue
        try:
            rows[path.stem] = _local_row(path.stem, json.loads(path.read_bytes()))
        except (ValueError, OSError):
            continue
    return rows


def _local_row(key, data):
    if not isinstance(data, dict):
        raise ValueError("Invalid schedule")
    title, prompt, when, days = (data.get(k) for k in ("title", "prompt", "time", "days"))
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
        raise ValueError("Enter a title of up to 120 characters.")
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 16000:
        raise ValueError("Enter a prompt of up to 16,000 characters.")
    if not isinstance(when, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", when):
        raise ValueError("Enter a valid time.")
    if (not isinstance(days, list) or not 1 <= len(days) <= 7
            or any(type(day) is not int or day not in range(7) for day in days)):
        raise ValueError("Select one or more days.")
    days = sorted(set(days))
    zone = data.get("zone", "UTC")
    if (not isinstance(zone, str) or len(zone) > 80 or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+)*", zone)
            or zone.startswith(("right/", "posix/"))):
        raise ValueError("Choose an IANA time zone such as Europe/Amsterdam.")
    try:
        tz = ZoneInfo(zone)
    except ZoneInfoNotFoundError:
        raise ValueError("That time zone is unavailable on this computer.") from None
    clock = dt.time.fromisoformat(when).replace(tzinfo=tz)
    daily = len(days) == 7
    names = ",".join(_NAMES[i] for i in days)
    cal = ("" if daily else names + " ") + "*-*-* " + when + ":00 " + zone
    now = _now()
    day = now.astimezone(tz).date()
    # Ignore the nonexistent wall-clock hour at the spring transition.
    while True:
        upcoming = dt.datetime.combine(day, clock)
        instant = upcoming.astimezone(_UTC)
        if day.weekday() in days and instant > now and instant.astimezone(tz) == upcoming:
            break
        day += dt.timedelta(days=1)
    label = ("Daily" if daily else names) + " at " + when + " " + zone + " · Next " + upcoming.strftime("%a %d %b %Y, %H:%M %Z")
    payload = dict(title=title.strip(), prompt=prompt.strip(), time=when, days=days)
    # Preserve the digest of already approved UTC-only, tool-free schedules.
    if zone != "UTC":
        payload["zone"] = zone
    for option in ("web", "tools"):
        if type(data.get(option, False)) is not bool:
            raise ValueError("Choose whether the schedule may use web search and local tools.")
        if data.get(option):
            payload[option] = True
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return dict(payload, id=key, calendar=cal, clock=clock, digest=digest,
                zone=zone, web=data.get("web", False), tools=data.get("tools", False),
                editable=True, schedule=label, supported=True)


def edit(data):
    """Create disabled or update a disabled local schedule, never its archived source."""
    with _lock():
        key = data.get("id")
        if key is not None:
            current = _row(key)
            if not current.get("editable") or current["digest"] != data.get("digest"):
                raise ValueError("Refresh schedules and select a local schedule to edit.")
            if _marker(current).exists() or any(os.path.lexists(p) for p in _unit_data(current)):
                raise ValueError("Disable the schedule before changing it.")
        elif data.get("delete"):
            raise ValueError("Select a local schedule to delete.")
        else:
            key = secrets.token_hex(12)
        target = _STATE / (key + ".json")
        if data.get("delete") is True:
            target.unlink()
            target.with_suffix(".last").unlink(missing_ok=True)
            return {"ok": True}
        row = _local_row(key, data)
        payload = json.dumps({k: row[k] for k in ("title", "prompt", "time", "days", "zone", "web", "tools")})
        if data.get("id") is None:
            _create(target, payload)
        else:
            temporary = target.with_suffix("." + secrets.token_hex(8) + ".pending")
            _create(temporary, payload)
            try:
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        return _public(row)


def _row(key):
    if not isinstance(key, str) or not _ID.fullmatch(key):
        raise ValueError("Unknown workflow")
    row = _rows().get(key)
    if row is None:
        raise ValueError("Unknown workflow")
    return row


def _marker(row):
    return _STATE / (row["id"] + ".enabled")


def _unit_data(row):
    """The calendar is reconstructed exclusively from validated fields."""
    stem = "local-ai-workflow-" + row["id"]
    root = str(_ROOT)
    if not re.fullmatch(r"/[\w/ .-]+", root):
        raise ValueError("Unsupported application path")
    service = f"""[Unit]
Description=Zawty scheduled conversation
After=local-ai-engine.service local-ai-fallback.service
ConditionPathExists={_marker(row)}

[Service]
Type=oneshot
WorkingDirectory={root}
ExecStart=/usr/bin/python3 -B "{root}/workflows.py" --run {row['id']}
UMask=0077
NoNewPrivileges=yes
TimeoutStartSec=15min
StandardOutput=null
StandardError=null
"""
    timer = f"""[Unit]
Description=Zawty conversation timer

[Timer]
OnCalendar={row['calendar']}
AccuracySec=1s
Persistent=false
Unit={stem}.service

[Install]
WantedBy=timers.target
"""
    return {_UNITS / (stem + ".service"): service, _UNITS / (stem + ".timer"): timer}


def _control(*args, check=True):
    try:
        result = subprocess.run(["/usr/bin/systemctl", "--user", "--no-pager", "--no-ask-password", *args],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=25)
    except (OSError, subprocess.TimeoutExpired):
        if not check:
            return False
        raise RuntimeError("The user timer manager is unavailable") from None
    if check and result.returncode:
        raise RuntimeError("The user timer manager could not apply the change")
    return result.returncode == 0


@contextlib.contextmanager
def _lock():
    _STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(_STATE / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _matches(path, expected):
    try:
        # Upgrades may have an enabled timer with its previous display title.
        if path.is_symlink() or not path.is_file():
            return False
        actual = path.read_text()
        return any(actual == expected.replace("Description=Zawty ", f"Description={name} ", 1)
                   for name in ("Zawty", "Hurghada", "Local AI"))
    except (OSError, UnicodeError):
        return False


def _create(path, text):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _active(row):
    if not row["supported"] or not _matches(_marker(row), row["digest"]):
        return False
    units = _unit_data(row)
    if not all(_matches(p, body) for p, body in units.items()):
        return False
    _, timer = units
    return _control("is-enabled", timer.name, check=False) and _control("is-active", timer.name, check=False)


def _public(row):
    fields = ("id", "title", "prompt", "schedule", "supported")
    if row.get("editable"):
        fields += ("editable", "digest", "time", "days", "zone", "web", "tools")
    return {**{k: row[k] for k in fields}, "active": _active(row)}


def list_workflows():
    """Read-only discovery. Neither copies prompts nor installs or starts units."""
    return [_public(row) for row in _rows().values()]


def enable(id, digest=None):
    """Requires an explicit authenticated opt-in for this exact reviewed record."""
    row = _row(id)
    if not row["supported"]:
        raise ValueError("An active, duplicated or unsupported schedule cannot be enabled")
    with _lock():
        row = _row(id)
        if not row["supported"] or row.get("editable") and digest != row["digest"]:
            raise ValueError("This schedule changed. Review it again before enabling.")
        if _active(row):
            return _public(row)
        units = _unit_data(row)
        _, timer = units
        marker = _marker(row)
        _UNITS.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path, body in [*units.items(), (marker, row["digest"])]:
            if os.path.lexists(path) and not _matches(path, body):
                raise ValueError("Conflicting local files prevent enabling this workflow")
        if not timer.exists() and (_control("is-active", timer.name, check=False)
                                   or _control("is-enabled", timer.name, check=False)):
            raise ValueError("A timer with this name already exists")
        created = []
        attempted = False
        try:
            for path, body in units.items():
                if not path.exists():
                    _create(path, body)
                    created.append(path)
            _control("daemon-reload")
            if not marker.exists():
                _create(marker, row["digest"])
            attempted = True
            _control("enable", "--now", timer.name)
            if not _active(row):
                raise RuntimeError("The local timer did not activate")
        except BaseException:
            if _matches(marker, row["digest"]):
                marker.unlink(missing_ok=True)
            if attempted:
                _control("disable", "--now", timer.name, check=False)
            for path in created:
                if _matches(path, units[path]):
                    path.unlink(missing_ok=True)
            _control("daemon-reload", check=False)
            raise
        return _public(row)


def disable(id):
    """Revoke approval before stopping the timer, even if systemd is unavailable."""
    row = _row(id)
    units = _unit_data(row)
    service, timer = units
    marker = _marker(row)
    if not marker.exists() and not any(p.exists() for p in units):
        return _public(row)
    with _lock():
        if _matches(marker, row["digest"]):
            marker.unlink(missing_ok=True)
        if not all(not os.path.lexists(p) or _matches(p, body) for p, body in units.items()):
            raise ValueError("Workflow revoked. Conflicting unit files were left untouched.")
        if timer.exists():
            _control("disable", "--now", timer.name)
        if service.exists():
            _control("stop", service.name)
        for path in units:
            path.unlink(missing_ok=True)
        _control("daemon-reload")
        return _public(row)


def _callback(title, prompt, **permissions):
    import chat
    chat.run_workflow(title, prompt, **permissions)


def _run(key):
    row = _row(key)
    if not _marker(row).exists():
        return False
    with _lock():
        row = _row(key)
        if not _active(row):
            return False
        now = _now()
        tz = row["clock"].tzinfo
        local = now.astimezone(tz)
        due = dt.datetime.combine(local.date(), row["clock"])
        if due > local:
            due -= dt.timedelta(days=1)
        instant = due.astimezone(_UTC)
        if (instant.astimezone(tz) != due or due.weekday() not in row["days"]
                or not dt.timedelta(0) <= now - instant <= dt.timedelta(minutes=10)):
            return False
        # A local duplicate invocation cannot create another chat for the same occurrence.
        stamp = _STATE / (key + ".last")
        date = due.isoformat()
        if _matches(stamp, date):
            return False
        pending = stamp.with_suffix(".pending")
        if pending.is_symlink():
            return False
        pending.unlink(missing_ok=True)
        _create(pending, date)
        os.replace(pending, stamp)
    if not _matches(_marker(row), row["digest"]):
        return False
    permissions = {key: True for key in ("tools", "web") if row.get(key)}
    _callback(row["title"], row["prompt"], **permissions)
    return True


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--run":
        raise SystemExit(2)
    try:
        _run(sys.argv[2])
    except Exception:
        # Never put private prompts, titles or callback exceptions in the system journal.
        raise SystemExit(1) from None

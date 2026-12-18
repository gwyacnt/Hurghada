"""Scratch-only timer integration. No live systemctl calls and no real archive data."""
import contextlib
import datetime as dt
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import workflows as w


def item(freq="DAILY", enabled=False, prompt="A synthetic example."):
    return {"title": "Synthetic %i $HOME\n[Install] title", "prompt": prompt,
            "schedule": "BEGIN:VEVENT\nDTSTART:20241020T123400Z\nRRULE:FREQ=" + freq + "\nEND:VEVENT",
            "default_timezone": "Europe/Amsterdam", "is_enabled": enabled, "display_schedule": None}


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parent.parent / "work/tools"
        scratch.mkdir(parents=True, exist_ok=True)
        cleanup = contextlib.ExitStack()
        self.addCleanup(cleanup.close)
        self.root = Path(cleanup.enter_context(tempfile.TemporaryDirectory(dir=scratch)))
        self.events = [item(), item("WEEKLY;BYDAY=MO", prompt="Another synthetic prompt.")]
        self.settime = dt.datetime(2026, 12, 14, 12, 34, 3, tzinfo=dt.timezone.utc)
        self.log, self.active = [], set()
        self.fail_enable = False
        for field, value in {
            "_SOURCE": self.root/"schedules.json", "_UNITS": self.root/"units",
            "_STATE": self.root/"data/workflows", "_now": lambda: self.settime,
            "_control": self.control, "_callback": mock.Mock(),
        }.items():
            cleanup.enter_context(mock.patch.object(w, field, value))
        self.save()

    def save(self):
        w._SOURCE.write_text(json.dumps(self.events))

    def control(self, *args, check=True):
        self.log.append(args)
        action = args[0]
        if action in ("is-enabled", "is-active"):
            return args[-1] in self.active
        if action == "enable":
            self.assertIn("--now", args)
            self.active.add(args[-1])
            if self.fail_enable:
                raise RuntimeError("Simulated activation failure")
        elif action == "disable":
            self.active.discard(args[-1])
        elif action not in ("stop", "daemon-reload"):
            self.fail("unexpected control command")
        return True

    def test_discovery_has_no_side_effects(self):
        public = w.list_workflows()
        self.assertEqual(len(public), 2)
        self.assertEqual(set(public[0]), {"title", "prompt", "id", "active", "supported", "schedule"})
        self.assertEqual([r["active"] for r in public], [False,False])
        self.assertEqual([r["supported"] for r in public], [True,True])
        self.assertIn("Mon at 12:34:00 UTC", public[1]["schedule"])
        self.assertIn("13:34:00 CET", public[1]["schedule"])
        for row in public:
            self.assertFalse(w._run(row["id"]))
            self.assertFalse(w.disable(row["id"])["active"])
        self.assertFalse(w._STATE.exists())
        self.assertFalse(w._UNITS.exists())
        self.assertEqual(self.log, [])
        w._callback.assert_not_called()

    def test_unit_validation(self):
        w._UNITS.mkdir()
        for row in w._rows().values():
            units = w._unit_data(row)
            for path, body in units.items():
                self.assertNotIn(row["title"], body)
                self.assertNotIn(row["prompt"], body)
                self.assertNotIn("Wants=", body)
                if path.suffix == ".timer":
                    self.assertIn("Persistent=false", body)
                else:
                    self.assertIn("StandardOutput=null", body)
                    self.assertIn("StandardError=null", body)
                w._create(path, body)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            result = subprocess.run(["/usr/bin/systemd-analyze", "--user", "--recursive-errors=no",
                                     "verify", *map(str, units)], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            subprocess.run(["/usr/bin/systemd-analyze", "calendar", row["calendar"]],
                           capture_output=True, check=True, timeout=10)
        self.assertEqual(self.log, [])
        self.assertFalse(w._STATE.exists())

    def test_legacy_unit_names_survive_an_upgrade(self):
        w._UNITS.mkdir()
        for path, body in w._unit_data(next(iter(w._rows().values()))).items():
            for old in ("Hurghada", "Local AI"):
                path.write_text(body.replace("Description=Zawty ", f"Description={old} "))
                self.assertTrue(w._matches(path, body))
                path.write_text(path.read_text() + "Modified=true")
                self.assertFalse(w._matches(path, body))

    def test_explicit_consent_once_then_revocation(self):
        key = w.list_workflows()[0]["id"]
        self.assertTrue(w.enable(key)["active"])
        self.assertTrue(w.enable(key)["active"])
        self.assertEqual(sum(call[0] == "enable" for call in self.log), 1)
        self.assertTrue(w._run(key))
        self.assertFalse(w._run(key))
        w._callback.assert_called_once_with(self.events[0]["title"], self.events[0]["prompt"])
        self.assertFalse(w.list_workflows()[1]["active"])
        self.assertFalse(w.disable(key)["active"])
        self.assertFalse(w.disable(key)["active"])
        self.settime += dt.timedelta(days=1)
        self.assertFalse(w._run(key))
        self.assertFalse(self.active)
        self.assertEqual(list(w._UNITS.iterdir()), [])
        self.assertEqual(json.loads(w._SOURCE.read_text()), self.events)
        self.assertNotIn(self.events[0]["prompt"], str(self.log))

    def test_no_catchup_or_wrong_weekday(self):
        key = w.list_workflows()[1]["id"]
        w.enable(key)
        self.settime += dt.timedelta(hours=1)
        self.assertFalse(w._run(key))
        self.settime += dt.timedelta(days=1, hours=-1)
        self.assertFalse(w._run(key))
        self.settime += dt.timedelta(days=6)
        self.assertTrue(w._run(key))
        w._callback.assert_called_once()

    def test_duplicate_and_active_sources_blocked(self):
        self.events += [item("WEEKLY;BYDAY=FR", enabled=True), item("MINUTELY", prompt="Invalid cadence")]
        self.events[1]["is_enabled"] = True
        self.save()
        for row in w.list_workflows():
            self.assertFalse(row["supported"])
            with self.assertRaises(ValueError):
                w.enable(row["id"])
        self.assertEqual(self.log, [])
        self.assertFalse(w._UNITS.exists())

    def test_missing_and_changed_record(self):
        key = w.list_workflows()[0]["id"]
        w.enable(key)
        self.events[0]["prompt"] = "New instructions without approval"
        self.save()
        self.assertFalse(w.list_workflows()[0]["active"])
        with self.assertRaises(ValueError):
            w._run(key)
        w._SOURCE.unlink()
        self.assertEqual(w.list_workflows(), [])
        w._callback.assert_not_called()

    def test_fails_closed_on_control_error(self):
        key = w.list_workflows()[0]["id"]
        self.fail_enable = True
        with self.assertRaises(RuntimeError):
            w.enable(key)
        self.assertFalse(w._run(key))
        self.assertFalse(self.active)
        self.assertEqual(list(w._UNITS.iterdir()), [])
        self.assertEqual(list(w._STATE.glob("*.enabled")), [])

    def test_reject_injection_and_unmanaged_units(self):
        for key in ("../escape", "--help", "", "a"*24, None):
            with self.assertRaises(ValueError):
                w.enable(key)
        self.events[0]["schedule"] = self.events[0]["schedule"].replace("DAILY", "DAILY\nExecStart=/bin/true")
        self.save()
        self.assertFalse(w.list_workflows()[0]["supported"])
        row = list(w._rows().values())[1]
        service, timer = w._unit_data(row)
        w._UNITS.mkdir()
        service.write_text("preexisting")
        with self.assertRaises(ValueError):
            w.enable(row["id"])
        self.assertEqual(service.read_text(), "preexisting")
        self.assertFalse(timer.exists())
        self.assertFalse(self.active)


if __name__ == "__main__":
    unittest.main()

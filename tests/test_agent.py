"""python3 -m unittest discover -s tests"""
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "systemagent"))
import systemagent as sa  # noqa: E402

FINE = {"host": "test", "time": "now", "cpu": {"percent": 5.0, "cores": 4, "load": [0.1, 0, 0]}, "memory": {"percent": 20.0, "available_gb": 8, "swap_percent": 0.0},
        "disk": {"path": "/", "percent": 30.0, "free_gb": 50}, "processes": {"total": 9, "zombies": 0, "zombie_parents": []},
        "network": {"errors": 0, "drops": 0, "reachable": True}, "temperature": {}}


def agent(**conf):
    return sa.Agent({**{k: v[0] for k, v in sa.SETTINGS.items()}, **conf}, logging.getLogger("quiet"))


def config(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    f.write(text if isinstance(text, str) else json.dumps(text))
    f.close()
    return Path(f.name)


class Settings(unittest.TestCase):
    def test_it_only_reports_until_told_otherwise(self):
        for conf in (sa.read_config(ROOT / "systemagent" / "config.json"), sa.read_config(config({}))):
            self.assertEqual(conf[1], [])
            self.assertFalse(conf[0]["self_healing_enabled"])
            self.assertTrue(conf[0]["self_heal_dry_run"])
            self.assertFalse(conf[0]["email_alerts_enabled"] or conf[0]["ollama_enabled"])

    def test_a_bad_value_gives_way_to_the_default(self):
        conf, notes = sa.read_config(config({"monitor_interval": 1, "cpu_threshold": 90, "self_healing_enabled": "yes", "zombie_threshold": True, "nonsense": 1, "log_level": "LOUD",
                                             "self_heal_network_service_names": [1]}))
        self.assertEqual((conf["monitor_interval"], conf["cpu_threshold"], conf["self_healing_enabled"], conf["zombie_threshold"], conf["log_level"]), (60, 90.0, False, 10, "INFO"))
        self.assertEqual(len(notes), 6)

    def test_a_report_is_not_sent_to_another_computer_by_accident(self):
        far = {"ollama_enabled": True, "ollama_model": "m", "ollama_host": "http://example.org:11434"}
        self.assertFalse(sa.read_config(config(far))[0]["ollama_enabled"])
        self.assertTrue(sa.read_config(config({**far, "ollama_allow_remote": True}))[0]["ollama_enabled"])

    def test_a_broken_file_stops_the_agent(self):
        self.assertEqual(sa.main(["--once", "--config", str(config("{"))]), 3)


class Judging(unittest.TestCase):
    def test_a_fine_computer(self):
        self.assertEqual(agent().judge(FINE), [])

    def test_each_problem_is_found_and_the_worst_comes_first(self):
        bad = {**FINE, "cpu": {"percent": 99.0, "cores": 2, "load": [9.0, 0, 0]}, "memory": {"percent": 95.0, "available_gb": 1, "swap_percent": 90.0},
               "disk": {"path": "/", "percent": 99.0, "free_gb": 0}, "processes": {"total": 99, "zombies": 50, "zombie_parents": [7]},
               "network": {"errors": 999, "drops": 9999, "reachable": False, "why": "x"}, "temperature": {"core 0": 99.0}}
        found = agent().judge(bad)
        self.assertEqual({(f["part"], f["kind"]) for f in found}, {("cpu", "high"), ("cpu", "load"), ("memory", "high"), ("memory", "swap"), ("disk", "full"), ("processes", "zombies"),
                                                                  ("network", "unreachable"), ("network", "errors"), ("network", "drops"), ("temperature", "hot")})
        self.assertEqual([f["level"] for f in found], sorted((f["level"] for f in found), key=lambda x: -sa.RANK[x]))

    def test_a_part_that_cannot_be_read_does_not_hide_the_others(self):
        found = agent().judge({**FINE, "cpu": {"error": "OSError: x"}, "disk": {"path": "/", "percent": 99.0, "free_gb": 0}})
        self.assertEqual([(f["level"], f["part"]) for f in found], [("ERROR", "cpu"), ("CRITICAL", "disk")])

    def test_network_errors_are_counted_since_the_last_look(self):
        net = namedtuple("net", "errin errout dropin dropout")
        a = agent(network_check_enabled=False)
        with mock.patch.object(sa.psutil, "net_io_counters", side_effect=[net(5000, 0, 0, 0), net(5003, 0, 0, 0)]):
            self.assertEqual([a._network()["errors"], a._network()["errors"]], [0, 3])


class Repairing(unittest.TestCase):
    EVERY = [{"level": "CRITICAL", "part": p, "kind": k, "text": ""} for p, k in (("cpu", "high"), ("memory", "high"), ("processes", "zombies"), ("disk", "full"), ("network", "unreachable"))]
    ON = {f"self_heal_{x}_enabled": True for x in ("cpu", "memory", "processes", "disk", "network")}

    def test_nothing_is_repaired_while_it_is_off(self):
        self.assertEqual(agent(**self.ON).heal(self.EVERY), [])

    def test_a_dry_run_changes_nothing(self):
        a = agent(**self.ON, self_healing_enabled=True)
        with mock.patch.object(a, "run", side_effect=AssertionError("ran a command")), mock.patch.object(sa.os, "kill", side_effect=AssertionError("sent a signal")), \
                mock.patch.object(sa.os, "unlink", side_effect=AssertionError("deleted a file")), mock.patch.object(sa.psutil.Process, "terminate", side_effect=AssertionError("stopped a process")):
            done = a.heal(self.EVERY)
        self.assertEqual([d["repair"] for d in done], ["cpu", "memory", "processes", "disk", "network"])
        self.assertTrue(all(d["dry_run"] and "failed" not in d["result"] for d in done), done)
        self.assertEqual(a.heal(self.EVERY), [])            # and not again within the cooldown

    def test_only_old_files_of_this_user_in_allowed_folders_are_deleted(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as top, tempfile.TemporaryDirectory(dir=str(Path.home())) as home:
            def make(folder, name, days):
                p = Path(folder, name)
                p.parent.mkdir(exist_ok=True)
                p.write_text("x")
                os.utime(p, (time.time() - days * 86400,) * 2)
                return p
            old, new, safe = make(top, "sub/old", 30), make(top, "new", 0), make(home, "old", 30)
            Path(top, "link").symlink_to(home)
            later = time.time() + 20 * 86400        # a file's change time cannot be set back, so the clock goes forward
            with mock.patch.object(sa.time, "time", return_value=later):
                os.utime(new, (later, later))
                self.assertIn("would delete 1 files", agent().clean(top, 7, True, lambda n: True))
                self.assertTrue(old.exists())
                self.assertIn("deleted 1 files", agent().clean(top, 7, False, lambda n: True))
                self.assertIn("refused", agent().clean(home, 7, False, lambda n: True))
                self.assertIn("refused", agent().clean(str(Path(top, "link")), 7, False, lambda n: True))
                self.assertIn("refused", agent().clean("/tmpfoo", 7, False, lambda n: True))
            self.assertEqual((old.exists(), new.exists(), safe.exists()), (False, True, True))

    def test_a_log_in_use_is_never_taken_for_an_old_one(self):
        self.assertTrue(all(sa.ROTATED.search(n) for n in ("a.log.1", "syslog.2.gz", "x.old", "messages-20260101")))
        self.assertFalse(any(sa.ROTATED.search(n) for n in ("system_agent.log", "syslog", "python3", "app.json")))

    def test_which_processes_may_be_stopped(self):
        a = agent()
        p = subprocess.Popen(["sleep", "60"])
        try:
            proc, born = sa.psutil.Process(p.pid), time.time() - 9999
            uid = mock.patch.object(sa.psutil.Process, "uids", return_value=namedtuple("u", "real effective")(1000, 1000))
            with uid:
                self.assertTrue(a.may_stop(proc, {"name": "burn", "create_time": born}))
                for name in ("python3.12", "Systemd", "dbus-daemon", "sshd", "", None):
                    self.assertFalse(a.may_stop(proc, {"name": name, "create_time": born}), name)
                self.assertFalse(a.may_stop(proc, {"name": "burn", "create_time": time.time()}))
                self.assertFalse(a.may_stop(sa.psutil.Process(), {"name": "burn", "create_time": born}))
                self.assertFalse(a.may_stop(sa.psutil.Process(os.getppid()), {"name": "burn", "create_time": born}))
            with mock.patch.object(sa.psutil.Process, "uids", return_value=namedtuple("u", "real effective")(0, 0)):
                self.assertFalse(a.may_stop(proc, {"name": "burn", "create_time": born}))
        finally:
            p.kill()
            p.wait()

    def test_the_busiest_process_is_asked_to_finish(self):
        p = subprocess.Popen(["sh", "-c", "while :; do :; done"])
        try:
            a = agent(self_heal_cpu_threshold=20.0)
            with mock.patch.object(a, "may_stop", side_effect=lambda proc, info: proc.pid == p.pid):
                self.assertIn(f"would stop sh ({p.pid})", a.heal_cpu(True)["result"])
                self.assertIsNone(p.poll())
                self.assertIn(f"asked to stop sh ({p.pid})", a.heal_cpu(False)["result"])
            self.assertEqual(p.wait(5), -signal.SIGTERM)
        finally:
            p.kill()
            p.wait()


class Telling(unittest.TestCase):
    ONE = [{"level": "CRITICAL", "part": "disk", "kind": "full", "text": "disk / at 99%"}]

    def test_one_alert_per_cooldown(self):
        a = agent(email_alerts_enabled=True, email_recipient="me@localhost")
        with mock.patch.object(sa.smtplib, "SMTP") as smtp:
            a.mail(self.ONE, [])
            a.mail(self.ONE, [])
        sent = smtp.return_value.__enter__.return_value.send_message
        self.assertEqual(sent.call_count, 1)
        self.assertIn("disk / at 99%", sent.call_args[0][0].get_content())

    def test_the_model_is_asked_only_when_something_is_wrong(self):
        a = agent(ollama_enabled=True, ollama_model="m")
        with mock.patch.object(sa.urllib.request, "urlopen") as web:
            web.return_value.__enter__.return_value.read.return_value = b'{"message": {"content": " Check the logs. "}}'
            self.assertIsNone(a.ask_model(FINE, []))
            self.assertEqual(a.ask_model(FINE, self.ONE), "Check the logs.")
            self.assertEqual(web.call_count, 1)
            self.assertNotIn(b'"host"', web.call_args[0][0].data)

    def test_no_answer_from_the_model_is_not_a_failure(self):
        with mock.patch.object(sa.urllib.request, "urlopen", side_effect=OSError("refused")):
            self.assertIsNone(agent(ollama_enabled=True, ollama_model="m").ask_model(FINE, self.ONE))


class Programs(unittest.TestCase):
    def test_one_look_at_this_computer(self):
        conf = config({"network_check_enabled": False})
        r = subprocess.run([sys.executable, ROOT / "systemagent/systemagent.py", "--once", "--json", "--config", conf], capture_output=True, text=True, timeout=60)
        out = json.loads(r.stdout)
        self.assertEqual(r.returncode, sa.RANK[out["status"]])
        self.assertNotIn("ERROR", [p["level"] for p in out["problems"]], out["problems"])
        self.assertEqual(out["repairs"], [])
        r = subprocess.run([sys.executable, ROOT / "systemagent/systemagent.py", "--once", "--config", conf], capture_output=True, text=True, timeout=60)
        self.assertIn("processor", r.stdout)

    def test_it_stops_when_asked(self):
        p = subprocess.Popen([sys.executable, ROOT / "systemagent/systemagent.py", "--config", config({"network_check_enabled": False})], stderr=subprocess.PIPE, text=True)
        time.sleep(3)
        p.terminate()
        err = p.communicate(timeout=10)[1]
        self.assertEqual(p.returncode, 0)
        self.assertIn("repairs: off", err)
        self.assertIn("stopped", err)

    def shell(self, text):
        return subprocess.run(["bash", ROOT / "systemagent/systemagent.sh", "--once", "--config", config(text)], capture_output=True, text=True, timeout=60)

    def test_the_shell_version_reads_its_settings(self):
        calm = "CPU_ALERT_THRESHOLD=100\nMEM_ALERT_THRESHOLD=100\nDISK_ALERT_THRESHOLD=100\nNETWORK_CHECK_ENABLED=false\n"
        r = self.shell("# a comment\n; another\n" + calm + "PATH=/nowhere\nALERT_COOLDOWN=$(touch /tmp/never)\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("unknown setting 'PATH'", r.stderr)
        self.assertRegex(r.stderr, r"processor \d+%")
        self.assertRegex(r.stderr, r"memory \d+%")
        self.assertIn("ALERT_COOLDOWN should be a whole number", r.stderr)
        r = self.shell(calm + 'DISK_ALERT_THRESHOLD = 0\nPORT_TO_CHECK="1"')
        self.assertEqual(r.returncode, 1)
        self.assertIn("above 0%", r.stderr)
        self.assertIn("nothing is listening on port 1", r.stderr)

    def test_the_versions_agree(self):
        self.assertIn(f'VERSION="{sa.VERSION}"', (ROOT / "systemagent/systemagent.sh").read_text())
        self.assertEqual((ROOT / "CHANGELOG.md").read_text().split("## ")[1].split()[0], sa.VERSION)

    def test_every_setting_is_documented(self):
        text = (ROOT / "docs/CONFIGURATION.md").read_text()
        self.assertEqual([k for k in sa.SETTINGS if f"`{k}`" not in text], [])


if __name__ == "__main__":
    unittest.main()

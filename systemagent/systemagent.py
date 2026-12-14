#!/usr/bin/env python3
"""system.agent: watch a Linux computer, say what is wrong, and repair a few things if you allow it.

    python3 systemagent.py --once          check once, print a report, and exit
    python3 systemagent.py                 keep watching
    python3 systemagent.py --print-config  show every setting in force

It only reports until self_healing_enabled is true, and even then only describes what it would do until self_heal_dry_run is false.
Needs psutil. See docs/ for the settings, the safety rules and how to keep it running.
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import pwd
import re
import shutil
import signal
import smtplib
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import psutil

VERSION = "0.0.3"
CONFIG_PLACES = (Path("/opt/aion/system_agent/config.json"), Path(__file__).resolve().with_name("config.json"))
GB = 1024 ** 3

# setting: (default, smallest, largest). The type is the default's; a list holds text.
SETTINGS = {
    "monitor_interval": (60, 10, 86400),
    "log_level": ("INFO", None, None),
    "log_file": ("", None, None),
    "cpu_threshold": (85.0, 1, 100),
    "memory_threshold": (90.0, 1, 100),
    "disk_threshold": (85.0, 1, 100),
    "disk_path": ("/", None, None),
    "swap_threshold": (75.0, 1, 100),
    "zombie_threshold": (10, 0, None),
    "temp_alert_threshold": (80.0, 1, 200),
    "network_check_enabled": (True, None, None),
    "network_connectivity_host": ("1.1.1.1", None, None),
    "network_connectivity_port": (53, 1, 65535),
    "network_connectivity_timeout": (3, 1, 60),
    "mandb_enabled": (False, None, None),
    "cpu_permit_man_update": (50.0, 0, 100),
    "mandb_min_interval_hours": (6, 1, None),
    "email_alerts_enabled": (False, None, None),
    "email_recipient": ("", None, None),
    "email_sender": ("system-agent@localhost", None, None),
    "smtp_host": ("localhost", None, None),
    "smtp_port": (25, 1, 65535),
    "alert_cooldown_minutes": (60, 0, None),
    "ollama_enabled": (False, None, None),
    "ollama_host": ("http://127.0.0.1:11434", None, None),
    "ollama_model": ("", None, None),
    "ollama_allow_remote": (False, None, None),
    "ollama_timeout_seconds": (180, 5, 3600),
    "ollama_cooldown_minutes": (60, 0, None),
    "self_healing_enabled": (False, None, None),
    "self_heal_dry_run": (True, None, None),
    "self_heal_cooldown_minutes": (30, 0, None),
    "self_heal_cpu_enabled": (False, None, None),
    "self_heal_cpu_threshold": (95.0, 50, 100),
    "self_heal_cpu_kill_limit": (1, 0, 10),
    "self_heal_cpu_min_age_seconds": (600, 60, None),
    "self_heal_cpu_exclude_procs": (["systemd", "init", "sshd", "login", "agetty", "dbus", "rsyslogd", "containerd", "dockerd", "kubelet", "supervisord",
                                     "python", "ollama", "bash", "sh", "zsh", "tmux", "screen", "Xorg", "Xwayland", "gnome", "kwin", "plasma", "postgres", "mysqld"], None, None),
    "self_heal_memory_enabled": (False, None, None),
    "self_heal_processes_enabled": (True, None, None),
    "self_heal_disk_enabled": (True, None, None),
    "self_heal_disk_log_path": ("/var/log/aion", None, None),
    "self_heal_disk_log_max_age_days": (30, 1, None),
    "self_heal_disk_tmp_path": ("/tmp", None, None),
    "self_heal_disk_tmp_max_age_days": (7, 1, None),
    "self_heal_network_enabled": (False, None, None),
    "self_heal_network_service_names": (["NetworkManager", "systemd-networkd", "networking"], None, None),
}
RANK = {"NOMINAL": 0, "WARNING": 1, "CRITICAL": 2, "ERROR": 3}
CLEANABLE = ("/tmp", "/var/tmp", "/var/log")            # disk repair works in these folders and nowhere else
ROTATED = re.compile(r"\.(gz|bz2|xz|zst|old|\d+)$|-\d{8}$")       # a log that has been put away, never one in use


# ── settings ──
def read_config(path: Path | None) -> tuple[dict, list[str]]:
    """The settings in force, and what was wrong with the file. A bad value gives way to the default."""
    conf, notes = {k: v[0] for k, v in SETTINGS.items()}, []
    path = path or next((p for p in CONFIG_PLACES if p.is_file()), None)
    if not path:
        return conf, ["no config file: using the defaults"]
    given = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(given, dict):
        raise ValueError(f"{path}: expected an object of settings")
    for key, value in given.items():
        if key not in SETTINGS:
            notes.append(f"unknown setting {key!r}, ignored")
            continue
        default, low, high = SETTINGS[key]
        if isinstance(default, float) and type(value) is int:
            value = float(value)
        why = None
        if type(value) is not type(default):            # so that true is not taken for 1
            why = f"should be {type(default).__name__}"
        elif isinstance(value, list) and not all(isinstance(x, str) for x in value):
            why = "should hold text only"
        elif low is not None and value < low or high is not None and value > high:
            why = f"should be {low} or more" if high is None else f"should be {low} to {high}"
        elif key == "log_level" and value.upper() not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            why = "should be DEBUG, INFO, WARNING or ERROR"
        if why:
            notes.append(f"{key} {why}; using {default!r}")
        else:
            conf[key] = value
    if conf["email_alerts_enabled"] and not conf["email_recipient"]:
        notes.append("email alerts need email_recipient; alerts are off")
        conf["email_alerts_enabled"] = False
    if conf["ollama_enabled"]:
        host = urllib.parse.urlparse(conf["ollama_host"])
        if not conf["ollama_model"]:
            notes.append("ollama_enabled needs ollama_model; the model is off")
            conf["ollama_enabled"] = False
        elif host.scheme not in ("http", "https") or host.hostname not in ("127.0.0.1", "localhost", "::1") and not conf["ollama_allow_remote"]:
            notes.append("ollama_host is not this computer; set ollama_allow_remote to send the report there. The model is off")
            conf["ollama_enabled"] = False
    return conf, notes


def make_log(conf: dict) -> logging.Logger:
    log = logging.getLogger("system.agent")
    log.handlers.clear()
    log.propagate = False
    log.setLevel(conf["log_level"].upper())
    form = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    trouble = None
    if conf["log_file"]:
        try:
            Path(conf["log_file"]).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.handlers.RotatingFileHandler(conf["log_file"], maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"))
        except OSError as e:
            trouble = e
    for h in handlers:
        h.setFormatter(form)
        log.addHandler(h)
    if trouble:
        log.warning("no log file: %s", trouble)
    return log


class Agent:
    def __init__(self, conf: dict, log: logging.Logger):
        self.conf, self.log = conf, log
        self.stop = threading.Event()
        self.net_before = None
        self.last: dict[str, float] = {}        # when each alert, repair and model call last happened

    def due(self, what: str, minutes: float) -> bool:
        """True at most once in that many minutes."""
        now = time.monotonic()
        if what in self.last and now - self.last[what] < minutes * 60:
            return False
        self.last[what] = now
        return True

    # ── look ──
    def look(self) -> dict:
        """What the computer says about itself. A part that cannot be read holds an error, and the rest still count."""
        state: dict = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "host": socket.gethostname(), "agent": VERSION}
        for name, read in {"cpu": self._cpu, "memory": self._memory, "disk": self._disk, "processes": self._processes,
                           "network": self._network, "temperature": self._temperature}.items():
            try:
                state[name] = read()
            except Exception as e:  # noqa: BLE001
                state[name] = {"error": f"{type(e).__name__}: {e}"}
        state["uptime_hours"] = round((time.time() - psutil.boot_time()) / 3600, 1)
        return state

    def _cpu(self) -> dict:
        return {"percent": psutil.cpu_percent(interval=1), "cores": psutil.cpu_count() or 1, "load": [round(x, 2) for x in os.getloadavg()]}

    def _memory(self) -> dict:
        m, s = psutil.virtual_memory(), psutil.swap_memory()
        return {"percent": m.percent, "total_gb": round(m.total / GB, 1), "available_gb": round(m.available / GB, 1), "swap_percent": s.percent}

    def _disk(self) -> dict:
        d = psutil.disk_usage(self.conf["disk_path"])
        return {"path": self.conf["disk_path"], "percent": d.percent, "free_gb": round(d.free / GB, 1), "total_gb": round(d.total / GB, 1)}

    def _processes(self) -> dict:
        zombies = []
        n = 0
        for p in psutil.process_iter(["pid", "ppid", "status"]):
            n += 1
            if p.info["status"] == psutil.STATUS_ZOMBIE:
                zombies.append(p.info["ppid"])
        return {"total": n, "zombies": len(zombies), "zombie_parents": sorted(set(zombies))[:20]}

    def _network(self) -> dict:
        now, before = psutil.net_io_counters(), self.net_before
        self.net_before = now
        out: dict = {"errors": 0, "drops": 0}         # since the last look; the counters themselves run from the start of the computer
        if before:
            out = {"errors": now.errin + now.errout - before.errin - before.errout, "drops": now.dropin + now.dropout - before.dropin - before.dropout}
        if self.conf["network_check_enabled"]:
            where = (self.conf["network_connectivity_host"], self.conf["network_connectivity_port"])
            try:
                socket.create_connection(where, timeout=self.conf["network_connectivity_timeout"]).close()
                out["reachable"] = True
            except OSError as e:
                out.update(reachable=False, why=f"{where[0]} port {where[1]}: {e}")
        return out

    def _temperature(self) -> dict:
        read = getattr(psutil, "sensors_temperatures", dict)()      # many virtual machines have none, which is not a fault
        return {f"{name} {t.label or n}": t.current for name, all_ in read.items() for n, t in enumerate(all_) if t.current is not None}

    # ── judge ──
    def judge(self, state: dict) -> list[dict]:
        """What is wrong, worst first."""
        c, found = self.conf, []

        def say(level: str, part: str, kind: str, text: str):
            found.append({"level": level, "part": part, "kind": kind, "text": text})
        for part in ("cpu", "memory", "disk", "processes", "network", "temperature"):
            if "error" in state[part] and isinstance(state[part]["error"], str):
                say("ERROR", part, "unreadable", f"{part} could not be read: {state[part]['error']}")
        ok = lambda part: not isinstance(state[part].get("error"), str)  # noqa: E731
        if ok("cpu"):
            cpu = state["cpu"]
            if cpu["percent"] > c["cpu_threshold"]:
                say("CRITICAL", "cpu", "high", f"processor at {cpu['percent']:.0f}%, above {c['cpu_threshold']:.0f}%")
            if cpu["load"][0] > cpu["cores"] * 1.5:
                say("WARNING", "cpu", "load", f"load {cpu['load'][0]} on {cpu['cores']} cores")
        if ok("memory"):
            m = state["memory"]
            if m["percent"] > c["memory_threshold"]:
                say("CRITICAL", "memory", "high", f"memory at {m['percent']:.0f}%, {m['available_gb']} GB available")
            if m["swap_percent"] > c["swap_threshold"]:
                say("WARNING", "memory", "swap", f"swap at {m['swap_percent']:.0f}%")
        if ok("disk") and state["disk"]["percent"] > c["disk_threshold"]:
            say("CRITICAL", "disk", "full", f"disk {state['disk']['path']} at {state['disk']['percent']:.0f}%, {state['disk']['free_gb']} GB free")
        if ok("processes") and state["processes"]["zombies"] > c["zombie_threshold"]:
            say("WARNING", "processes", "zombies", f"{state['processes']['zombies']} finished processes not collected by their parents {state['processes']['zombie_parents']}")
        if ok("network"):
            net = state["network"]
            if net.get("reachable") is False:
                say("CRITICAL", "network", "unreachable", f"no connection to {net['why']}")
            if net.get("errors", 0) > 100:
                say("WARNING", "network", "errors", f"{net['errors']} network errors since the last look")
            if net.get("drops", 0) > 1000:
                say("WARNING", "network", "drops", f"{net['drops']} packets dropped since the last look")
        if ok("temperature"):
            hot = {k: v for k, v in state["temperature"].items() if v > c["temp_alert_threshold"]}
            if hot:
                say("CRITICAL", "temperature", "hot", "above %.0f °C: %s" % (c["temp_alert_threshold"], ", ".join(f"{k} {v:.0f} °C" for k, v in hot.items())))
        return sorted(found, key=lambda f: -RANK[f["level"]])

    # ── repair ──
    def heal(self, found: list[dict]) -> list[dict]:
        """Try the repairs that are switched on, each at most once per cooldown. In a dry run, only say what would be done."""
        c = self.conf
        if not c["self_healing_enabled"]:
            return []
        wrong = {(f["part"], f["kind"]) for f in found}
        plan = [("cpu", ("cpu", "high"), c["self_heal_cpu_enabled"], self.heal_cpu), ("memory", ("memory", "high"), c["self_heal_memory_enabled"], self.heal_memory),
                ("processes", ("processes", "zombies"), c["self_heal_processes_enabled"], self.heal_processes), ("disk", ("disk", "full"), c["self_heal_disk_enabled"], self.heal_disk),
                ("network", ("network", "unreachable"), c["self_heal_network_enabled"], self.heal_network)]
        done = []
        for name, cause, on, repair in plan:
            if on and cause in wrong and self.due(f"heal {name}", c["self_heal_cooldown_minutes"]):
                try:
                    r = {"repair": name, "dry_run": c["self_heal_dry_run"], **repair(c["self_heal_dry_run"])}
                except Exception as e:  # noqa: BLE001
                    r = {"repair": name, "dry_run": c["self_heal_dry_run"], "result": f"failed: {type(e).__name__}: {e}"}
                self.log.warning("repair %s", json.dumps(r, ensure_ascii=False))
                done.append(r)
        return done

    def run(self, *cmd: str, timeout: int = 60) -> str:
        """Run one command, through sudo when not root. sudo never asks for a password: it fails if the rule is missing."""
        cmd = cmd if os.geteuid() == 0 else ("sudo", "-n", *cmd)
        if not shutil.which(cmd[0]):
            return f"failed: {cmd[0]} is not installed"
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            return f"failed: no answer in {timeout} seconds"
        return "done" if r.returncode == 0 else f"failed: {(r.stderr or r.stdout).strip()[:300]}"

    def may_stop(self, p: psutil.Process, info: dict) -> bool:
        """Never root's, the system's, a listed name, a young process, this agent or anything above it."""
        name = (info["name"] or "").lower()
        mine = {os.getpid(), *(a.pid for a in psutil.Process().parents())}
        try:
            system = p.uids().effective < 1000
        except psutil.Error:
            return False
        return (bool(name) and p.pid > 2 and p.pid not in mine and not system and time.time() - info["create_time"] >= self.conf["self_heal_cpu_min_age_seconds"]
                and not any(name.startswith(x.lower()) for x in self.conf["self_heal_cpu_exclude_procs"]))

    def heal_cpu(self, dry: bool) -> dict:
        """Ask the busiest process to finish, if one process alone is above the threshold of a core. Polite (SIGTERM) and never forced."""
        procs = list(psutil.process_iter(["name", "create_time"]))
        for p in procs:         # the first reading of a process is always 0
            try:
                p.cpu_percent()
            except psutil.Error:
                pass
        self.stop.wait(1)
        busy = []
        for p in procs:
            try:
                use = p.cpu_percent()
                if use >= self.conf["self_heal_cpu_threshold"] and self.may_stop(p, p.info):
                    busy.append((use, p))
            except psutil.Error:
                continue
        busy.sort(key=lambda x: -x[0])
        out = []
        for use, p in busy[:self.conf["self_heal_cpu_kill_limit"]]:
            what = f"{p.info['name']} ({p.pid}), {use:.0f}% of a core"
            try:
                if not dry:
                    p.terminate()       # psutil checks that the number still belongs to the same process
                out.append(what)
            except psutil.Error as e:
                out.append(f"{what}: {type(e).__name__}")
        return {"result": ("would stop " if dry else "asked to stop ") + "; ".join(out) if out else "nothing that may be stopped"}

    def heal_memory(self, dry: bool) -> dict:
        """Drop the kernel's file cache. It makes a low reading better and rarely frees memory a program needs, so it is off by default."""
        return {"result": "would run: sysctl vm.drop_caches=1" if dry else self.run("sysctl", "-q", "vm.drop_caches=1")}

    def heal_processes(self, dry: bool) -> dict:
        """A finished process stays until its parent collects it. Remind the parents that belong to this user."""
        told = []
        for p in psutil.process_iter(["status", "ppid"]):
            if p.info["status"] == psutil.STATUS_ZOMBIE and p.info["ppid"] not in (0, 1, os.getpid(), *told):
                try:
                    if psutil.Process(p.info["ppid"]).uids().real == os.getuid():
                        if not dry:
                            os.kill(p.info["ppid"], signal.SIGCHLD)
                        told.append(p.info["ppid"])
                except (psutil.Error, OSError):
                    continue
        return {"result": f"{'would remind' if dry else 'reminded'} parents {told}" if told else "the parents belong to other users: restart those programs"}

    def heal_disk(self, dry: bool) -> dict:
        c = self.conf
        logs = self.clean(c["self_heal_disk_log_path"], c["self_heal_disk_log_max_age_days"], dry, lambda n: bool(ROTATED.search(n)))
        temp = self.clean(c["self_heal_disk_tmp_path"], c["self_heal_disk_tmp_max_age_days"], dry, lambda n: True)
        return {"result": f"old logs: {logs}; temporary files: {temp}"}

    def clean(self, folder: str, days: int, dry: bool, wanted) -> str:
        """Delete this user's own old files below one folder. Only in CLEANABLE, never through a link, never on another disk."""
        root = os.path.realpath(folder)
        if not any(root == os.path.realpath(x) or root.startswith(os.path.realpath(x) + "/") for x in CLEANABLE):
            return f"{folder} refused, only {', '.join(CLEANABLE)} may be cleaned"
        if not os.path.isdir(root):
            return f"{folder} does not exist"
        old, n, size, disk = time.time() - days * 86400, 0, 0, os.stat(root).st_dev
        for _, dirs, files, fd in os.fwalk(root, follow_symlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(("systemd-private-", "snap-private-", ".X11", ".ICE"))]
            if os.fstat(fd).st_dev != disk:
                dirs[:] = []
                continue
            for name in files:
                try:
                    s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and max(s.st_mtime, s.st_atime, s.st_ctime) < old and wanted(name):
                        if not dry:
                            os.unlink(name, dir_fd=fd)
                        n, size = n + 1, size + s.st_size
                except OSError:
                    continue
        return f"{'would delete' if dry else 'deleted'} {n} files, {size / 1e6:.1f} MB, from {folder}"

    def heal_network(self, dry: bool) -> dict:
        for name in self.conf["self_heal_network_service_names"]:
            if not re.fullmatch(r"[\w@.-]+", name) or name.startswith("-"):
                continue
            if subprocess.run(["systemctl", "is-active", "--quiet", name], check=False).returncode == 0:      # restart the one in use, not the first in the list
                return {"result": f"would restart {name}" if dry else f"restart {name}: {self.run('systemctl', 'restart', name)}"}
        return {"result": "none of the listed network services is running"}

    # ── tell ──
    def mail(self, found: list[dict], done: list[dict]) -> None:
        c = self.conf
        if not c["email_alerts_enabled"] or not found or not self.due("mail " + ",".join(sorted({f"{f['part']}:{f['kind']}" for f in found})), c["alert_cooldown_minutes"]):
            return
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = f"[system.agent] {socket.gethostname()}: {found[0]['level']}, {found[0]['part']}", c["email_sender"], c["email_recipient"]
        m.set_content("\n".join([f"{f['level']}: {f['text']}" for f in found] + [f"Repair of {d['repair']}: {d['result']}" for d in done]))
        try:
            with smtplib.SMTP(c["smtp_host"], c["smtp_port"], timeout=10) as s:
                s.send_message(m)
            self.log.info("alert sent")
        except (OSError, smtplib.SMTPException) as e:
            self.log.error("the alert could not be sent: %s", e)

    def ask_model(self, state: dict, found: list[dict]) -> str | None:
        """What a local model makes of it. Its words are printed and logged, and never acted on."""
        c = self.conf
        if not c["ollama_enabled"] or not found or not self.due("model", c["ollama_cooldown_minutes"]):
            return None
        body = {"model": c["ollama_model"], "stream": False, "messages": [{"role": "user", "content":
                "A Linux computer reports these problems. In at most 150 words, give the likely causes and what a person should check first. Do not invent measurements.\n"
                + json.dumps({"problems": [f["text"] for f in found], "readings": {k: v for k, v in state.items() if k not in ("host",)}}, ensure_ascii=False)}]}
        try:
            with urllib.request.urlopen(urllib.request.Request(c["ollama_host"].rstrip("/") + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}),
                                        timeout=c["ollama_timeout_seconds"]) as r:
                return json.load(r)["message"]["content"].strip() or None
        except urllib.error.HTTPError as e:
            self.log.error("Ollama answered %s%s", e.code, f". Get the model first: ollama pull {c['ollama_model']}" if e.code == 404 else "")
        except (OSError, ValueError, KeyError) as e:
            self.log.error("Ollama did not answer: %s", e)
        return None

    def maintain(self, state: dict) -> None:
        c = self.conf
        if c["mandb_enabled"] and state["cpu"].get("percent", 100) < c["cpu_permit_man_update"] and self.due("mandb", c["mandb_min_interval_hours"] * 60):
            self.log.info("mandb: %s", self.run("mandb", "-q", timeout=600))

    # ── run ──
    def cycle(self) -> dict:
        state = self.look()
        found = self.judge(state)
        for f in found:
            self.log.log(logging.ERROR if RANK[f["level"]] > 1 else logging.WARNING, "%s: %s", f["part"], f["text"])
        done = self.heal(found)
        self.mail(found, done)
        advice = self.ask_model(state, found)
        if advice:
            self.log.info("the model's opinion, not checked: %s", advice)
        self.maintain(state)
        return {"status": found[0]["level"] if found else "NOMINAL", "problems": found, "repairs": done, "model_opinion": advice, "readings": state}

    def watch(self) -> None:
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: self.stop.set())
        healing = "off" if not self.conf["self_healing_enabled"] else "dry run" if self.conf["self_heal_dry_run"] else "on"
        self.log.info("system.agent %s watching every %s seconds as %s; repairs: %s", VERSION, self.conf["monitor_interval"], pwd.getpwuid(os.geteuid()).pw_name, healing)
        while not self.stop.is_set():
            began = time.monotonic()
            try:
                self.log.info("status %s", self.cycle()["status"])
            except Exception:  # noqa: BLE001
                self.log.exception("this look failed; trying again at the next one")
            self.stop.wait(max(1, self.conf["monitor_interval"] - (time.monotonic() - began)))
        self.log.info("stopped")


def report(r: dict) -> str:
    s = r["readings"]
    get = lambda part, text: text if "error" not in s[part] or not isinstance(s[part]["error"], str) else "could not be read"  # noqa: E731
    lines = [f"{r['status']}  {s['host']}, {s['time']}", ""]
    lines += [f"  {f['level']:<9}{f['text']}" for f in r["problems"]] + ([""] if r["problems"] else [])
    lines += [f"  repair    {d['repair']}{' (dry run)' if d['dry_run'] else ''}: {d['result']}" for d in r["repairs"]] + ([""] if r["repairs"] else [])
    lines += ["  processor " + get("cpu", "{percent:.0f}% of {cores} cores, load {load[0]}".format(**{"percent": 0, "cores": 0, "load": [0], **s["cpu"]})),
              "  memory    " + get("memory", "{percent:.0f}%, {available_gb} GB available, swap {swap_percent:.0f}%".format(**{"percent": 0, "available_gb": 0, "swap_percent": 0, **s["memory"]})),
              "  disk      " + get("disk", "{path} {percent:.0f}%, {free_gb} GB free".format(**{"path": "", "percent": 0, "free_gb": 0, **s["disk"]})),
              "  processes " + get("processes", "{total}, {zombies} zombies".format(**{"total": 0, "zombies": 0, **s["processes"]})),
              "  network   " + get("network", {True: "reachable", False: "not reachable"}.get(s["network"].get("reachable"), "not checked"))]
    if r["model_opinion"]:
        lines += ["", "The model's opinion, not checked:", r["model_opinion"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="systemagent.py", description="Watch this computer, report problems, and repair a few if allowed.")
    ap.add_argument("--config", type=Path, help="settings file; by default /opt/aion/system_agent/config.json, then config.json beside this script")
    ap.add_argument("--once", action="store_true", help="check once and exit: 0 nominal, 1 warning, 2 critical, 3 something could not be read")
    ap.add_argument("--json", action="store_true", help="with --once, print JSON")
    ap.add_argument("--print-config", action="store_true", help="print the settings in force and exit")
    ap.add_argument("--version", action="version", version=f"system.agent {VERSION}")
    a = ap.parse_args(argv)
    try:
        conf, notes = read_config(a.config)
    except (OSError, ValueError) as e:
        print(f"The settings could not be read: {e}", file=sys.stderr)
        return 3
    log = make_log(conf)
    for n in notes:
        log.warning("settings: %s", n)
    if a.print_config:
        print(json.dumps(conf, indent=4))
        return 0
    agent = Agent(conf, log)
    if not a.once:
        agent.watch()
        return 0
    if not a.json:
        log.setLevel(logging.CRITICAL)          # the report says it all
    r = agent.cycle()
    print(json.dumps(r, indent=2, ensure_ascii=False) if a.json else report(r))
    return RANK[r["status"]]


if __name__ == "__main__":
    sys.exit(main())

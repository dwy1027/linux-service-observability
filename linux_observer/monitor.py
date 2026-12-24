"""Linux host sampling, HTTP health probes and incident lifecycle."""
import datetime as dt
import json
import logging
import re
import shutil
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LOG = logging.getLogger(__name__)


def utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def cpu_counters(proc=Path("/proc")):
    with (proc / "stat").open() as f:
        fields = f.readline().split()
    if fields[0] != "cpu" or len(fields) < 5:
        raise ValueError("Invalid /proc/stat")
    values = list(map(int, fields[1:9]))  # guest times are already included
    return sum(values), sum(values[3:5])


def cpu_percent(before, after):
    total = after[0] - before[0]
    idle = after[1] - before[1]
    if total <= 0 or idle < 0 or idle > total:
        return None
    return round(100 * (total - idle) / total, 2)


def memory_percent(proc=Path("/proc")):
    values = {}
    for line in (proc / "meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        values[key] = int(value.split()[0])
    total = values["MemTotal"]
    available = values["MemAvailable"]
    if total <= 0 or not 0 <= available <= total:
        raise ValueError("Invalid memory counters")
    return round(100 * (total - available) / total, 2)


class HostSampler:
    def __init__(self, path="/", proc=Path("/proc")):
        self.path, self.proc, self.previous = path, proc, None

    def sample(self):
        errors = {}
        values = {}
        def read(name, fn):
            try:
                values[name] = fn()
            except (OSError, ValueError, KeyError, IndexError) as e:
                errors[name] = str(e)
                values[name] = None

        def cpu():
            current = cpu_counters(self.proc)
            result = None if self.previous is None else cpu_percent(self.previous, current)
            self.previous = current
            return result
        read("cpu_percent", cpu)
        read("memory_percent", lambda: memory_percent(self.proc))
        def disk():
            usage = shutil.disk_usage(self.path)
            return round(100 * usage.used / usage.total, 2)
        read("disk_percent", disk)
        return values, errors


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check_http(url, timeout):
    start = time.monotonic()
    status, error = None, None
    try:
        # Local monitoring must not accidentally use workstation proxies.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(url, timeout=timeout) as response:
            status = response.status
    except urllib.error.HTTPError as e:
        status = e.code
        e.close()
        error = f"HTTP {status}"
    except (OSError, ValueError, urllib.error.URLError) as e:
        error = str(e)
    latency = round((time.monotonic() - start) * 1000, 2)
    return {"ok": status is not None and 200 <= status < 300,
            "status": status, "latency_ms": latency, "error": error}


def load_config(path):
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError("Configuration must be an object")
    def positive(name, default, minimum, maximum):
        v = data.get(name, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not minimum <= v <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}")
        return v
    interval = positive("interval_seconds", 5, 0.1, 3600)
    timeout = positive("timeout_seconds", 2, 0.1, 60)
    failures = positive("consecutive_samples", 2, 1, 100)
    if not isinstance(failures, int):
        raise ValueError("consecutive_samples must be an integer")
    thresholds = data.get("thresholds", {"cpu_percent": 85, "memory_percent": 90, "disk_percent": 90})
    if not isinstance(thresholds, dict) or set(thresholds) - {"cpu_percent","memory_percent","disk_percent"}:
        raise ValueError("Invalid threshold names")
    if any(isinstance(v, bool) or not isinstance(v, (int,float)) or not 0 < v <= 100 for v in thresholds.values()):
        raise ValueError("Thresholds must be between 0 and 100")
    services = data.get("services", [])
    if not isinstance(services, list) or len(services) > 20:
        raise ValueError("services must be a list of at most 20")
    names = set()
    for service in services:
        if not isinstance(service, dict):
            raise ValueError("Each service must be an object")
        name, url = service.get("name"), service.get("url")
        if not isinstance(name,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",name) or name in names:
            raise ValueError("Service names must be unique alphanumeric identifiers")
        names.add(name)
        if not isinstance(url,str):
            raise ValueError("Service URL required")
        p = urllib.parse.urlparse(url)
        if p.scheme not in ("http","https") or not p.hostname or p.username or p.password or p.fragment:
            raise ValueError("Services must use HTTP(S) URLs without credentials or fragments")
        _ = p.port
    disk_path = data.get("disk_path", "/")
    if not isinstance(disk_path,str) or not disk_path:
        raise ValueError("disk_path must be nonempty")
    return dict(interval_seconds=interval, timeout_seconds=timeout, consecutive_samples=failures,
                thresholds=thresholds, services=services, disk_path=disk_path)


class IncidentStore:
    """One open incident per rule; durable history survives process restarts."""
    def __init__(self, path):
        self.path = str(path)
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS incidents(
                id INTEGER PRIMARY KEY, rule TEXT NOT NULL, opened_at TEXT NOT NULL,
                resolved_at TEXT, detail TEXT NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS unique_open_rule
                ON incidents(rule) WHERE resolved_at IS NULL;
            """)

    def update(self, rule, failing, detail, now):
        with sqlite3.connect(self.path) as db:
            if failing:
                cursor = db.execute("INSERT OR IGNORE INTO incidents(rule,opened_at,detail) VALUES (?,?,?)",
                                    (rule, now, detail))
                if cursor.rowcount:
                    LOG.warning("Incident opened: %s (%s)", rule, detail)
            else:
                cursor = db.execute("UPDATE incidents SET resolved_at=? WHERE rule=? AND resolved_at IS NULL",
                                    (now, rule))
                if cursor.rowcount:
                    LOG.info("Incident resolved: %s", rule)

    def list(self, limit=100):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT * FROM incidents ORDER BY (resolved_at IS NULL) DESC, id DESC LIMIT ?", (limit,))]

    def active_count(self):
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT COUNT(*) FROM incidents WHERE resolved_at IS NULL").fetchone()[0]


class Debouncer:
    def __init__(self, count):
        self.n = count
        self.streaks = {}

    def observe(self, rule, failing):
        if failing is None:
            self.streaks.pop(rule, None)
            return None
        last, count = self.streaks.get(rule, (None, 0))
        count = min(self.n, count + 1) if last == failing else 1
        self.streaks[rule] = failing, count
        return failing if count >= self.n else None


class Monitor:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.sampler = HostSampler(config["disk_path"])
        self.debouncer = Debouncer(config["consecutive_samples"])
        self.lock = threading.Lock()
        self.latest = None
        self.last_success = None

    def poll(self):
        now = utcnow()
        metrics, errors = self.sampler.sample()
        services = {s["name"]: check_http(s["url"], self.config["timeout_seconds"])
                    for s in self.config["services"]}
        def observe(rule, fails, detail):
            decision = self.debouncer.observe(rule, fails)
            if decision is not None:
                self.store.update(rule, decision, detail, now)
        for key, threshold in self.config["thresholds"].items():
            value = metrics[key]
            observe("host:" + key, None if value is None else value >= threshold,
                    f"{key}={value}% (threshold {threshold}%)")
        for name, result in services.items():
            observe("service:" + name, not result["ok"],
                    result["error"] or f"HTTP {result['status']}")
        snapshot = dict(sampled_at=now, host=metrics, collection_errors=errors, services=services)
        with self.lock:
            self.latest = snapshot
            self.last_success = time.monotonic()
        return snapshot

    def run(self, stop):
        while not stop.is_set():
            try:
                self.poll()
            except Exception:
                LOG.exception("Monitoring poll failed")
            stop.wait(self.config["interval_seconds"])

    def snapshot(self):
        with self.lock:
            return self.latest

    def ready(self):
        # Account for the normal polling interval and the sequential probe budget.
        budget = 2 * self.config["interval_seconds"] + len(self.config["services"]) * self.config["timeout_seconds"] + 1
        with self.lock:
            return self.last_success is not None and time.monotonic() - self.last_success <= budget

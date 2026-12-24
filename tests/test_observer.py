import copy
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from linux_observer.monitor import (Debouncer, HostSampler, IncidentStore, Monitor,
                                    check_http, cpu_counters, cpu_percent, load_config,
                                    memory_percent)
from linux_observer.server import make_handler, prometheus

BASE = {"interval_seconds": 0.1, "timeout_seconds": 0.2, "consecutive_samples": 2,
        "disk_path": "/", "services": [], "thresholds": {}}


class ProbeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 503)
        self.end_headers()
    def log_message(self, *_):
        pass


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def serve(self, handler, port=0):
        server = ThreadingHTTPServer(("127.0.0.1",port), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_linux_counters(self):
        (self.root / "stat").write_text("cpu  10 5 5 80 0 0 0 0 9 2\n")
        self.assertEqual(cpu_counters(self.root), (100,80))
        self.assertEqual(cpu_percent((100,80),(200,140)),40)
        self.assertIsNone(cpu_percent((100,80),(100,80)))
        self.assertIsNone(cpu_percent((100,80),(200,400)))
        (self.root / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 600 kB\n")
        self.assertEqual(memory_percent(self.root),40)
        sampler = HostSampler(self.root,self.root)
        values, errors = sampler.sample()
        self.assertIsNone(values["cpu_percent"])
        self.assertEqual(values["memory_percent"],40)
        self.assertFalse(errors)
        (self.root / "meminfo").unlink()
        values, errors = sampler.sample()
        self.assertIn("memory_percent", errors)
        self.assertIsNone(values["memory_percent"])

    def test_debounce_and_unknown(self):
        d = Debouncer(2)
        self.assertIsNone(d.observe("a",True))
        self.assertIsNone(d.observe("a",None))
        self.assertIsNone(d.observe("a",True))
        self.assertTrue(d.observe("a",True))
        self.assertIsNone(d.observe("a",False))
        self.assertFalse(d.observe("a",False))
        self.assertIsNone(d.observe("b",True))

    def test_config(self):
        p = self.root / "config.json"
        config = copy.deepcopy(BASE)
        config["services"] = [{"name":"api","url":"http://127.0.0.1:8000/health"}]
        p.write_text(json.dumps(config))
        self.assertEqual(load_config(p),config)
        for key, value in [("consecutive_samples",1.5),("interval_seconds",0),
                           ("thresholds",{"cpu_percent":101}),("services",[{"name":"x","url":"file:///etc/passwd"}])]:
            invalid = dict(config, **{key:value})
            p.write_text(json.dumps(invalid))
            with self.subTest(key=key), self.assertRaises(ValueError):
                load_config(p)

    def test_store_deduplicate_resolve_reopen_persist(self):
        p = self.root / "incidents.db"
        s = IncidentStore(p)
        s.update("service:api", True, "refused", "t1")
        s.update("service:api", True, "refused", "t2")
        self.assertEqual(s.active_count(),1)
        s = IncidentStore(p)
        s.update("service:api", False, "ok", "t3")
        self.assertEqual(s.active_count(),0)
        self.assertEqual(s.list()[0]["resolved_at"],"t3")
        s.update("service:api", True, "HTTP 503", "t4")
        self.assertEqual(len(s.list()),2)
        self.assertEqual(s.list()[0]["opened_at"],"t4")

    def test_http_status(self):
        srv = self.serve(ProbeHandler)
        url = f"http://127.0.0.1:{srv.server_port}"
        self.assertTrue(check_http(url+"/health",1)["ok"])
        self.assertEqual(check_http(url+"/unhealthy",1)["status"],503)
        self.assertFalse(check_http(url+"/unhealthy",1)["ok"])

    def test_service_outage_and_recovery(self):
        srv = self.serve(ProbeHandler)
        cfg = dict(BASE, services=[{"name":"api","url":f"http://127.0.0.1:{srv.server_port}/health"}])
        monitor = Monitor(cfg,IncidentStore(self.root/"events.db"))
        self.assertTrue(monitor.poll()["services"]["api"]["ok"])
        self.assertEqual(monitor.store.active_count(),0)
        port = srv.server_port
        srv.shutdown()
        srv.server_close()
        self.assertFalse(monitor.poll()["services"]["api"]["ok"])
        self.assertEqual(monitor.store.active_count(),0)
        monitor.poll()
        self.assertEqual(monitor.store.active_count(),1)
        monitor.poll()
        self.assertEqual(len(monitor.store.list()),1)
        self.serve(ProbeHandler,port)
        self.assertTrue(monitor.poll()["services"]["api"]["ok"])
        monitor.poll()
        self.assertEqual(monitor.store.active_count(),0)
        self.assertIsNotNone(monitor.store.list()[0]["resolved_at"])

    def test_http_api_and_metrics(self):
        monitor = Monitor(BASE, IncidentStore(self.root/"events.db"))
        server = self.serve(make_handler(monitor))
        url = f"http://127.0.0.1:{server.server_port}"
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(url+"/healthz")
        self.assertEqual(err.exception.code,503)
        monitor.poll()
        with urllib.request.urlopen(url+"/healthz") as r:
            self.assertTrue(json.load(r)["ready"])
        with urllib.request.urlopen(url+"/api/status") as r:
            self.assertIn("host",json.load(r))
        with urllib.request.urlopen(url+"/api/incidents") as r:
            self.assertEqual(json.load(r),[])
        with urllib.request.urlopen(url+"/") as r:
            self.assertIn(b"Linux Observer",r.read())
        with urllib.request.urlopen(url+"/metrics") as r:
            self.assertIn(b"observer_active_incidents 0",r.read())
        text = prometheus({"host":{"cpu_percent":None},"services":{"api":{"ok":True,"latency_ms":250}}},0)
        self.assertIn(b'observer_service_up{service="api"} 1',text)
        self.assertIn(b'observer_service_latency_seconds{service="api"} 0.250000',text)
        self.assertNotIn(b"observer_cpu_percent 0",text)
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(url+"/missing")
        self.assertEqual(err.exception.code,404)


if __name__ == "__main__":
    unittest.main()

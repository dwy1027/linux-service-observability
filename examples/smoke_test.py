"""End-to-end exercise: actual Python processes, real TCP outage, durable recovery."""
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


def wait_for(predicate, label, timeout=15):
    until = time.monotonic()+timeout
    while time.monotonic()<until:
        try:
            result = predicate()
            if result:
                print(f"PASS: {label}",flush=True)
                return result
        except (OSError, ValueError, urllib.error.URLError, KeyError):
            pass
        time.sleep(0.1)
    raise RuntimeError(f"Timed out: {label}")


def terminate(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    demo_port, monitor_port = unused_port(), unused_port()
    while monitor_port == demo_port:
        monitor_port = unused_port()
    host = f"http://127.0.0.1:{monitor_port}"
    url = f"http://127.0.0.1:{demo_port}/health"
    def get(path):
        with urllib.request.urlopen(host+path,timeout=1) as r:
            return json.load(r)
    def state(ok):
        return get("/api/status")["services"]["demo-api"]["ok"] == ok
    demo = observer = None
    def demo_start():
        return subprocess.Popen([sys.executable,"examples/demo_service.py","--port",str(demo_port)],
                                cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)
        config = path/"config.json"
        config.write_text(json.dumps({"interval_seconds":0.2,"timeout_seconds":0.2,"consecutive_samples":2,
                                     "thresholds":{},"services":[{"name":"demo-api","url":url}]}))
        try:
            demo = demo_start()
            def demo_ready():
                with urllib.request.urlopen(url,timeout=0.5) as r:
                    return r.status == 200
            wait_for(demo_ready,"demo API returns HTTP 200")
            observer = subprocess.Popen([sys.executable,"-m","linux_observer.server","--config",str(config),
                                         "--database",str(path/"events.db"),"--port",str(monitor_port)],cwd=ROOT)
            wait_for(lambda:state(True),"observer reports healthy")
            terminate(demo)
            wait_for(lambda:state(False),"observer detects real TCP failure")
            wait_for(lambda:any(i["rule"]=="service:demo-api" and not i["resolved_at"] for i in get("/api/incidents")),
                     "persistent incident opens after two failed samples")
            demo = demo_start()
            wait_for(lambda:state(True),"observer detects recovery")
            incidents = wait_for(lambda:(items if len(items:=get("/api/incidents"))==1 and items[0]["resolved_at"] else None),
                                 "one incident closes after two healthy samples (no duplicates)")
            print(json.dumps(incidents[0],indent=2))
        finally:
            terminate(observer)
            terminate(demo)


if __name__ == "__main__":
    main()

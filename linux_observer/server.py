"""Read-only dashboard, JSON API and Prometheus exposition endpoint."""
import argparse
import json
import logging
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .monitor import IncidentStore, Monitor, load_config

DASHBOARD = Path(__file__).with_name("dashboard.html")


def prometheus(snapshot, active):
    lines = ["# TYPE observer_active_incidents gauge", f"observer_active_incidents {active}"]
    if snapshot:
        for name, value in snapshot["host"].items():
            key = "observer_" + name
            lines.append(f"# TYPE {key} gauge")
            if value is not None:
                lines.append(f"{key} {value}")
        lines.extend(["# TYPE observer_service_up gauge", "# TYPE observer_service_latency_seconds gauge"])
        for name, result in snapshot["services"].items():
            label = '{service="' + name + '"}'
            lines.append(f"observer_service_up{label} {int(result['ok'])}")
            lines.append(f"observer_service_latency_seconds{label} {result['latency_ms']/1000:.6f}")
    return ("\n".join(lines) + "\n").encode()


def make_handler(monitor):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, code, body, content_type):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, code, payload):
            self.respond(code, json.dumps(payload, allow_nan=False).encode(), "application/json")

        def do_GET(self):
            if self.path == "/":
                self.respond(200, DASHBOARD.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/status":
                snapshot = monitor.snapshot()
                self.json(200 if snapshot else 503, snapshot or {"message":"Waiting for first sample"})
            elif self.path == "/api/incidents":
                self.json(200, monitor.store.list())
            elif self.path == "/healthz":
                ready = monitor.ready()
                self.json(200 if ready else 503, {"ready": ready})
            elif self.path == "/metrics":
                self.respond(200, prometheus(monitor.snapshot(), monitor.store.active_count()),
                             "text/plain; version=0.0.4; charset=utf-8")
            else:
                self.json(404, {"error":"Not found"})

        def log_message(self, fmt, *args):
            logging.debug(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="examples/config.json")
    parser.add_argument("--database", default="incidents.db")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    Path(args.database).parent.mkdir(parents=True, exist_ok=True)
    monitor = Monitor(config, IncidentStore(args.database))
    stop = threading.Event()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(monitor))
    worker = threading.Thread(target=monitor.run, args=(stop,), daemon=True)
    worker.start()
    def shutdown(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    logging.info("Observer listening on %s:%s", *server.server_address)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()
        worker.join(timeout=config["timeout_seconds"] + 1)


if __name__ == "__main__":
    main()

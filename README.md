# Linux Observer

A Linux service-observability and incident diagnosis lab written in Python. It samples host resources, checks HTTP health endpoints, records outages and recoveries in SQLite, exposes Prometheus-readable metrics, and provides a read-only dashboard. It is intentionally small enough to understand and explain from first principles.

## Architecture

```mermaid
flowchart LR
  A["Linux /proc + filesystem"] --> M["Monitor / sampling loop"]
  B["HTTP service"] --> M
  M --> D["Debounced incident rules"]
  D --> S[("SQLite incident history")]
  M --> API["Read-only HTTP API"]
  S --> API
  API --> UI["Local dashboard"]
  API --> P["Prometheus"]
```

- **Host sampler:** CPU utilization from the difference between two /proc/stat samples; memory using MemAvailable; filesystem occupancy with disk_usage.
- **Service checks:** timed HTTP GET; only 2xx is healthy; connection errors and non-success responses are reported.
- **Incident lifecycle:** configurable consecutive samples to reduce flapping, one open incident per rule, persisted history, and recovery time.
- **Operations:** local dashboard, JSON API, Prometheus metrics, optional container deployment, and Linux systemd example units.
- **Validation:** unit tests, real-socket service tests, an end-to-end subprocess exercise, and GitHub Actions configuration.

## Quick start (Linux/WSL)

Requirements: Python 3.10+ and Linux. No third-party Python packages required. Run from the repository root in two terminal windows:

```bash
python3 examples/demo_service.py
```

```bash
python3 -m linux_observer.server
```

Open http://127.0.0.1:8080 in a browser. The demo service listens on port 8000. The first CPU sample is intentionally unavailable until a second sample provides a delta.

Check the endpoints:

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8080/healthz
curl -fsS http://127.0.0.1:8080/api/status
curl -fsS http://127.0.0.1:8080/api/incidents
curl -fsS http://127.0.0.1:8080/metrics
```

Stop the demo service with Ctrl+C. After two failed samples an incident opens; restart the demo service and after two healthy samples the same incident closes. SQLite history survives monitor restarts.

See [Linux operations lab](docs/linux-lab.md) for a systemd/journalctl/ss port-conflict scenario on a disposable Linux VM, and [interview study guide](docs/interview-guide.md) for a walkthrough and English questions.

## Container deployment (optional)

On a Linux machine with Docker Compose installed:

```bash
docker compose up --build -d
docker compose logs -f observer
# simulate an actual outage:
docker compose stop demo
# after observing the incident, restore service:
docker compose start demo
docker compose down
```

Dashboard: http://127.0.0.1:8080. Prometheus: http://127.0.0.1:9090. Try expressions `observer_service_up` and `observer_active_incidents`. Service-to-service traffic uses Compose DNS. Container host counters reflect kernel /proc views, not guaranteed cgroup resource limits; disk refers to the observer container filesystem. Prefer direct Linux execution for real machine measurements. The container configuration is an example, not a fully validated production deployment.

## Tests

```bash
python3 -m unittest discover -s tests -v
python3 examples/smoke_test.py
```

The smoke test launches actual isolated processes on ephemeral local ports, stops the demo service, checks incident creation, restarts it, and checks that the original incident resolves. It uses a temporary database and does not change host services.

## Configuration

Edit a local copy of `examples/config.json` and pass `--config`. Config keys:

| Key | Description |
| --- | --- |
| interval_seconds | Pause after each monitoring cycle |
| timeout_seconds | Timeout per HTTP probe |
| consecutive_samples | Samples required to open or resolve a rule |
| thresholds | Optional CPU, memory, disk percent thresholds |
| disk_path | Filesystem path to check |
| services | Unique names and HTTP(S) URLs, up to 20 checks |

The API is read-only. Monitoring URLs are trusted operator-provided configuration; never accept arbitrary user URLs from an exposed web form. By default the dashboard binds to loopback, not the public internet. Unknown host metrics remain unknown, rather than silently counting as zero or healthy. The monitor does not take corrective privileged actions. The systemd files use an unprivileged user.

## Trade-offs and limitations

This is a single-node learning project, not a production SRE product. It performs sequential HTTP checks, stores local incident history without retention, and does not implement authentication, distributed storage, notification routing, container cgroup accounting, or automatic remediation. The HTTP server is intended for local use; deploy behind an authenticated gateway if exposing it. Changing rule names may leave old open incidents in history; use a separate database during configuration changes. Test the supplied systemd and container examples on the target environment before relying on them.

## Repository layout

```
linux_observer/       sampling, probes, incident store, API and dashboard
examples/             demo service, config and end-to-end smoke test
deploy/               example systemd units and Prometheus config
tests/                standard-library unit and integration tests
docs/                 hands-on diagnosis and interview preparation
.github/workflows/    CI configuration
```

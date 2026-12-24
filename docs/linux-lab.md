# Practical Linux lab: investigate a failed service

Use a disposable local Linux VM (RHEL-compatible or Ubuntu with systemd enabled). Do not stop or change an existing production service. This lab uses only its own two units and a local port, 8000. Before deployment, ensure both 8000 and 8080 are free:

```bash
ss -ltn | grep -E ':(8000|8080)[[:space:]]' || true
python3 --version
```

If the port is occupied by something unrelated, choose another in the config/service example and don't terminate the unrelated process. Use Python 3.10+ available on your distribution.

## Setup

From the repository root, copy only project files into a new directory. Commands below need administrative rights and are for the disposable VM.

```bash
sudo useradd --system --no-create-home --shell /sbin/nologin observer
sudo install -d -m 755 /opt/linux-observer
sudo cp -r linux_observer examples /opt/linux-observer/
sudo python3 -m venv /opt/linux-observer/.venv
sudo install -m 644 deploy/linux-observer*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start linux-observer-demo linux-observer
systemctl status linux-observer-demo linux-observer --no-pager
curl -fsS http://127.0.0.1:8000/health
```

If the VM has only an older Python, install or select a supported Python version using the distribution's package manager, then use that executable when creating the venv. If systemd isn't PID 1 (some WSL setups), use the quick-start terminals instead.

## Scenario A: service down

```bash
sudo systemctl stop linux-observer-demo
systemctl status linux-observer-demo --no-pager
curl -v http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8080/api/incidents
```

After two failed monitoring cycles, an open incident should appear. Restore the demo:

```bash
sudo systemctl start linux-observer-demo
curl -fsS http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8080/api/incidents
```

Verify HTTP 200 and a non-null resolved_at after two healthy cycles.

## Scenario B: port conflict

1. Stop **only** the lab demo service.
2. In a separate terminal, temporarily occupy the lab port:

```bash
EMPTY_DIR=$(mktemp -d)
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$EMPTY_DIR"
```

3. In the first terminal, attempt to start the demo unit. Diagnose:

```bash
sudo systemctl start linux-observer-demo
systemctl status linux-observer-demo --no-pager
sudo journalctl -u linux-observer-demo -n 25 --no-pager
sudo ss -ltnp 'sport = :8000'
curl -v http://127.0.0.1:8000/health
```

Expected evidence: the demo process cannot bind, the journal contains an address-in-use error, ss shows the temporary HTTP listener, and /health does not return the demo success response. Do not kill unknown processes. Stop your temporary Python server using Ctrl+C in its own terminal.

4. Recover and verify:

```bash
sudo systemctl reset-failed linux-observer-demo
sudo systemctl start linux-observer-demo
systemctl is-active linux-observer-demo
curl -fsS http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8080/api/incidents
sudo journalctl -u linux-observer -n 25 --no-pager
```

A successful recovery is demonstrated by the correct listener, HTTP 200, and a resolved incident, not merely by restarting the unit.

## Additional commands to understand

| Command | What it tells you |
|---|---|
| uptime | Load averages and uptime |
| free -h | Available memory and swap |
| df -h / | Filesystem capacity |
| top | CPU and process activity |
| ps -ef | Running processes |
| ip addr | Addresses assigned to interfaces |
| ss -ltnp | Listening TCP sockets and owners when permitted |
| journalctl -u NAME | Service log messages |
| systemctl status NAME | Current unit state and recent messages |

## Cleanup

Stop the lab units. If you want to remove the lab later, remove only the two installed example units and their dedicated project directory after preserving any desired incident database. Avoid deleting unrelated service files or users.

```bash
sudo systemctl stop linux-observer linux-observer-demo
```

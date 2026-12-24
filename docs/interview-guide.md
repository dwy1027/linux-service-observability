# Software / Junior SRE interview study guide

## 60-second English walkthrough

"I built a small Linux observability lab to understand how service reliability is measured. A Python monitoring loop reads Linux CPU and memory counters, checks disk usage and probes the health endpoint of an example HTTP service. It records an incident in SQLite when the service fails for consecutive samples, and automatically marks that incident resolved when successful checks return. The dashboard and Prometheus endpoint expose current state and incident history. I tested the healthy, unavailable and recovered states using actual local processes. I also prepared a systemd troubleshooting lab so I can practise diagnosing a port conflict through systemctl, journalctl, ss and curl."

Adapt this only after you have personally run, understood and can explain the pieces. If asked how you built it, accurately describe which parts were assisted and what you independently implemented or validated.

## Questions

1. **What is the difference between a process and a systemd service?** A process is a running program; a service unit describes how systemd starts, stops and supervises a program.
2. **How do you diagnose a failed Linux service?** Check unit status, inspect its journal, look for configuration/permission errors, confirm the expected socket and test its health endpoint.
3. **Why measure CPU over two samples?** /proc/stat holds cumulative times since boot. The differences between samples give busy and total time during the window.
4. **Why use MemAvailable rather than MemFree?** Linux can reclaim some caches and buffers. Available memory estimates memory usable without swapping.
5. **How do you distinguish a TCP refusal from HTTP 503?** A refusal means no TCP connection could be established; a 503 means a server accepted the connection but returned a failing HTTP response.
6. **Why debounce?** A single failed sample may be transient; requiring consecutive evidence reduces noise at the cost of slower detection and recovery.
7. **What happens when the collector cannot read a metric?** The value is unknown, not zero. Missing readings reset the consecutive evidence for that rule.
8. **How does the incident stay unique?** SQLite's partial unique index allows only one row for a rule with no resolved_at, and INSERT OR IGNORE deduplicates.
9. **Why is monitoring different from automatic remediation?** Monitoring observes and records. Remediation changes systems; it should be independently authorized, bounded, and verified.
10. **How would you make this production-ready?** Authentication, safer deployment, freshness alerts, parallel probes, alert routing, retention, reliable distributed history, and integration tests.
11. **What is the difference between logs and metrics?** Logs provide discrete event context. Metrics provide numeric measurements over time for trends and alerts.
12. **What is the difference between RHEL and Ubuntu package tools?** RHEL-family systems commonly use dnf/RPM; Ubuntu uses apt/DEB. systemd and most core troubleshooting tools are similar.

## 学习顺序

1. Linux 基础：文件权限、进程、端口、服务和日志。
2. 读 examples/demo_service.py，理解 HTTP 服务如何监听和返回状态码。
3. 读 monitor.py 的 cpu_counters、cpu_percent、memory_percent 和 check_http。
4. 实际停止和启动 demo，理解 Debouncer 和数据库事件状态。
5. 阅读 server.py，理解 JSON API、Prometheus 指标、前端如何显示状态。
6. 跑测试，尝试修改采样次数和阈值。解释为什么不知道的指标不能写成 0。
7. 在临时 Linux VM 上练习 systemctl、journalctl、ss、curl。自己完成故障诊断并记录证据。

# Validation record

Local Linux environment, Python 3.12.16; 24 December 2026.

- python -m unittest discover -s tests -v: 7 tests passed.
- python examples/smoke_test.py: all six checkpoints passed. The example HTTP service responded, the observer reported healthy, a real refused TCP connection was detected, one incident persisted after two failures, a restarted service returned to healthy, and SQLite recorded the resolution without a duplicate event.
- Python source compiled successfully with compileall.

The Docker Compose, systemd deployment and GitHub Actions workflow are supplied for reproducible use but were not executed here. RHEL-specific operation remains to be validated on a disposable RHEL-compatible VM. No live production services were changed.

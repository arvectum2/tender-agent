# Resource optimization — read-only assessment and candidate policy

Observed 28 Nov 2026: actual governor reduced because memory_pressure (pressure 2), then three clean samples restored normal/10. CPU was not the limiting signal. Swap around 11 GiB, Docker VM RSS 4.74 GiB, Safari Web Content PID 21807 near one core continuously; lsappinfo maps PID to Safari Web Content. Specific tab and cause of historical pressure not established. Root-only procinfo was not used with privilege escalation. No process termination or service change.

## Docker classification

- awm-migration-web-1 / awm-migration-db-1: 24.1 + 14.43 MiB observed; completed local migration drill AWM-080, loopback 18729.
- awm-restore2-web-1 / awm-restore2-db-1: 23.06 + 17.58 MiB; completed restore drill AWM-020, loopback 18728.
- awm-staging-web-1 / awm-staging-db-1: 24.5 + 25.11 MiB; retain primary staging. All three AWM web logs had zero entries in bounded last-hour query; not proof no dependencies. AWM evidence retains fixtures for checks, do not remove volumes.
- arvectum-local-e2e api/worker/redis/db: 336.92 MiB observed collectively; API log 119 HTTP 200 lines in bounded last-hour query. Keep; names alone do not imply unused.
- arvectum-ta-wal-receiver and arvectum-dp-wal-receiver: keep replication/backup. arvectum-postgres: keep shared PostgreSQL.

Suggested owner-approved reversible stop only for four completed drill containers: `docker stop awm-migration-web-1 awm-migration-db-1 awm-restore2-web-1 awm-restore2-db-1`. Before stop, recheck ownership/dependencies, health and current work; after stop verify remaining services, pressure and VM RSS. Rollback `docker start awm-migration-db-1 awm-restore2-db-1 awm-migration-web-1 awm-restore2-web-1` then verify endpoints/health. No down, remove, prune, restart Docker or resource limit adjustment. Four containers sum about 79 MiB observed; VM memory return is not guaranteed. Safari specific tab requires owner check in Activity Monitor/Safari, no blind kill.

## Light admission candidate

`geh_light_admission.py` only evaluates trusted current telemetry, no worker caller. Actual pressure 2 with sole memory_pressure reason permits candidate bounded metadata read only (one object, <=1MiB), never archive extraction or OCR. Recovery hysteresis with pressure 1 may consider one small archive <=1MiB under stricter CPU/memory/thermal/disk/GPU headroom. Paused, stale/invalid telemetry, mixed reasons or other pressure deny. `production_authorized: false` always. No weakening of normal full DTR/GEH admission. Before activation, separately measure actual peak RSS/CPU/runtime, enforce expanded size and subprocess caps and cooperative leases; prove STOP and interruption behavior, independent review. Do not route larger archives, PDF OCR or external unpacking through the reduced policy. Current normal-only code unchanged.

## Future infrastructure

First measure time-series pressure/VM RSS and actual service workload after approved cleanup. Cloud migration design: prioritize isolated test/staging workloads and backup/replication by separate approved plan, keep production data placement, secrets, network exposure and disaster recovery separately reviewed. No server purchase or migration executed.

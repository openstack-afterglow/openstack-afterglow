## Implementation Tasks

- [x] Trace c2 traffic-event 503s to a 10 s event-loop stall in one worker (health probe: 0.8–1.2 s every 10 s on 4 of 8 connections) and to the host-health parse threads (parallel=32: loop lag 1,083–2,355 ms).
- [x] Filter exposition to the series `parse_metrics` reads while enforcing the whole-body sample cap.
- [x] Parse one exporter body at a time.
- [x] Tests: result unchanged with unrelated series, cap still enforced on unrelated series, peak parse concurrency is 1.
- [x] Compare old and new code on four real node-exporter bodies in the c2 backend container: identical results, 56 → 10 ms per body, loop lag 2,355 → 10 ms for 32 hosts.
- [x] Update architecture note and changelog.
- [ ] Release and roll out the backend image to c1, c2, c3 one controller at a time.
- [ ] After rollout, repeat the 4-minute `/api/v1/health` probe on c2 (no stall above 150 ms) and confirm `traffic/events` 503s stop for 1 h.

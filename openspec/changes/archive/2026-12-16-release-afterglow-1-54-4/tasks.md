- [x] Role change, docs, contract test
- [x] Gate, tag, live cfg + graceful reload, measure reuse rate

Rollout record (DMS Lab, UTC 2026-12-16):
- The deploy host runs role package `afterglow-kolla` 1.35.2, so the role default does not reach it. The rendered `afterglow-backend.cfg` plus `balance hdr(Authorization)` / `hash-type consistent` was installed per controller (c1, c3, c2 = VIP holder last) at 07:33:09–07:34:07 with `haproxy -c` and `docker kill --signal USR2 haproxy`; health 200 after each; the same file is saved as `/etc/kolla/config/haproxy-config/afterglow-backend.cfg`.
- HAProxy stats on the VIP holder: 60 requests per token went to one controller (alpha c1 +82, bravo c3 +76, charlie c2 +124 against 16–25 background per server).
- Chat page A/B in one dmslab session (5 runs each): pinning off — last API response 6.3–7.9 s, 11–13 full authentications; pinning on — 5.0–6.7 s, 7–11; repeat pinning on — 6.0–8.2 s, 8–13. Composer 2.3–2.8 s throughout. The effect is within run-to-run noise: the first-paint burst is concurrent and each controller runs two Uvicorn processes, so most of the burst still authenticates once per process.

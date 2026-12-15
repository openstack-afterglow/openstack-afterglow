- [x] Fix and registry test
- [x] Gate, tag, images, roll, verify DNS chat

Rollout record (DMS Lab, UTC 2026-12-15/16):
- 1.54.0 rolled 18:39:47–18:48:47; reused reads returned 503 (`KeyError: domain_id` in the policy recheck); rolled back to 1.53.1 19:02:21–19:09:39.
- 1.54.1 rolled 19:21:53–19:30:33 (c1 canary: 40 requests, 18 reused, 0 errors). Lumen `list_available_tools` then failed for users with Afterglow MCP enabled (open Heat parameter map, `\p{Cc}` patterns).
- 1.54.2 rolled 19:52:43–20:01:09. DNS tool loading then failed with `provider_failed` (`const` schema).
- 1.54.3 rolled 20:36:38–20:45:04. Verified with a temporary dmslab member (deleted afterwards): chat read tools for routers, load balancers, DNS zones, Heat stacks, Swift containers, Manila shares and Keystone context answered; approval-gated security group create and delete succeeded; deleting the default group returned the tool's refusal reason in chat.
- Chat page (5 runs, same user): composer enabled 2.19–3.95 s, Lumen permission read 1.23–1.50 s, last API response 7.2–8.3 s; 4–7 of 20 authenticated requests reused.

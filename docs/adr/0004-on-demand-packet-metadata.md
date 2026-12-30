# ADR 0004: On-demand packet metadata (proposed, not implemented)

Keep passive capture out of the topology API and out of the browser. A future audited session service may dispatch to a small compute-host collector via authenticated control plane. Resolve the current Neutron port binding to a verified host tap or an explicitly isolated SPAN source; reject ambiguity, trunk/mirror leakage, and unsupported backends. Stop on migration/rebind rather than follow a stale tap. No shell commands from caller input.

Authorize at session creation and stream subscription using current manage permission for the exact port/resource and project; repeat checks during the session and revoke on scope loss. Operators do not get an authorization bypass through the collector. Use short non-renewing leases, automatic cleanup on disconnect or expiry, concurrent session limits per user/project/host, bounded event rates, memory and queues, plus host-side circuit breakers. Report drops and absence of data honestly.

Emit protocol, source/destination addresses and transport ports where applicable, size and direction only. Never export, persist, or expose payload or raw capture files. Keep stream buffers ephemeral; audit actor, scope, target, authorization outcome, lifecycle, and aggregate drop counts without packet metadata. Protect metadata in transit and treat it as sensitive tenant data.

If approved, deploy an opt-in Kolla compute role with narrowly scoped capture capability, isolated control channel, signed/verified host selection, disabled-by-default defaults, and explicit operator rollback and capacity checks. Risks include adjacent-tenant exposure, address/privacy disclosure, capture load, direction errors, stale bindings, offload artifacts, and loss under rate limits. Validate with isolated authorized tenants before any rollout. Existing topology rates are not packet capture; never present simulated data as live.

Totals from headers, without a packet view, are a separate decision: [ADR 0005](0005-instance-traffic-analytics.md).

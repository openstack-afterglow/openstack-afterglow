import { untrack } from 'svelte';
import { fromStore } from 'svelte/store';
import { api } from '$lib/api/client';
import { auth } from '$lib/stores/auth';
import { adminInventoryScope } from '$lib/stores/adminInventoryScope';
import type { LoadBalancer } from '$lib/types/loadbalancer';
import type { TopologyLoadBalancer } from '$lib/types/topology';
import { sessionScopeKey } from '$lib/utils/authSession';
import { isPendingLoadBalancer, matchesLoadBalancer } from '$lib/utils/loadBalancerStatus';
import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';

export function createTopologyLoadBalancerStatus(
	snapshot: () => TopologyLoadBalancer,
	enabled: () => boolean,
	admin = false,
) {
	const identity = fromStore(auth);
	const inventory = fromStore(adminInventoryScope);
	const owner = $derived(`${sessionScopeKey(identity.current)}:${Boolean(identity.current.token)}:${admin ? inventory.current.revision : ''}`);
	let snapshotOwner = $state('');
	let version = $state(0);
	let observation = $state.raw<{ source: TopologyLoadBalancer; row: TopologyLoadBalancer } | null>(null);
	const row = $derived(snapshotOwner === owner && observation && observation.source === snapshot() ? observation.row : snapshot());

	$effect(() => {
		void snapshot();
		untrack(() => { snapshotOwner = owner; version++; observation = null; });
	});

	createTargetedRefresh<{ source: TopologyLoadBalancer; observed: LoadBalancer }>({
		enabled: () => enabled() && snapshotOwner === owner && !!identity.current.token && (admin || !!identity.current.projectId),
		scope: () => `${owner}:${version}`,
		targets: () => isPendingLoadBalancer(row.provisioning_status) ? [row.id] : [],
		read: async (id, signal) => {
			const source = snapshot();
			const { token, projectId } = identity.current;
			const observed = await api.get<LoadBalancer>(`/api/v1/${admin ? 'admin/' : ''}loadbalancers/${encodeURIComponent(id)}`, token ?? undefined, projectId ?? undefined, { cache: 'no-store', signal });
			return { source, observed };
		},
		apply: (_, { source, observed }) => {
			if (source !== snapshot() || !matchesLoadBalancer(source, observed)) return;
			observation = { source, row: {
				...row,
				provisioning_status: observed.status,
				operating_status: observed.operating_status ?? row.operating_status,
				vip_address: observed.vip_address === undefined ? row.vip_address : observed.vip_address,
			} };
		},
	});

	return { get row() { return row; } };
}

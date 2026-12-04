import type { LoadBalancer } from '$lib/types/loadbalancer';

export function isPendingLoadBalancer(status: string): boolean {
	return status === 'PENDING_CREATE' || status === 'PENDING_UPDATE' || status === 'PENDING_DELETE';
}

export function matchesLoadBalancer(row: Pick<LoadBalancer, 'id' | 'project_id'>, observed: LoadBalancer): boolean {
	return row.id === observed.id && !!observed.status && (!row.project_id || row.project_id === observed.project_id);
}

export function mergeLoadBalancerStatus<T extends LoadBalancer>(row: T, observed: LoadBalancer): T {
	if (!matchesLoadBalancer(row, observed)) return row;
	return {
		...row,
		status: observed.status,
		provisioning_status: observed.status,
		operating_status: observed.operating_status ?? row.operating_status,
		vip_address: observed.vip_address === undefined ? row.vip_address : observed.vip_address,
	};
}

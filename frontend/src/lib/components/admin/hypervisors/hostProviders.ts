import type { HostProviderSnapshot } from '$lib/types/hostProviders';
import { gpuFor, type GpuSource, type HypervisorRow } from './hostInventory';

/** `domainId` null is the platform. */
export interface HostProvider {
	domainId: string | null;
	/** Null for the platform; the domain id when its name could not be read. */
	name: string | null;
}

export interface ProviderSummary extends HostProvider {
	hosts: number;
	gpuUsed: number;
	gpuTotal: number;
	/** At least one host of this provider has no readable GPU inventory, so the sum would be too low. */
	gpuUnknown: boolean;
	externalServers: number;
	externalGpus: number;
}

const named = (data: HostProviderSnapshot, domainId: string | null): HostProvider =>
	({ domainId, name: domainId === null ? null : data.domains.find((domain) => domain.id === domainId)?.name || domainId });

/** Every host without a record belongs to the platform. Only call this with a snapshot that was really read. */
export function providerOf(data: HostProviderSnapshot, hostId: string): HostProvider {
	return named(data, data.hosts.find((row) => row.host_id === hostId)?.provider_domain_id ?? null);
}

/** The platform first, then organizations by name. */
export function summarizeProviders(data: HostProviderSnapshot, hypervisors: HypervisorRow[], gpu: GpuSource): ProviderSummary[] {
	const groups = new Map<string | null, ProviderSummary>();
	const group = (domainId: string | null) => {
		let found = groups.get(domainId);
		if (!found) groups.set(domainId, found = { ...named(data, domainId), hosts: 0, gpuUsed: 0, gpuTotal: 0, gpuUnknown: false, externalServers: 0, externalGpus: 0 });
		return found;
	};
	group(null);
	for (const row of hypervisors) {
		const target = group(providerOf(data, row.id).domainId);
		const inventory = gpuFor(row, gpu);
		target.hosts += 1;
		if (inventory.state === 'value') {
			target.gpuUsed += inventory.host!.gpu_used;
			target.gpuTotal += inventory.host!.gpu_total;
		} else if (inventory.state !== 'none') target.gpuUnknown = true;
	}
	for (const external of data.external_servers) {
		const target = group(external.domain_id);
		target.externalServers += external.servers;
		target.externalGpus += external.gpus;
	}
	return [...groups.values()].toSorted((a, b) => a.domainId === null ? -1 : b.domainId === null ? 1 : a.name!.localeCompare(b.name!));
}

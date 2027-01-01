import { untrack } from 'svelte';
import { fromStore } from 'svelte/store';
import { api } from '$lib/api/client';
import { auth } from '$lib/stores/auth';
import type { HostProviderRow, HostProviderSnapshot } from '$lib/types/hostProviders';
import { providerOf } from './hostProviders';

/** Owns the provider record of the host page. A failed read keeps the last record and never reads as "platform". */
export function createHostProviders() {
	const account = fromStore(auth);
	const scope = $derived(JSON.stringify([account.current.userId ?? null, account.current.projectId ?? null, Boolean(account.current.token)]));
	let data = $state.raw<HostProviderSnapshot | null>(null);
	let failed = $state(false);
	let request = 0;

	const caller = () => [account.current.token ?? undefined, account.current.projectId ?? undefined] as const;

	async function refresh(fresh = false): Promise<void> {
		const mine = ++request;
		try {
			const next = await api.get<HostProviderSnapshot>('/api/v1/admin/host-providers', ...caller(), { refresh: fresh });
			if (mine !== request) return;
			if (![next?.hosts, next?.domains, next?.external_servers].every(Array.isArray)) throw new Error('Unexpected host provider response');
			data = next;
			failed = false;
		} catch {
			if (mine === request) failed = true;
		}
	}

	async function save(hostId: string, domainId: string | null, reason: string): Promise<void> {
		const owner = scope;
		const stored = await api.put<HostProviderRow>(`/api/v1/admin/hypervisors/${encodeURIComponent(hostId)}/provider`, { provider_domain_id: domainId, reason: reason.trim() || null }, ...caller());
		if (owner !== scope) return;
		if (data) data = { ...data, hosts: [...data.hosts.filter((row) => row.host_id !== hostId), stored] };
		await refresh(true);
	}

	$effect(() => {
		void scope;
		data = null;
		failed = false;
		untrack(() => void refresh());
		return () => { request += 1; };
	});

	return {
		get data() { return data; },
		get failed() { return failed; },
		of: (hostId: string) => data && providerOf(data, hostId),
		refresh,
		save,
	};
}

export type HostProviders = ReturnType<typeof createHostProviders>;

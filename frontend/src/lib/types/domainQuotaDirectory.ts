import type { AdminDomain } from '$lib/api/domains';
import type { QuotaMap } from '$lib/api/workspaceIam';

/** What is stored for one domain. `null` always means that it could not be read. */
export interface DomainQuotaRow {
	id: string;
	name: string;
	enabled: boolean;
	kind: NonNullable<AdminDomain['kind']>;
	/** False for the identity-only and the personal domain, which have no limits. */
	managed: boolean;
	projects: number | null;
	ceilings: QuotaMap | null;
	/** A quota change of the domain has no confirmed result yet. */
	unsettled: boolean | null;
	pool: { state: 'unmanaged' | 'active' | 'paused' | 'unavailable'; limits: Record<string, number> } | null;
}
export interface DomainQuotaDirectory {
	items: DomainQuotaRow[];
	complete: boolean;
	projects_complete: boolean;
	limits_complete: boolean;
}

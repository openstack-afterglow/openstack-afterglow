import { api } from '$lib/api/client';
import type { QuotaMap } from '$lib/api/workspaceIam';

export const SUMMARY_FIELDS = ['instances', 'cores', 'ram', 'gigabytes'] as const;
export type SummaryField = (typeof SUMMARY_FIELDS)[number];
type Totals = Partial<Record<SummaryField, number | null>>;

export interface DomainQuotaRow {
	id: string;
	name: string;
	kind: string;
	managed: boolean;
	project_count: number | null;
	/** Stored domain limits; null when they could not be read. A missing key means no limit. */
	limits: QuotaMap | null;
	unsettled: boolean | null;
	/** Sum of project quotas: -1 when a project is unlimited, null when one is unreadable. */
	allocated: Totals | null;
	in_use: Totals | null;
	unread_projects: number | null;
	state: 'ready' | 'pending' | 'unavailable' | 'unmanaged';
}
export interface DomainQuotaSummary {
	items: DomainQuotaRow[];
	complete: boolean;
	limits_available: boolean;
	pending: number;
}
export interface DomainProjectQuotaRow {
	id: string;
	name: string;
	enabled: boolean;
	quotas: Partial<Record<SummaryField, { limit: number; in_use?: number | null } | null>>;
}
export interface DomainProjectQuotaPage {
	domain_id: string;
	total: number;
	complete: boolean;
	offset: number;
	items: DomainProjectQuotaRow[];
}

export const PROJECT_PAGE = 50;

export function domainQuotaSummary(token: () => string | undefined, projectId: () => string | undefined) {
	return {
		summary: (domainIds: string[] = [], refresh = false) => {
			const query = domainIds.map(id => `domain_id=${encodeURIComponent(id)}`).join('&');
			return api.get<DomainQuotaSummary>(`/api/v1/admin/domain-quotas${query ? `?${query}` : ''}`, token(), projectId(), { refresh, cache: 'no-store' });
		},
		projects: (domainId: string, offset: number, refresh = false) =>
			api.get<DomainProjectQuotaPage>(`/api/v1/admin/domain-quotas/${encodeURIComponent(domainId)}/projects?offset=${offset}&limit=${PROJECT_PAGE}`, token(), projectId(), { refresh, cache: 'no-store' }),
	};
}

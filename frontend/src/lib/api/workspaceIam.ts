import { api } from './client';
import type { IamSession } from './domainIam';
import type { DomainMonitoring, AdminDomain } from './domains';

export const quotaFields = {
	compute: ['instances', 'cores', 'ram', 'key_pairs', 'server_groups', 'server_group_members', 'injected_files', 'injected_file_content_bytes', 'injected_file_path_bytes', 'metadata_items'],
	volume: ['volumes', 'snapshots', 'backups', 'gigabytes'],
	network: ['network', 'subnet', 'port', 'router', 'floatingip', 'security_group', 'security_group_rule'],
	file_storage: ['shares', 'share_gigabytes', 'share_snapshots', 'share_snapshot_gigabytes', 'share_networks', 'share_groups', 'share_group_snapshots']
} as const;
// The size limit of one volume cannot be divided between projects, so it is never part of a domain policy.
export const projectQuotaFields = { ...quotaFields, volume: [...quotaFields.volume, 'per_volume_gigabytes'] } as const;
export type QuotaSection = keyof typeof quotaFields;
export type QuotaField = (typeof projectQuotaFields)[QuotaSection][number];
export type QuotaMap = Partial<Record<QuotaField, number>>;
export interface QuotaEntry { limit: number; in_use: number; reserved?: number }
export interface ProjectQuotas {
	project_id: string;
	compute: Record<string, QuotaEntry> | null;
	volume: Record<string, QuotaEntry> | null;
	network: Record<string, QuotaEntry> | null;
	file_storage: Record<string, QuotaEntry> | null;
	availability: Partial<Record<QuotaSection, boolean>>;
	errors: Partial<Record<QuotaSection, string>>;
}
export interface QuotaOperation {
	id: string; project_id: string; status: string; requested: QuotaMap; created_at: string;
	sections: Record<string, { status: string; error?: string; observed?: Record<string, number> }>;
	/** Only the latest unfinished operation of a project can be repeated. */
	retryable?: boolean; retry_after_seconds?: number;
}
export interface DomainBudgets {
	domain_id: string; revision: number; ceilings: QuotaMap; defaults: QuotaMap;
	enforcement_scope: 'afterglow_project_allocations'; defaults_future_only: boolean; drift: boolean;
	allocations: Partial<Record<QuotaField, { limit: number | null; status: string; error?: string; within_budget: boolean | null }>>;
	projects: Array<{ id: string; name: string; enabled: boolean }>;
	operations: QuotaOperation[];
	allocation_blocked: boolean; blocking_operation_id: string | null;
	/** Real use of all projects. A null value was not observed; it is not zero. */
	usage?: Partial<Record<QuotaField, { in_use: number | null; reserved: number | null; status: string }>>;
	/** Amount above the domain limit, or null when a project is unlimited. */
	over_allocated?: Partial<Record<QuotaField, number | null>>;
	derived?: { backup_gigabytes: { ceiling: number | null; limit: number | null; status: string; in_use: number | null; reserved: number | null } };
	project_allocations?: Record<string, Partial<Record<QuotaField, QuotaEntry>>>;
}
export interface QuotaResult { domain_id: string; project_id: string; operation_id: string | null; status: string; updated: string[]; errors: Record<string, string> }
export type WorkspaceMetric = DomainMonitoring['resources'][number];
export interface IamResourceWorkspace {
	domain: AdminDomain;
	projects: Array<{ id: string; name: string; enabled: boolean; resources: WorkspaceMetric[]; quotas: ProjectQuotas }>;
	users: Array<{ id: string; name: string; domain_id: string; enabled: boolean; project_ids: string[]; membership_state: string; resources: WorkspaceMetric[] }>;
	resources: WorkspaceMetric[];
	inventory: Array<{ category: string; id: string | null; name: string; project_id: string; user_id: string | null; status: string | null }>;
	coverage: { observed_at: string; partial: boolean; notes: string[] };
}
export interface DomainForecast {
	domain_id: string; observed_at: string; window_days: number; horizon_days: number; source: string;
	entries: Array<{
		metric: string; unit: string; status: string; error: string | null; current: number | null; limit: number | null;
		trend: { current_pct: number | null; slope_per_day: number | null; projected_pct: number | null; days_to_limit: number | null; trend_available: boolean; series: number[] } | null;
	}>;
}
/** Cinder backup capacity follows the volume capacity; the server applies the same factor. */
export const derivedBackupGigabytes = (gigabytes: number) => gigabytes === -1 ? -1 : gigabytes * 3;
/** Later policy fields survive an omission, so removing one has to be explicit. */
const LATE_POLICY_FIELDS: readonly QuotaField[] = ['backups'];
export const clearedFields = (stored: QuotaMap, next: QuotaMap) => LATE_POLICY_FIELDS.filter(field => stored[field] != null && next[field] == null);
/** The most one project can hold inside the domain limit; undefined without a limit, null when it cannot be proven. */
export function domainRoom(data: DomainBudgets, projectId: string, field: QuotaField): number | null | undefined {
	const ceiling = data.ceilings[field];
	if (ceiling == null || ceiling === -1) return undefined;
	const allocated = data.allocations[field], own = data.project_allocations?.[projectId]?.[field]?.limit;
	if (allocated?.status !== 'ready' || allocated.limit == null || own == null) return null;
	return Math.max(0, ceiling - (allocated.limit - own));
}
export const quotaBlocked = (snapshot: DomainBudgets) => snapshot.allocation_blocked || snapshot.operations.some(operation => ['applying', 'unknown'].includes(operation.status));
export function nativeQuotaKey(field: QuotaField): string {
	return ({ share_gigabytes: 'gigabytes', share_snapshots: 'snapshots', share_snapshot_gigabytes: 'snapshot_gigabytes' } as Partial<Record<QuotaField, string>>)[field] ?? field;
}

// The console owns revalidation. These fences also cover the interval before unmount.
export function workspaceIam(session: IamSession) {
	const dispatch = async <T>(send: () => Promise<T>, mutation = false): Promise<T> => {
		if (!session.isCurrent() || (mutation && !session.canSubmit())) throw new DOMException('', 'AbortError');
		try {
			const result = await send();
			if (!session.isCurrent()) throw new DOMException('', 'AbortError');
			return result;
		} catch (cause) {
			if (!session.isCurrent()) throw new DOMException('', 'AbortError');
			throw cause;
		}
	};
	const beforeDispatch = () => {
		if (!session.isCurrent() || !session.canSubmit()) throw new DOMException('', 'AbortError');
	};
	const root = '/api/v1/iam';
	return {
		budgets: () => dispatch(() => api.get<DomainBudgets>(root + '/quotas', session.token(), undefined, { cache: 'no-store' })),
		resources: () => dispatch(() => api.get<IamResourceWorkspace>(root + '/monitoring', session.token(), undefined, { cache: 'no-store' })),
		forecast: () => dispatch(() => api.get<DomainForecast>(root + '/monitoring/forecast', session.token(), undefined, { cache: 'no-store' })),
		retry: (operationId: string) => dispatch(() => api.post<QuotaResult>(`${root}/quotas/operations/${encodeURIComponent(operationId)}/retry`, {}, session.token(), undefined, { replayOnUnauthorized: false, beforeDispatch }), true),
		defaults: (revision: number, defaults: QuotaMap, cleared: QuotaField[] = []) => dispatch(() => api.put<DomainBudgets>(root + '/quotas/defaults', { revision, defaults, ...(cleared.length ? { cleared } : {}) }, session.token(), undefined, { replayOnUnauthorized: false, beforeDispatch }), true),
		project: (projectId: string) => dispatch(() => api.get<ProjectQuotas>(`${root}/projects/${encodeURIComponent(projectId)}/quotas`, session.token(), undefined, { cache: 'no-store' })),
		/** `expected` names the limits the editor showed, so a later change is refused, not overwritten. */
		saveProject: (projectId: string, limits: QuotaMap, expected: QuotaMap = {}) => dispatch(() => api.put<QuotaResult>(`${root}/projects/${encodeURIComponent(projectId)}/quotas`, Object.keys(expected).length ? { ...limits, expected } : limits, session.token(), undefined, { replayOnUnauthorized: false, beforeDispatch }), true)
	};
}

export interface BudgetAuthority { token: () => string; projectId: () => string | undefined; isCurrent: () => boolean }
export function adminDomainBudgets(domainId: string, authority: BudgetAuthority) {
	const path = `/api/v1/admin/domains/${encodeURIComponent(domainId)}/quotas`;
	const dispatch = async <T>(send: () => Promise<T>): Promise<T> => {
		if (!authority.isCurrent()) throw new DOMException('', 'AbortError');
		try {
			const result = await send();
			if (!authority.isCurrent()) throw new DOMException('', 'AbortError');
			return result;
		} catch (cause) {
			if (!authority.isCurrent()) throw new DOMException('', 'AbortError');
			throw cause;
		}
	};
	const beforeDispatch = () => {
		if (!authority.isCurrent()) throw new DOMException('', 'AbortError');
	};
	return {
		load: () => dispatch(() => api.get<DomainBudgets>(path, authority.token(), authority.projectId(), { refresh: true })),
		save: (revision: number, ceilings: QuotaMap, { confirmOverAllocation = false, cleared = [] }: { confirmOverAllocation?: boolean; cleared?: QuotaField[] } = {}) => dispatch(() => api.put<DomainBudgets>(path, { revision, ceilings, ...(confirmOverAllocation ? { confirm_over_allocation: true } : {}), ...(cleared.length ? { cleared } : {}) }, authority.token(), authority.projectId(), { replayOnUnauthorized: false, beforeDispatch })),
		retry: (operationId: string) => dispatch(() => api.post<QuotaResult>(`${path}/operations/${encodeURIComponent(operationId)}/retry`, {}, authority.token(), authority.projectId(), { replayOnUnauthorized: false, beforeDispatch })),
		reconcile: (operationId: string) => dispatch(() => api.post<DomainBudgets>(`${path}/operations/${encodeURIComponent(operationId)}/reconcile`, { native_calls_settled: true }, authority.token(), authority.projectId(), { replayOnUnauthorized: false, beforeDispatch }))
	};
}

/** Built-in AI usage API types and cumulative source summaries. */
import { ApiError } from './errors';

/** Who paid for a usage row: the caller's own wallet or the domain credit pool. */
export type BillingScope = 'user' | 'domain';
/** `self` is the caller's own usage across every payer; `domain` is the pool (managers only). */
export type UsageView = 'self' | 'domain';

export interface UsagePayer {
	billing_scope: BillingScope;
	credited_cost: number;
	prompt_tokens: number;
	completion_tokens: number;
	request_count: number;
}

export interface UsageBySource {
	source: string; // web | api | system
	tokens: number;
	credited_cost: number;
	request_count: number;
}

export interface UsageSummary {
	found: boolean;
	total_credited_cost: number;
	lifetime_prompt_tokens: number;
	lifetime_completion_tokens: number;
	lifetime_request_count: number;
	month_credited_cost: number;
	week_credited_cost: number;
	quota_used: number;
	quota_max: number;
	quota_weekly_max: number;
	by_source: UsageBySource[];
}

export interface TimeseriesRow {
	bucket: string;
	source: string;
	total_tokens: number;
	credited_cost: number;
	request_count: number;
	model_name?: string | null;
	api_key_id?: number | null;
	name?: string | null;
	key_prefix?: string | null;
	credited_cost_by_payer?: Partial<Record<BillingScope, number>>;
}

export interface ModelUsage {
	model_name: string;
	prompt_tokens: number;
	completion_tokens: number;
	total_tokens: number;
	credited_cost: number;
	request_count: number;
}

export interface KeyUsage {
	api_key_id: number;
	name: string | null;
	key_prefix: string | null;
	total_tokens: number;
	credited_cost: number;
	request_count: number;
	billing_scope?: BillingScope;
}

export interface ApiKey {
	id: number;
	name: string;
	key_prefix: string;
	scopes: string[];
	is_active: boolean;
	last_used_at: string | null;
	created_at: string | null;
	created_domain_id?: string | null;
	created_domain_name?: string | null;
	revoked_at: string | null;
	expires_at: string | null;
	owner_monthly_credit_limit: string | null;
	admin_monthly_credit_limit: string | null;
	system_monthly_credit_limit: string | null;
	effective_monthly_credit_limit: string | null;
	month_credited_cost: string;
	owner_weekly_credit_limit: string | null;
	system_weekly_credit_limit: string | null;
	effective_weekly_credit_limit: string | null;
	week_credited_cost: string;
}

export interface ApiKeyIssuancePolicy {
	monthly_credit_limit: string | null;
	weekly_credit_limit: string | null;
	allowed_scopes: string[];
	scope_capabilities: Record<string, string[]>;
}

/** by_source 목록에서 특정 소스의 항목(없으면 0 기본). */
export function sourceRow(by: readonly UsageBySource[], source: string): UsageBySource {
	return by.find((s) => s.source === source) ?? { source, tokens: 0, credited_cost: 0, request_count: 0 };
}

/** Usage path for the selected view; the default view sends no scope. */
export function usagePath(path: string, view: UsageView): string {
	return view === 'self' ? path : `${path}${path.includes('?') ? '&' : '?'}scope=domain`;
}

/** Lumen refuses the domain view once live domain-manager authority is gone. */
export function domainViewDenied(cause: unknown): boolean {
	return cause instanceof ApiError && cause.status === 403 && (cause.code ?? cause.message) === 'domain_manager_required';
}

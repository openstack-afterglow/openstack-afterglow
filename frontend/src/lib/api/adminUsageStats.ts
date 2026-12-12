import { intlLocale } from '$lib/i18n/runtime.svelte';
import { adminIdentityLabel } from '$lib/utils/adminIdentityLabel';
import type { CreditPolicy, UserQuota } from './chatQuotas';
import type { DomainPool } from './chatDomainBilling';

/** Periods Lumen's administrator usage views accept; `month` is the calendar month the quotas count. */
export const USAGE_PERIODS = ['month', '7d', '30d', '90d'] as const;
export type UsagePeriod = (typeof USAGE_PERIODS)[number];
export const USAGE_SORTS = ['cost', 'tokens', 'requests'] as const;
export type UsageSort = (typeof USAGE_SORTS)[number];

/** Lumen reports a service key as a user row; its identity is the key, never a person. */
export interface ServiceKeyIdentity {
	api_key_id: number;
	name: string | null;
	key_prefix: string | null;
	owner_domain_id: string | null;
	is_active: boolean;
}

export interface UsageVolume {
	prompt_tokens: number;
	completion_tokens: number;
	total_tokens: number;
	request_count: number;
	credited_cost: number;
	raw_cost: number;
	/** Part of `credited_cost` paid from a domain credit pool rather than a personal wallet. */
	domain_credited_cost: number;
}

/** `not_found` is a user Keystone no longer has; `unavailable` means the lookup failed, never that the user is gone. */
export type IdentityStatus = 'resolved' | 'not_found' | 'unavailable';

export interface UserUsageItem extends UsageVolume {
	user_id: string;
	user_name: string | null;
	user_email?: string | null;
	/** The user's own Keystone domain, which can differ from the domains they used Lumen in. */
	user_domain_id?: string | null;
	user_domain_name?: string | null;
	user_enabled?: boolean | null;
	identity_status?: IdentityStatus;
	kind: 'user' | 'service_key';
	domain_ids: string[];
	service_key: ServiceKeyIdentity | null;
	conversation_count: number;
	web_request_count?: number;
	api_request_count?: number;
	/** API keys this actor's requests used in the period; a personal key belongs to its owner, not to a domain. */
	api_keys?: { api_key_id: number; name: string | null; key_kind: 'personal' | 'service' | null; request_count: number }[];
	last_used_at: string | null;
	/** Null for a service key: its limits belong to the owning domain, not to a personal wallet. */
	quota: UserQuota | null;
}

export interface UserUsageResponse {
	period: UsagePeriod;
	since: string;
	domain_id: string | null;
	sort: UsageSort;
	default_monthly_credit_limit: string | null;
	credit_policy: CreditPolicy;
	totals: UsageVolume & { active_users: number };
	items: UserUsageItem[];
	has_more: boolean;
}

export interface DomainUsageItem extends UsageVolume {
	/** Null groups rows written before Lumen recorded a domain. */
	domain_id: string | null;
	active_users: number;
	active_service_keys: number;
	/** For `domain_id: null`: personal API key usage (owner's wallet) or rows from before domains were recorded. */
	unattributed?: 'personal_key' | 'legacy' | null;
	pool: DomainPool | null;
}

export interface DomainUsageResponse {
	period: UsagePeriod;
	since: string;
	items: DomainUsageItem[];
}

export function userUsagePath(options: { period: UsagePeriod; domainId?: string; sort?: UsageSort; limit?: number; offset?: number }): string {
	const params = new URLSearchParams({ period: options.period, sort: options.sort ?? 'cost', limit: String(options.limit ?? 25) });
	if (options.domainId) params.set('domain_id', options.domainId);
	if (options.offset) params.set('offset', String(options.offset));
	return `/api/v1/chat/admin/stats/user-usage?${params}`;
}

export function domainUsagePath(period: UsagePeriod): string {
	return `/api/v1/chat/admin/stats/domain-usage?${new URLSearchParams({ period })}`;
}

/** A person by name (else email) and short id; a service key by its name, falling back to its visible prefix. */
export function usageActorLabel(item: Pick<UserUsageItem, 'user_id' | 'user_name' | 'user_email' | 'kind' | 'service_key'>): string {
	if (item.kind === 'service_key') {
		const key = item.service_key;
		return key?.name?.trim() || (key?.key_prefix ? `${key.key_prefix}…` : `#${key?.api_key_id ?? item.user_id}`);
	}
	return adminIdentityLabel(item.user_name?.trim() || item.user_email, item.user_id);
}

export function formatCount(value: number): string {
	return (value ?? 0).toLocaleString(intlLocale());
}

export function formatCredits(value: number): string {
	return (value ?? 0).toLocaleString(intlLocale(), { maximumFractionDigits: 2 });
}

export function formatUsd(value: number): string {
	return `$${(value ?? 0).toFixed(4)}`;
}

/** Share of a limit used, or null when there is no positive limit. */
export function limitPercent(used: number, limit: string | null): number | null {
	if (limit === null || !(Number(limit) > 0)) return null;
	return Math.round((used / Number(limit)) * 100);
}

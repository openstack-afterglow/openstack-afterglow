import { get } from 'svelte/store';
import { t } from '$lib/i18n/ns/chat-settings';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import { auth, logoutInProgress } from '$lib/stores/auth';
import { personalWorkspace } from '$lib/stores/personalWorkspace';
import { authDisplayContext } from '$lib/stores/authDisplayContext';
import { api } from './client';
import { isCreditInput } from './chatQuotas';
import type { ApiKey, ApiKeyIssuancePolicy } from './chatUsage';
import type { ChatUsage } from './chatTree';

// Display names only. Lumen's issuance policy decides which scopes are offered.
const modelKeyScopeLabels = {
	'models:read': 'apiKeys.scope.models',
	'compat:completions:write': 'apiKeys.scope.chat',
	'embeddings:write': 'apiKeys.scope.embeddings',
	'compat:images:write': 'apiKeys.scope.images',
	'compat:audio:write': 'apiKeys.scope.audio',
	'native:audio:write': 'apiKeys.scope.audio',
	'compat:realtime:write': 'apiKeys.scope.realtime',
	'decisions:write': 'apiKeys.scope.decisions'
} as const;

export function modelKeyScopeLabel(scope: string): string {
	return Object.hasOwn(modelKeyScopeLabels, scope) ? t(modelKeyScopeLabels[scope as keyof typeof modelKeyScopeLabels]) : scope;
}

export async function readKeyIssuancePolicy(token: string, projectId: string): Promise<ApiKeyIssuancePolicy> {
	const policy = await api.get<ApiKeyIssuancePolicy>(`${lumenBrowserPath}/api-keys/issuance-policy`, token, projectId, { refresh: true });
	if (policy.monthly_credit_limit !== null && !isCreditInput(policy.monthly_credit_limit)) throw new Error('Invalid credit limit');
	if (!Array.isArray(policy.allowed_scopes) || !policy.scope_capabilities
		|| policy.allowed_scopes.some((scope) => typeof scope !== 'string' || !Array.isArray(policy.scope_capabilities[scope]))) {
		throw new Error('Invalid scope policy');
	}
	return policy;
}

/** Manager-only: scopes service-key creation accepts, independent of the manager's own project role. */
export async function readServiceKeyIssuancePolicy(token: string, projectId: string): Promise<{ allowed: string[]; defaults: string[] }> {
	const policy = await api.get<{ allowed_scopes: unknown; default_scopes?: unknown }>(`${lumenBrowserPath}/service-keys/issuance-policy`, token, projectId, { cache: 'no-store', suppressAuthRedirect: true });
	const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every((scope) => typeof scope === 'string');
	if (!strings(policy?.allowed_scopes)) throw new Error('Invalid service key scope policy');
	const allowed = policy.allowed_scopes;
	// Defaults are a suggestion; never preselect a scope creation would reject.
	return { allowed, defaults: strings(policy.default_scopes) ? policy.default_scopes.filter((scope) => allowed.includes(scope)) : [] };
}

export interface ServiceKey extends ApiKey {
	key_kind: 'service';
	owner_domain_id: string;
	created_by_user_id: string | null;
	created_by_user_name: string | null;
}

export interface MemberApiKey extends ApiKey {
	key_kind: 'personal';
	owner_domain_id: null;
	owner_user_id: string;
	owner_user_name: string | null;
	created_by_user_id: string;
}

export function readMemberKeys(token: string, projectId: string): Promise<MemberApiKey[]> {
	return api.get<MemberApiKey[]>(`${lumenBrowserPath}/service-keys/member-keys`, token, projectId, { cache: 'no-store', suppressAuthRedirect: true });
}

export interface DomainPool {
	domain_id: string;
	balance_credits: string;
	reserved_credits: string;
	monthly_used_credits: string;
	manager_monthly_limit_credits: string | null;
	admin_ceiling_credits: string | null;
	is_active: boolean;
}

export interface ServiceKeyInventory {
	items: ServiceKey[];
	next_before_id: number | null;
}

export const lumenBrowserPath = '/api/v1/chat';

export function currentBillingSession(key: string, role: 'manager' | 'admin') {
	const scope = get(authDisplayContext);
	const state = get(auth);
	if (!scope.ready || scope.key !== key || get(logoutInProgress) || !state.token || !state.projectId || !state.domainId || !state.userId) return null;
	if (!(role === 'manager' ? state.isDomainManager : state.isSystemAdmin)) return null;
	return { token: state.token, projectId: state.projectId, domainId: state.domainId, userId: state.userId };
}

const creditInput = /^\d{1,10}(\.\d{1,8})?$/;

export function validDomainCredit(value: string, positive = false): boolean {
	return creditInput.test(value) && (!positive || /[1-9]/.test(value));
}

// Compare the same eight fractional digits as the upstream decimal contract.
export function exceedsDomainCeiling(value: string, ceiling: string | null): boolean {
	if (ceiling === null) return false;
	const scaled = (decimal: string) => {
		const [whole, fraction = ''] = decimal.split('.');
		return BigInt(whole + fraction.padEnd(8, '0'));
	};
	return scaled(value) > scaled(ceiling);
}

export function displayDomainCredit(value: string | number | null | undefined): string {
	if (value == null || !Number.isFinite(Number(value))) return t('domainBilling.unavailable');
	return new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 8 }).format(value as number | `${number}`);
}

export interface CurrentDomainPool {
	balance_credits: string | number | null | undefined;
	reserved_credits: string | number | null | undefined;
	monthly_used_credits: string | number | null | undefined;
	effective_monthly_limit_credits: string | number | null | undefined;
	is_active?: boolean;
	/** Older Lumen: the summary's quota fields describe this pool instead of the caller. */
	legacy: boolean;
}

/**
 * The caller's current domain pool from a usage summary. Lumen's `domain_pool` is shown to every
 * member regardless of who paid; older Lumen only carried pool fields on a domain-billed summary.
 */
export function currentDomainPool(usage: ChatUsage | null | undefined, domainId: string | null | undefined): CurrentDomainPool | null {
	if (!usage || !domainId) return null;
	if (usage.domain_pool !== undefined) {
		const pool = usage.domain_pool;
		// A domain without a pool (the personal domain included) has no balance to show.
		if (!pool?.exists || pool.domain_id !== domainId) return null;
		// `funded` means active with a positive balance. An unfunded pool that still holds credits
		// is inactive; the domain view reports the flag directly.
		const domainView = usage.billing_scope === 'domain' && usage.payer_domain_id === domainId;
		const inactive = !pool.funded && Number(pool.balance_credits) > 0;
		return { ...pool, is_active: domainView && usage.is_active !== undefined ? usage.is_active : inactive ? false : undefined, legacy: false };
	}
	if (usage.billing_scope !== 'domain' || usage.payer_domain_id !== domainId) return null;
	return {
		balance_credits: usage.balance_credits,
		reserved_credits: usage.reserved_credits,
		monthly_used_credits: usage.monthly_used_credits,
		effective_monthly_limit_credits: usage.effective_monthly_limit_credits,
		is_active: usage.is_active,
		legacy: true,
	};
}

export function domainBillingCode(body: Record<string, unknown>): string | undefined {
	const candidates = [body.code, body.detail, body.error];
	for (const candidate of candidates) {
		const value = candidate && typeof candidate === 'object' && 'code' in candidate ? candidate.code : candidate;
		if (typeof value === 'string' && Object.hasOwn(billingErrors, value)) return value;
	}
}

const billingErrors = {
	domain_credit_insufficient: 'domainBilling.insufficient',
	domain_credit_limit_exceeds_ceiling: 'domainBilling.overCeiling',
	domain_credit_balance_overflow: 'domainBilling.balanceOverflow',
	idempotency_key_reused_with_different_intent: 'domainBilling.topupConflict'
} as const;

export function domainBillingErrorMessage(cause: unknown): string | undefined {
	if (cause && typeof cause === 'object') {
		if ('code' in cause && typeof cause.code === 'string' && Object.hasOwn(billingErrors, cause.code)) {
			return t(billingErrors[cause.code as keyof typeof billingErrors]);
		}
		cause = 'message' in cause ? cause.message : undefined;
	}
	if (typeof cause !== 'string' || !Object.hasOwn(billingErrors, cause)) return;
	return t(billingErrors[cause as keyof typeof billingErrors]);
}

const domainCreditInsufficient = 'domain_credit_insufficient';

/** Lumen reports an unfunded or exhausted domain pool as this code, at any HTTP status or as a run error code. */
export function isDomainCreditInsufficient(cause: unknown): boolean {
	if (typeof cause === 'string') return cause.trim() === domainCreditInsufficient;
	if (!cause || typeof cause !== 'object') return false;
	if ('code' in cause && cause.code === domainCreditInsufficient) return true;
	return 'message' in cause && typeof cause.message === 'string' && cause.message.trim() === domainCreditInsufficient;
}

/** Dashboard chat and Studio guidance: the Personal domain has no pool; organizations need a top-up. */
export function dashboardCreditMessage(cause: unknown): string | undefined {
	if (!isDomainCreditInsufficient(cause)) return;
	return t(get(personalWorkspace) ? 'dashboardChat.personalUnavailable' : 'dashboardChat.organizationCreditInsufficient');
}

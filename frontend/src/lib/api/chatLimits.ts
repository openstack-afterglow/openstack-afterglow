/** Lumen usage rates, credit limits and the codes of refused calls. Lumen owns every number here. */
import { t } from '$lib/i18n/ns/chat-limits';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import { usagePath, type UsageView } from './chatUsage';

export type RateWindow = 'hour' | 'day' | 'month';
export type LimitKind = 'api_key_monthly' | 'api_key_weekly' | 'user_monthly' | 'user_weekly' | 'domain_monthly';

export interface RateCounters {
	/** Every outcome, refused calls included. */
	requests: number;
	/** Refused by a Lumen limit or by the provider. */
	limited: number;
	errors: number;
	input_tokens: number;
	cached_input_tokens: number;
	output_tokens: number;
}

export interface RateBucket {
	start: string;
	requests: number;
	success: number;
	lumen_limited: number;
	provider_limited: number;
	errors: number;
	input_tokens: number;
	cached_input_tokens: number;
	output_tokens: number;
}

export interface ModelRate {
	model: string;
	requests: number;
	limited: number;
	errors: number;
	input_tokens: number;
	output_tokens: number;
}

export interface UsageLimit {
	kind: LimitKind;
	api_key_id: number | null;
	label: string | null;
	used: number;
	reserved: number;
	limit: number | null;
	unit: 'credits';
	resets_at: string | null;
	blocked: boolean;
}

export interface ProviderQuota {
	limit: number | null;
	remaining: number | null;
	resets_at: string | null;
}

/** Organization-wide at the provider: every user's calls draw from the same allowance. */
export interface ProviderLimit {
	provider: string;
	model: string;
	observed_at: string;
	requests: ProviderQuota | null;
	input_tokens: ProviderQuota | null;
	output_tokens: ProviderQuota | null;
	tokens: ProviderQuota | null;
}

export interface UsageRates {
	generated_at: string;
	window: RateWindow;
	bucket: 'minute' | 'hour' | 'day';
	view: UsageView;
	current: Record<'minute' | 'hour' | 'day', RateCounters>;
	peak: { rpm: number; tpm: number; at: string | null };
	series: RateBucket[];
	models: ModelRate[];
	limits: UsageLimit[];
	request_limits: { rpm: number | null; tpm: number | null; enforced: boolean };
	provider_limits: ProviderLimit[];
	history_starts_at: string | null;
}

export const RATES_VIEW_HREF = '/dashboard/chat/settings?section=usage&view=rates';

export function ratesPath(window: RateWindow, view: UsageView = 'self', filters: { apiKeyId?: string; model?: string } = {}): string {
	const query = new URLSearchParams({ window });
	if (filters.apiKeyId) query.set('api_key_id', filters.apiKeyId);
	if (filters.model) query.set('model', filters.model);
	return usagePath(`/api/v1/chat/usage/rates?${query}`, view);
}

/** An older Lumen has no rates route; every surface built on it stays hidden. */
export function ratesRouteMissing(cause: unknown): boolean {
	return !!cause && typeof cause === 'object' && 'status' in cause && cause.status === 404;
}

/** Reject a body that is not the rates contract instead of rendering invented zeroes. */
export function parseUsageRates(value: unknown): UsageRates {
	const rates = value as UsageRates | null | undefined;
	if (!rates || typeof rates !== 'object' || !rates.current?.minute || !rates.current.hour || !rates.current.day || !rates.peak
		|| !Number.isFinite(Date.parse(rates.generated_at))
		|| ![rates.series, rates.models, rates.limits, rates.provider_limits].every(Array.isArray)) {
		throw new Error('Invalid usage rates response');
	}
	// Credits are decimals elsewhere in Lumen; keep sums numeric even if one arrives as text.
	const limits = rates.limits.map((entry) => ({
		...entry, used: Number(entry.used), reserved: Number(entry.reserved), limit: entry.limit === null ? null : Number(entry.limit)
	}));
	return { ...rates, limits };
}

/** Settled plus reserved credits as a share of the limit: the sum Lumen compares before a call. */
export function limitPercent(entry: UsageLimit): number | null {
	return entry.limit !== null && entry.limit > 0 ? ((entry.used + entry.reserved) / entry.limit) * 100 : null;
}

export function limitRemaining(entry: UsageLimit): number | null {
	return entry.limit === null ? null : Math.max(0, entry.limit - entry.used - entry.reserved);
}

/** Provider allowances refill within minutes, so an older observation no longer describes the present. */
export const PROVIDER_STALE_MS = 5 * 60_000;

export function providerObservationStale(observedAt: string, now: number): boolean {
	const observed = Date.parse(observedAt);
	return !Number.isFinite(observed) || now - observed > PROVIDER_STALE_MS;
}

export function formatLimitTime(iso: string): string {
	return new Date(iso).toLocaleString(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' });
}

const limitLabels = {
	api_key_monthly: 'limits.kind.apiKeyMonthly',
	api_key_weekly: 'limits.kind.apiKeyWeekly',
	user_monthly: 'limits.kind.userMonthly',
	user_weekly: 'limits.kind.userWeekly',
	domain_monthly: 'limits.kind.domainMonthly'
} as const;

export function limitLabel(kind: string): string {
	return Object.hasOwn(limitLabels, kind) ? t(limitLabels[kind as LimitKind]) : kind;
}

const refusalKinds = {
	api_key_monthly_limit: 'api_key_monthly',
	api_key_weekly_limit: 'api_key_weekly',
	user_monthly_limit: 'user_monthly',
	user_weekly_limit: 'user_weekly',
	domain_credit_insufficient: 'domain_monthly',
	provider_rate_limited: null
} as const satisfies Record<string, LimitKind | null>;

export type RefusalCode = keyof typeof refusalKinds;

export interface LimitRefusal {
	code: RefusalCode;
	resetsAt?: string;
	retryAfterSeconds?: number;
}

function refusalCode(value: unknown): RefusalCode | undefined {
	return typeof value === 'string' && Object.hasOwn(refusalKinds, value.trim()) ? value.trim() as RefusalCode : undefined;
}

/** Decode only the documented code, reset time and headers; upstream text is never kept. */
export function decodeLimitRefusal(body: unknown, headers: Headers): LimitRefusal | undefined {
	const record = body && typeof body === 'object' ? body as Record<string, unknown> : {};
	const parts = [record, record.detail, record.error];
	const code = parts.map((part) => refusalCode(part && typeof part === 'object' && 'code' in part ? part.code : part)).find(Boolean)
		?? (headers.get('X-Lumen-Limit-Source') === 'provider' ? 'provider_rate_limited' : undefined);
	if (!code) return undefined;
	const reset = parts.map((part) => part && typeof part === 'object' && 'resets_at' in part ? part.resets_at : undefined)
		.find((value): value is string => typeof value === 'string' && Number.isFinite(Date.parse(value)));
	const retryAfter = headers.get('Retry-After') ?? '';
	return {
		code,
		...(reset ? { resetsAt: reset } : {}),
		...(/^\d{1,6}$/.test(retryAfter) ? { retryAfterSeconds: Number(retryAfter) } : {})
	};
}

/** The refusal carried by a chat error, a run error code or a bare code string. */
export function limitRefusal(cause: unknown): LimitRefusal | undefined {
	if (!cause || typeof cause !== 'object') {
		const code = refusalCode(cause);
		return code && { code };
	}
	if ('refusal' in cause && cause.refusal) return cause.refusal as LimitRefusal;
	const code = refusalCode('code' in cause ? cause.code : undefined) ?? refusalCode('message' in cause ? cause.message : undefined);
	return code && { code };
}

export function limitRefusalMessage({ code, resetsAt, retryAfterSeconds }: LimitRefusal): string {
	const kind = refusalKinds[code];
	if (kind === null) {
		return `${t('chat.provider')} ${retryAfterSeconds ? t('chat.retryAfter', { seconds: retryAfterSeconds }) : t('chat.retryLater')}`;
	}
	const refused = t('chat.refused', { limit: limitLabel(kind) });
	return resetsAt ? `${refused} ${t('chat.resets', { time: formatLimitTime(resetsAt) })}` : refused;
}

/**
 * The reset time of the limit behind a refusal that did not carry one, such as a failed run event.
 * The limit need not be blocked: a call is also refused when its own hold exceeds what remains.
 */
export function refusalResetTime(code: RefusalCode, limits: readonly UsageLimit[]): string | undefined {
	const kind = refusalKinds[code];
	return limits.find((entry) => entry.kind === kind && entry.resets_at)?.resets_at ?? undefined;
}

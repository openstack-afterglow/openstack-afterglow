import type { BookingQuotaUsage } from '$lib/types/gpuReservation';

export interface ProviderEntryTicket {
	entry_token: string;
	domain_id: string;
	action: 'connect' | 'create';
	email: string;
	username?: string;
	transfer_existing?: boolean;
}

/** A verified provider identity without an account; the email and username are fixed by the provider. */
export interface ProviderSignupTicket {
	signup_ticket: string;
	domain_id: string;
	email: string;
	username: string;
	provider_name: string;
	expires_in: number;
}

export function decodeSecondFactorTickets(body: unknown, code?: string): { secondFactorTicket?: string; enrolmentTicket?: string } {
	if (!body || typeof body !== 'object') return {};
	const root = body as Record<string, unknown>;
	const payload = typeof root.code !== 'string' && root.detail && typeof root.detail === 'object'
		? root.detail as Record<string, unknown> : root;
	const ticket = (value: unknown) => typeof value === 'string' && value.trim() ? value : undefined;
	if (code === 'second_factor_required' || code === 'second_factor_invalid') return { secondFactorTicket: ticket(payload.second_factor_ticket) };
	if (code === 'second_factor_enrolment_required') return { enrolmentTicket: ticket(payload.enrolment_ticket) };
	return {};
}

/** Decode only the bounded callback metadata; bearer tickets never become error text. */
export function decodeProviderCallbackError(body: unknown): {
	code?: string;
	linkTicket?: { link_token: string; domain_id: string };
	entryTicket?: ProviderEntryTicket;
	signupTicket?: ProviderSignupTicket;
} {
	if (!body || typeof body !== 'object') return {};
	const root = body as Record<string, unknown>;
	const nested = root.detail && typeof root.detail === 'object' ? root.detail as Record<string, unknown> : null;
	const code = typeof root.code === 'string' ? root.code : typeof nested?.code === 'string' ? nested.code : undefined;
	const payload = typeof root.code === 'string' ? root : nested ?? root;
	const nonempty = (value: unknown): value is string => typeof value === 'string' && !!value.trim();
	if (code === 'account_link_required' && nonempty(payload.link_token) && nonempty(payload.domain_id)) {
		return { code, linkTicket: { link_token: payload.link_token, domain_id: payload.domain_id } };
	}
	if (code === 'account_entry_required' && nonempty(payload.entry_token) && nonempty(payload.domain_id)
		&& nonempty(payload.email) && (payload.action === 'connect' || payload.action === 'create')
		&& (payload.action !== 'connect' || nonempty(payload.username))
		&& (payload.transfer_existing === undefined || typeof payload.transfer_existing === 'boolean')) {
		return { code, entryTicket: {
			entry_token: payload.entry_token, domain_id: payload.domain_id, action: payload.action, email: payload.email,
			...(nonempty(payload.username) ? { username: payload.username } : {}),
			...(typeof payload.transfer_existing === 'boolean' ? { transfer_existing: payload.transfer_existing } : {}),
		} };
	}
	if (code === 'account_signup_required' && nonempty(payload.signup_ticket) && nonempty(payload.domain_id)
		&& nonempty(payload.email) && nonempty(payload.username)) {
		return { code, signupTicket: {
			signup_ticket: payload.signup_ticket, domain_id: payload.domain_id, email: payload.email, username: payload.username,
			provider_name: nonempty(payload.provider_name) ? payload.provider_name : '',
			expires_in: typeof payload.expires_in === 'number' && payload.expires_in > 0 ? payload.expires_in : 0,
		} };
	}
	return { code };
}

/** Lumen's 409 `image_pricing_not_ready` rejection: the write was refused atomically. */
export interface ImagePricingNotReady {
	reason: string | null;
	unsupported_variants: string[];
}

export function decodeImagePricingNotReady(body: unknown): ImagePricingNotReady | undefined {
	if (!body || typeof body !== 'object' || !('detail' in body)) return undefined;
	const detail = body.detail;
	if (!detail || typeof detail !== 'object' || !('code' in detail) || detail.code !== 'image_pricing_not_ready') return undefined;
	const reason = 'reason' in detail && typeof detail.reason === 'string' ? detail.reason : null;
	const variants = 'unsupported_variants' in detail && Array.isArray(detail.unsupported_variants) ? detail.unsupported_variants : [];
	return { reason, unsupported_variants: variants.filter((value): value is string => typeof value === 'string') };
}

/** Decode only the fields of our booking quota refusal, not arbitrary server detail. */
export function decodeBookingQuota(body: unknown): BookingQuotaUsage | undefined {
	if (!body || typeof body !== 'object' || !('detail' in body) || !body.detail || typeof body.detail !== 'object') return;
	const detail = body.detail as Record<string, unknown>;
	const count = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
	const time = (value: unknown): value is string | null => value === null || (typeof value === 'string' && Number.isFinite(Date.parse(value)));
	if (detail.code !== 'gpu_booking_quota_exceeded' || !count(detail.used) || !count(detail.limit)
		|| !time(detail.next_release_at) || !time(detail.next_available_at)) return;
	return { used: detail.used, limit: detail.limit, next_release_at: detail.next_release_at, next_available_at: detail.next_available_at };
}

export class ApiError extends Error {
	status: number;
	declare readonly secondFactorTicket?: string;
	declare readonly enrolmentTicket?: string;
	/** Stable JSON `code`, including known signup-approval codes returned as HTTP 403 `detail`. */
	code?: string;

	constructor(status: number, message: string, code?: string, public linkTicket?: { link_token: string; domain_id: string }, public entryTicket?: ProviderEntryTicket, public imagePricingNotReady?: ImagePricingNotReady, public signupTicket?: ProviderSignupTicket, tickets?: ReturnType<typeof decodeSecondFactorTickets>, public bookingQuota?: BookingQuotaUsage) {
		super(message);
		this.status = status;
		this.code = code;
		// Non-enumerable: tickets are available to the flow, not generic error serialization.
		Object.defineProperties(this, { secondFactorTicket: { value: tickets?.secondFactorTicket }, enrolmentTicket: { value: tickets?.enrolmentTicket } });
	}
}

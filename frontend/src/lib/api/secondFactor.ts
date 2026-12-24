import { t } from '$lib/i18n/ns/domain-auth';
import { ApiError } from './errors';

export const providerSecondFactor = '/api/v1/auth/providers/second-factor';
export const profileSecondFactor = '/api/v1/profile/second-factor';
export const secondFactorRequest = { cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false } as const;

export interface SecondFactorStatus {
	state: 'none' | 'pending' | 'active';
	required: boolean;
	ready: boolean;
	enforced: boolean;
	operator_rules: boolean;
	stray_credentials: number;
	recovery_codes_remaining: number;
}

export interface SecondFactorSetup {
	secret: string;
	otpauth_uri: string;
	expires_in: number;
}

export interface SecondFactorRecovery {
	recovery_codes: string[];
	login_required?: boolean;
}

export const secondFactorCode = (cause: unknown) => cause instanceof ApiError
	? cause.status === 429 ? 'second_factor_limited' : cause.code
	: undefined;

const messages: Record<string, Parameters<typeof t>[0]> = {
	second_factor_invalid: 'secondFactor.error.invalid',
	second_factor_limited: 'secondFactor.error.limited',
	second_factor_not_ready: 'secondFactor.error.notReady',
	second_factor_unavailable: 'secondFactor.error.unavailable',
	second_factor_ticket_invalid: 'secondFactor.error.ticket',
	second_factor_setup_expired: 'secondFactor.error.expired',
	second_factor_required_for_admin: 'secondFactor.required',
	second_factor_enrolment_required: 'secondFactor.required',
	second_factor_rules_conflict: 'secondFactor.error.rules',
	second_factor_exempt: 'secondFactor.error.exempt',
	second_factor_self_reset: 'secondFactor.error.selfReset',
};

export function secondFactorMessage(cause: unknown): string {
	return t(messages[secondFactorCode(cause) ?? ''] ?? 'secondFactor.error.unavailable');
}

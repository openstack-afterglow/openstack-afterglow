export interface EnrollmentPolicyWrite {
	revision: number;
	public_signup_enabled: boolean;
	public_signup_button_visible: boolean;
	approval_mode: 'auto' | 'admin';
	/** Sparse native quota keys. Omission retains the native default; -1 is unlimited. */
	personal_quotas: Record<string, number>;
	/** Exact addresses or `@domain` entries; an empty list adds no restriction. */
	allowed_signup_emails: string[];
}

export interface EnrollmentPolicy extends EnrollmentPolicyWrite {
	quota_fields: Record<string, string[]>;
	defaults_future_only: true;
	smtp_configured: boolean;
	personal_quota_source?: 'administrator' | 'source_defaults';
	source_default_personal_quotas?: Record<string, number>;
}

export interface SignupOptions {
	signup_enabled: boolean;
	signup_button_visible: boolean;
	smtp_configured: boolean;
	recovery_enabled: boolean;
}

export type SignupRequestStatus = 'pending' | 'approved' | 'rejected' | 'consumed';
export type SignupRequestFilter = Exclude<SignupRequestStatus, 'consumed'> | 'all';

/** The review response has no mail delivery receipt and creates no native account. */
export interface SignupRequest {
	id: string;
	source: 'email' | 'oidc' | 'github';
	email: string;
	domain_id: string | null;
	provider_id: string | null;
	status: SignupRequestStatus;
	created_at: string;
	reviewed_at: string | null;
	reviewed_by_user_id: string | null;
	/** Administrator-approved OIDC signup only. `requested` means no account exists yet; approval creates it. */
	username?: string | null;
	user_id?: string | null;
	account_state?: string | null;
	mailbox_verified_at?: string | null;
	consumed_at?: string | null;
	/** Present only in an approval response: whether the applicant was told by mail. */
	notification?: 'sent' | 'failed';
}

export interface SignupRequestPage {
	items: SignupRequest[];
	next_cursor: string | null;
}

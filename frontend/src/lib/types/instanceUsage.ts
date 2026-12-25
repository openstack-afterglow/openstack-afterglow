export type UsageExpiryAction = 'shelve' | 'delete' | 'warn';

export const USAGE_STATES = ['active', 'blocked', 'shelve_requested', 'offload_requested', 'stop_requested',
	'volume_flags_requested', 'volumes_ready', 'delete_requested', 'complete', 'unknown'] as const;
export type UsageState = typeof USAGE_STATES[number];

export interface UsageScheduleRequest {
	expires_at: string | null;
	expiry_action: UsageExpiryAction;
	delete_volumes: boolean;
	reason: string;
}

export interface UsageScheduleInfo extends UsageScheduleRequest {
	instance_id: string;
	/** null: the instance never expires (resident GPU instances). */
	expires_at: string | null;
	starts_at: string;
	revision: string;
	state: UsageState;
	source: 'created' | 'adopted' | 'gpu-reservation';
	last_error: string | null;
	extended_at?: string | null;
	extended_by?: string | null;
	instance_name?: string;
	server_name?: string;
	/** The server is offloaded: Nova accepts no metadata write until it is restored. */
	archived?: boolean;
}

export interface UsageExtensionPolicy {
	domain_id: string;
	review_required: boolean;
	revision: string;
	can_manage: boolean;
}

export interface UsageExtensionRequest {
	id: string;
	domain_id: string;
	project_id: string;
	instance_id: string;
	instance_name: string | null;
	requested_by: string;
	requested_at: string;
	expires_at: string;
	reason: string;
	schedule_revision: string;
	policy_revision: string;
	revision: string;
	approval: 'domain' | 'system' | 'none';
	status: 'pending' | 'deferred' | 'applying' | 'approved' | 'rejected' | 'stale' | 'uncertain' | 'instance_deleted';
	reviewed_by: string | null;
	reviewed_at: string | null;
	can_review: boolean;
}

export interface UsageExtensionPage {
	items: UsageExtensionRequest[];
	next_cursor: string | null;
}

export interface UsageExtensionPending {
	status: 'pending' | 'deferred';
	request: UsageExtensionRequest;
	schedule: UsageScheduleInfo;
}

/** Tab-local form values; never persisted to browser storage. */
export interface UsageScheduleDraft {
	expiresLocal: string;
	defaultExpiresAt: string;
	expiryAction: UsageExpiryAction;
	deleteVolumes: boolean;
	reason: string;
}

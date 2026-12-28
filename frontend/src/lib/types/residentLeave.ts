import type { DisconnectStep, ResidentManagement } from './gpuReservation';

/** One thing the server says it removed or kept. */
export interface LeaveItem { what: string; name: string | null; path?: string }

export type ManagementReason = 'named' | 'existing' | 'shared' | 'other_keys';

export interface LeaveReport {
	removed: LeaveItem[];
	kept: LeaveItem[];
	logins: string[] | null;
	management: 'delete' | 'keep' | 'gone' | null;
	reason: ManagementReason | null;
}

export interface DisconnectPreview {
	resident_id: string;
	kind: ResidentManagement;
	confirmation_name: string;
	disconnecting: boolean;
	reachable: boolean;
	error_code: string | null;
	can_abandon: boolean;
	blockers: string[];
	management_account: string;
	management: 'delete' | 'keep' | 'gone';
	management_reason: ManagementReason | null;
	accounts: string[];
	logins: string[] | null;
	login_user: string | null;
	needs_key: boolean;
	private_only: boolean;
	shared_volumes: boolean;
	packages: boolean;
	cleanup_command: string;
	bookings: { id: string; user: string | null; status: string; starts_at: string; ends_at: string; access_open: boolean }[];
}

export interface DisconnectStatus {
	state: 'running' | 'done' | 'none';
	error_code: string | null;
	name: string;
	step: DisconnectStep | null;
	report?: LeaveReport | null;
	abandoned?: boolean;
	server_missing?: boolean;
	cloud_left?: boolean;
	guest_cleanup_unverified?: boolean;
	ended_at?: string | null;
}

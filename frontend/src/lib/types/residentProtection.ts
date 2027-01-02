export interface RecoveryPointInfo {
	id: string;
	name: string | null;
	size: number | null;
	status: string | null;
	created_at: string | null;
	automatic: boolean;
	/** Backups only. */
	incremental?: boolean | null;
}

export interface BootVolume { id: string; name: string; size_gb: number }

/** What removing an instance keeps, and what the option to delete its boot disk would delete. */
export interface RemovalPreview {
	project_id: string;
	confirmation_name: string;
	can_delete_disk: boolean;
	kept_name: string | null;
	boot_volume: BootVolume | null;
	snapshots: RecoveryPointInfo[];
	backups: RecoveryPointInfo[];
	can_delete_instance: boolean;
	/** Why this person cannot delete a linked instance. */
	delete_blocker: string | null;
	/** The system disk is part of the server and goes with it. */
	local_disk: boolean;
}

export interface ProtectionLane {
	enabled: boolean;
	keep_daily: number;
	keep_weekly: number;
	keep_monthly: number;
	next_run_at: string | null;
	waiting: boolean;
	running: boolean;
	last_run_at: string | null;
	last_status: string | null;
	last_error_code: string | null;
}

export type ProtectionState = 'on' | 'paused' | 'off' | 'pending' | 'failed';

export interface ProtectionEntry {
	resident_id: string;
	name: string;
	project_id: string;
	status: string;
	state: ProtectionState;
	error_code: string | null;
	snapshot: ProtectionLane | null;
	backup: ProtectionLane | null;
}

export interface ProtectionOptions {
	defaults: { snapshot_daily: number; backup_weekly: number };
	window: { start: string; end: string; timezone: string };
}

export interface ProtectionOverview extends ProtectionOptions { residents: ProtectionEntry[] }

export interface ProtectionDetail extends ProtectionEntry, ProtectionOptions {
	boot_volume: BootVolume | null;
	snapshots: RecoveryPointInfo[];
	backups: RecoveryPointInfo[];
	points_available: boolean;
}

export interface QuotaRow {
	resource: 'snapshots' | 'gigabytes' | 'backups' | 'backup_gigabytes';
	/** null: unlimited. */
	limit: number | null;
	used: number;
	other_policies: number;
	needed: number;
	spare: number;
	fits: boolean;
}

export interface ProtectionPlan {
	projects: { project_id: string; rows: QuotaRow[]; fits: boolean }[];
	refused: { resident_id: string; name: string; error_code: string }[];
	fits: boolean;
}

export interface ProtectionResult { results: { resident_id: string; name: string; error_code: string | null }[] }

/** How many daily snapshots and weekly backups to keep. `consent`: the disk is copied while it is in use. */
export interface ProtectionChoice { snapshotDaily: number; backupWeekly: number; consent: boolean }

/** `body` goes into the request that creates an instance; without it nothing is scheduled. */
export interface ProtectionCreation {
	ready: boolean;
	body?: { snapshot_daily: number; backup_weekly: number; force: boolean };
}

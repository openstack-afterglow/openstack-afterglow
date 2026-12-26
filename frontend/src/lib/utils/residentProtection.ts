import { t } from '$lib/i18n/ns/gpu-protection';
import type { ProtectionChoice, ProtectionState } from '$lib/types/residentProtection';

/** What happened to a boot disk or its schedule. Codes without a text here are not about disks. */
export function residentDiskErrorText(code: string): string | undefined {
	switch (code.replace(/^gpu_resident_/, '')) {
		case 'removal_retrying': return t('error.removalRetrying');
		case 'removal_changed': return t('error.removalChanged');
		case 'removal_confirmation': return t('error.removalConfirmation');
		case 'instance_identity_unverified': return t('error.instanceUnverified');
		case 'disk_busy': return t('error.diskBusy');
		case 'disk_delete_pending': return t('error.diskDeletePending');
		case 'disk_delete_failed': return t('error.diskDeleteFailed');
		case 'disk_unproven': case 'protection_disk_unproven': return t('error.diskUnproven');
		case 'disk_snapshots_changed': return t('error.diskSnapshotsChanged');
		case 'disk_not_protected': return t('error.diskNotProtected');
		case 'disk_unavailable': case 'protection_unavailable': return t('error.diskUnavailable');
		case 'disk_linked': return t('error.diskLinked');
		case 'protection_quota': return t('error.quota');
		case 'protection_quota_unavailable': return t('error.quotaUnavailable');
		case 'protection_window_invalid': return t('error.windowInvalid');
		case 'protection_account': return t('error.account');
	}
}

/** Why the last scheduled run made no recovery point, or why the choice made at creation was not started. */
export function protectionRunErrorText(code: string): string {
	switch (code) {
		case 'quota': return t('error.runQuota');
		case 'account': return t('error.account');
		case 'rejected': return t('error.runRejected');
		case 'source': return t('error.runSource');
		case 'instance_changing': return t('error.runInstanceChanging');
		case 'disk_unproven': return t('error.diskUnproven');
		default: return t('error.runFailed');
	}
}

export function validChoice(choice: ProtectionChoice): boolean {
	return [choice.snapshotDaily, choice.backupWeekly].every(count => Number.isInteger(count) && count >= 0 && count <= 30)
		&& choice.snapshotDaily + choice.backupWeekly > 0;
}

export function choiceBody(choice: ProtectionChoice): { snapshot_daily: number; backup_weekly: number } {
	return { snapshot_daily: choice.snapshotDaily, backup_weekly: choice.backupWeekly };
}

export function protectionResultLabel(status: string | null): string {
	switch (status) {
		case 'available': return t('result.available');
		case 'error': return t('result.error');
		case 'skipped': return t('result.skipped');
		default: return t('result.unconfirmed');
	}
}

export function protectionStateLabel(state: ProtectionState): string {
	switch (state) {
		case 'on': return t('state.on');
		case 'paused': return t('state.paused');
		case 'pending': return t('state.pending');
		case 'failed': return t('state.failed');
		default: return t('state.off');
	}
}

export function protectionStateTone(state: ProtectionState): 'success' | 'warning' | 'danger' | 'neutral' {
	return state === 'on' ? 'success' : state === 'failed' ? 'danger' : state === 'paused' ? 'warning' : 'neutral';
}

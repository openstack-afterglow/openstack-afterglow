import { t } from '$lib/i18n/ns/gpu-leave';
import type { DisconnectStep, ResidentManagement } from '$lib/types/gpuReservation';
import type { LeaveItem, LeaveReport } from '$lib/types/residentLeave';

const DISCONNECT = 'gpu_resident_disconnect_';

/** What has to be settled first, and how. */
export function blockerText(code: string): string | undefined {
	switch (code) {
		case 'bookings': return t('blocker.bookings');
		case 'access_open': return t('blocker.access_open');
		case 'package_running': return t('blocker.package_running');
		case 'resizing': return t('blocker.resizing');
		case 'volumes': return t('blocker.volumes');
		case 'borrowed_volumes': return t('blocker.borrowed_volumes');
		case 'shared_volumes': return t('blocker.shared_volumes');
		case 'volume_running': return t('blocker.volume_running');
		case 'data_attached': return t('blocker.data_attached');
		case 'not_created': return t('blocker.not_created');
	}
}

/** Errors of the two ways to leave. Codes without a text here are not about them. */
export function leaveErrorText(code: string): string | undefined {
	switch (code) {
		case 'gpu_resident_delete_elsewhere': return t('error.delete_elsewhere');
		case 'gpu_resident_delete_other_project': return t('error.delete_other_project');
		case 'gpu_resident_delete_local_disk': return t('delete.localDisk');
	}
	if (!code.startsWith(DISCONNECT)) return;
	const key = code.slice(DISCONNECT.length);
	const blocker = blockerText(key);
	if (blocker) return blocker;
	switch (key) {
		case 'confirmation': return t('error.confirmation');
		case 'running': case 'finishing': return t('error.running');
		case 'no_login': return t('error.no_login');
		case 'no_login_account': return t('key.none');
		case 'login_refused': return t('error.login_refused');
		case 'login_remains': return t('error.login_remains');
		case 'account_busy': case 'apt_locked': return t('error.busy');
		case 'sshd_broken': case 'sshd_invalid': return t('error.sshd');
		case 'processes_remain': return t('error.processes_remain');
		default: return t('error.retrying');
	}
}

export function disconnectPosition(step: DisconnectStep | null | undefined, management?: ResidentManagement): { label: string; index: number; total: number } | null {
	if (!step) return null;
	// Nothing in a cloud belongs to an external server.
	const steps: DisconnectStep[] = management === 'external' ? ['clean', 'finish'] : ['clean', 'finish', 'cloud'];
	return { label: t(`step.${step}`), index: Math.max(steps.indexOf(step), 0) + 1, total: steps.length };
}

function removedText({ what, name }: LeaveItem): string {
	switch (what) {
		case 'account': return t('item.account', { name: name ?? '—' });
		case 'home': return t('item.home', { name: name ?? '—' });
		case 'sshd_config': case 'sshd_keys': return t('item.ssh');
		case 'fstab': case 'mount_directories': return t('item.mounts');
		case 'cluster': case 'cluster_config': case 'firewall': case 'shared_state': return t('item.shared');
		case 'package_holds': return t('item.holds');
		default: return t('item.records');
	}
}

function keptText({ what, name, path }: LeaveItem): string {
	const shown = name ?? '—';
	switch (what) {
		case 'home': return `${t('item.home', { name: shown })}: ${path ?? '—'}`;
		case 'home_left': return t('kept.home_left', { name: shown });
		case 'login_key': return t('kept.login_key', { name: shown });
		case 'mount_files': return t('kept.mount_files', { name: shown });
		case 'packages': return t('keeps.packages');
		case 'shared_packages': return t('kept.shared_packages', { name: shown.replaceAll(',', ', ') });
		case 'sshd_keys': return t('kept.sshd_keys');
		case 'cluster': return t('kept.cluster');
		case 'sudoers_rule': return t('kept.sudoers_rule', { name: shown });
		default: return t('kept.account', { name: shown });
	}
}

/** The report of the server in words. Several technical items can be one thing for a person. */
export function reportLines(report: LeaveReport, showFinalManagement = true): { removed: string[]; kept: string[] } {
	const removed = report.removed.map(removedText);
	const kept = report.kept.map(keptText);
	if (showFinalManagement && report.management === 'delete') removed.push(t('result.managementRemoved'));
	if (report.management === 'keep') {
		if (showFinalManagement) removed.push(t('result.keyRemoved'));
		if (report.reason) kept.unshift(t(`reason.${report.reason}`));
	}
	return { removed: [...new Set(removed)], kept: [...new Set(kept)] };
}

import { expect, it } from 'vitest';
import { t } from '$lib/i18n/ns/gpu-leave';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import type { LeaveReport } from '$lib/types/residentLeave';
import { reservationErrorCodeText } from '../gpuReservationErrors';
import { blockerText, disconnectPosition, leaveErrorText, reportLines } from '../residentLeave';
import { residentCanDelete, residentCanDisconnect } from '../residentStatus';

const resident: ResidentInstance = { resident_id: 'vm', name: 'lane', management: 'managed', gpu_profile: 'H100', gpu_count: 1, status: 'ready', ready: true };

it('names every thing that the server removed or kept, each only once', () => {
	const report: LeaveReport = {
		removed: [{ what: 'account', name: 'ag-alice' }, { what: 'sshd_config', name: null }, { what: 'sshd_keys', name: null }, { what: 'access_state', name: null }],
		kept: [{ what: 'home', name: 'ag-alice', path: '/home/afterglow-kept/ag-alice.1007' }, { what: 'shared_packages', name: 'ocfs2-tools,dlm' }],
		logins: ['person1'], management: 'keep', reason: 'other_keys',
	};
	const { removed, kept } = reportLines(report);
	expect(removed).toEqual([t('item.account', { name: 'ag-alice' }), t('item.ssh'), t('item.records'), t('result.keyRemoved')]);
	expect(kept).toEqual([
		t('reason.other_keys'), `${t('item.home', { name: 'ag-alice' })}: /home/afterglow-kept/ag-alice.1007`,
		t('kept.shared_packages', { name: 'ocfs2-tools, dlm' }),
	]);
	expect(reportLines({ ...report, management: 'delete', reason: null }).removed).toContain(t('result.managementRemoved'));
});

it('counts the steps that the kind of server has', () => {
	expect(disconnectPosition('finish', 'external')).toEqual({ label: t('step.finish'), index: 2, total: 2 });
	expect(disconnectPosition('cloud', 'managed')).toEqual({ label: t('step.cloud'), index: 3, total: 3 });
	expect(disconnectPosition(null)).toBeNull();
});

it.each(['bookings', 'access_open', 'package_running', 'resizing', 'volumes', 'borrowed_volumes', 'shared_volumes', 'volume_running', 'data_attached', 'not_created'])(
	'says what to do about %s, in the dialog and as an answer of the server', (code) => {
		expect(blockerText(code)).toBeTruthy();
		expect(reservationErrorCodeText(`gpu_resident_disconnect_${code}`)).toBe(blockerText(code));
	});

it('never shows a code', () => {
	for (const code of ['confirmation', 'running', 'finishing', 'no_login', 'no_login_account', 'login_refused', 'login_remains', 'sshd_broken', 'sshd_invalid', 'apt_locked', 'processes_remain', 'guest_failed', 'something_new']) {
		expect(leaveErrorText(`gpu_resident_disconnect_${code}`)).toBeTruthy();
		expect(leaveErrorText(`gpu_resident_disconnect_${code}`)).not.toContain('gpu_');
	}
	expect(leaveErrorText('gpu_external_unreachable')).toBeUndefined();
});

it('never offers to delete a server that is not an instance of this cloud', () => {
	for (const status of ['ready', 'error', 'removing', 'disconnecting', 'starting']) {
		expect(residentCanDelete({ ...resident, management: 'external', status, last_error_code: 'gpu_resident_disk_delete_failed' })).toBe(false);
	}
	expect(residentCanDelete(resident)).toBe(true);
	expect(residentCanDelete({ ...resident, management: 'linked' })).toBe(false);
	expect(residentCanDelete({ ...resident, status: 'disconnecting' })).toBe(false);
});

it('offers disconnecting again only when it does not go on by itself', () => {
	expect(residentCanDisconnect(resident)).toBe(true);
	expect(residentCanDisconnect({ ...resident, status: 'disconnecting' })).toBe(false);
	expect(residentCanDisconnect({ ...resident, status: 'disconnecting', last_error_code: 'gpu_external_unreachable' })).toBe(true);
	// The server of a managed instance is being deleted already.
	expect(residentCanDisconnect({ ...resident, status: 'removing', last_error_code: 'gpu_resident_disk_delete_failed' })).toBe(false);
	expect(residentCanDisconnect({ ...resident, management: 'external', status: 'removing', last_error_code: 'gpu_external_unreachable' })).toBe(true);
});

import { t as external } from '$lib/i18n/ns/gpu-external';
import { t as leave } from '$lib/i18n/ns/gpu-leave';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as tr } from '$lib/i18n/ns/gpu-resident';
import { t as ti } from '$lib/i18n/ns/instance';
import { t as tp } from '$lib/i18n/ns/gpu-packages';
import type { ResidentInstance, ResidentManagement } from '$lib/types/gpuReservation';
import { t as tv } from '$lib/i18n/ns/gpu-vpn';
import { gpuProblem } from './gpuProblems';
import { reservationErrorCodeText } from './gpuReservationErrors';

export function residentManagementLabel(management: ResidentManagement = 'managed'): string {
	return management === 'linked' ? tr('management.linked') : management === 'external' ? external('name') : tr('management.managed');
}

export function residentErrorText(code: string): string {
	return reservationErrorCodeText(code) ?? gpuProblem(code).reason;
}

/** A CPU and memory change that needs a person. The disks are the only copy, so never advise removing it. */
export function residentResizeUnfinished(resident: { status: string; last_error_code?: string | null }): boolean {
	return resident.status === 'resizing' || resident.last_error_code === 'gpu_resident_resize_attention';
}

/** The boot disk that was to be deleted is still there. The choice can be changed while Cinder has not been asked. */
export function residentRemovalStuck(resident: { status: string; last_error_code?: string | null }): boolean {
	return resident.status === 'removing' && resident.last_error_code === 'gpu_resident_disk_delete_failed';
}

/** Ending the management can begin, or needs a decision because it does not go on. */
export function residentCanDisconnect(resident: ResidentInstance): boolean {
	if (residentResizeUnfinished(resident)) return false;
	if (resident.status === 'disconnecting') return Boolean(resident.last_error_code);
	return resident.status !== 'removing' || (resident.management === 'external' && Boolean(resident.last_error_code));
}

/** Deleting is only for instances of this cloud. */
export function residentCanDelete(resident: ResidentInstance): boolean {
	if (resident.management !== 'managed' || resident.status === 'disconnecting' || residentResizeUnfinished(resident)) return false;
	return resident.status !== 'removing' || residentRemovalStuck(resident);
}

/** For the person who booked: what a manager is doing to the instance while the booking runs. */
export function bookingResizeNotice(booking: { status: string; last_error_code?: string | null }): string | undefined {
	const code = booking.last_error_code;
	if (code === 'gpu_resident_power_on_failed') return tr('power.failed');
	if (code === 'gpu_resident_power_starting') return tr('power.starting');
	// An ended booking can wait for its key to be withdrawn: nobody will connect with it again.
	if (['completed', 'cancelled', 'failed', 'closed'].includes(booking.status)) return;
	if (code === 'gpu_resident_resizing') return tr('resize.bookingWorking');
	if (code === 'gpu_resident_resize_attention') return tr('resize.bookingAttention');
	if (code === 'gpu_resident_packages_running') return tp('booking.running');
	if (code === 'gpu_resident_packages_rebooting') return tp('booking.rebooting');
}

/** Why a CPU and memory change was refused, or went back. Internal codes are never shown. */
export function residentResizeErrorText(code: string | null): string {
	switch (code?.replace(/^gpu_resident_resize_/, '')) {
		case 'confirmation': case 'changed': return tr('resize.errorChanged');
		case 'in_progress': return tr('resize.inProgress');
		case 'not_ready': return tr('resize.unavailable');
		case 'flavor_unavailable': return tr('resize.errorFlavor');
		case 'preparing': return tr('resize.errorPreparing');
		case 'size_unsupported': return tr('resize.errorSize');
		case 'unchanged': return tr('resize.errorUnchanged');
		case 'project_role': return tr('resize.errorRole');
		case 'quota': return tr('resize.errorQuota');
		case 'capacity': return tr('resize.errorCapacity');
		case 'quota_unavailable': case 'capacity_unavailable': return tr('resize.errorUnchecked');
		case 'volume_busy': return tr('resize.errorVolumeBusy');
		case 'backup_running': return tr('resize.errorCopying');
		case 'volumes_borrowed': return tr('resize.errorBorrowed');
		case 'volumes_shared': return tr('resize.errorShared');
		case 'grant_busy': return tr('resize.errorGrantBusy');
		case 'storage_attached': return tr('resize.errorShares');
		case 'local_disk': return tr('resize.errorLocalDisk');
		case 'delete_on_termination': return tr('resize.errorTermination');
		case 'guest_unsupported': return tr('resize.errorGuest');
		case 'old_flavor_missing': case 'old_flavor_changed': return tr('resize.errorOldFlavor');
		case 'network_unsupported': return tr('resize.errorNetwork');
		case 'server_identity': case 'server_missing': case 'old_server_exists': case 'duplicate_servers':
		case 'boot_identity': case 'volume_identity': case 'network_identity': case 'port_missing': case 'port_in_use':
			return tr('resize.errorIdentity');
		case 'create_failed': case 'create_rejected': case 'create_unconfirmed': case 'building_timeout': case 'verify_timeout':
			return tr('resize.errorNewServer');
		case 'gpu_resident_host_key_mismatch': return t('error.gpu_resident_host_key_mismatch');
		default: return tr('resize.errorOther');
	}
}

/** Causes that only a person can remove. The worker keeps looking, so the stored status stays ``starting``. */
const BLOCKED: ReadonlySet<string> = new Set([
	'gpu_resident_ssh_port_closed',
	'gpu_vpn_security_group_open',
	'gpu_vpn_management_network_unrouted',
	'gpu_vpn_management_unconfigured',
]);

/** The status to show: an instance that waits for a person is an error, not one that is about to start. */
export function residentShownStatus(resident: { status: string; last_error_code?: string | null }): string {
	const waits = resident.status === 'starting' || resident.status === 'pending';
	return waits && BLOCKED.has(resident.last_error_code ?? '') ? 'error' : resident.status;
}

/** Where people connect. A private address says so: it is of no use without the VPN. */
export function residentAddress(resident: Pick<ResidentInstance, 'floating_ip' | 'private_only'>): string | null {
	if (!resident.floating_ip) return null;
	return resident.private_only ? tv('create.privateAddress', { address: resident.floating_ip }) : resident.floating_ip;
}

export function residentStatusLabel(status: string): string {
	switch (status) {
		case 'resizing': return tr('resize.status');
		case 'pending': return t('resident.status.pending');
		case 'provisioning': return t('resident.status.provisioning');
		case 'starting': return t('resident.status.starting');
		case 'ready': return t('resident.status.ready');
		case 'removing': return t('resident.status.removing');
		case 'off': return tr('power.off');
	case 'stopping': return tr('power.stopping');
	case 'disconnecting': return leave('status.disconnecting');
	case 'error': return t('resident.status.error');
		default: return t('resident.status.unknown');
	}
}

export function reservationStatusLabel(status: string): string {
	switch (status) {
		case 'scheduled': return ti('gpuReservation.status.scheduled');
		case 'waiting_capacity': return ti('gpuReservation.status.waiting');
		case 'active': return ti('gpuReservation.status.active');
		case 'completed': return ti('gpuReservation.status.completed');
		case 'cancelled': return ti('gpuReservation.status.cancelled');
		case 'failed': return ti('gpuReservation.status.failed');
		case 'unknown': return ti('gpuReservation.status.unknown');
		case 'reserved': return ti('gpuReservation.status.reserved');
		case 'closed': return ti('gpuReservation.status.closed');
		default: return ti('gpuReservation.status.other');
	}
}

import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as ti } from '$lib/i18n/ns/instance';

export function residentStatusLabel(status: string): string {
	switch (status) {
		case 'pending': return t('resident.status.pending');
		case 'provisioning': return t('resident.status.provisioning');
		case 'starting': return t('resident.status.starting');
		case 'ready': return t('resident.status.ready');
		case 'removing': return t('resident.status.removing');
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

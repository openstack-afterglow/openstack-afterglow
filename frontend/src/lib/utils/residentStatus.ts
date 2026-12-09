import { t } from '$lib/i18n/ns/gpu-reservation';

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

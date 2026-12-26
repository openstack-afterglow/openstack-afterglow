import { t } from '$lib/i18n/ns/gpu-external';
import type { ResidentCapability, ResidentGpu, ResidentManagement } from '$lib/types/gpuReservation';

/**
 * The GPUs of an instance, or of a booking on it, or the size of a system without a GPU. A server outside of OpenStack has no approved profile, so its name is
 * empty there and `gpus` says what the server reported.
 */
export function gpuLabel(row: { gpu_profile: string; gpu_count: number; gpus?: ResidentGpu[] | null }): string {
	if (row.gpus?.length) return row.gpus.map(({ model, count }) => `${model} ×${count}`).join(', ');
	// Without a GPU the profile is the size of the system.
	if (row.gpu_profile) return row.gpu_count > 0 ? `${row.gpu_profile} ×${row.gpu_count}` : row.gpu_profile;
	return row.gpu_count > 0 ? `GPU ×${row.gpu_count}` : t('noGpu');
}

const MANAGED_ONLY: ReadonlySet<ResidentCapability> = new Set(['resize', 'disk_protection', 'delete_disk']);

/** What the server says it can do with this instance. Only an API without that answer is judged by the kind. */
export function residentCan(
	resident: { capabilities?: Partial<Record<ResidentCapability, boolean>>; management?: ResidentManagement }, name: ResidentCapability,
): boolean {
	return resident.capabilities?.[name] ?? (!MANAGED_ONLY.has(name) || resident.management === 'managed');
}

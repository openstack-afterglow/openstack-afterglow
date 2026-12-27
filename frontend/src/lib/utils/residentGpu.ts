import { t } from '$lib/i18n/ns/gpu-external';
import type { ResidentCapability, ResidentGpu, ResidentHardware, ResidentManagement } from '$lib/types/gpuReservation';

type GpuSpec = { gpu_profile: string; gpu_count: number; gpus?: ResidentGpu[] | null };

/** One entry for each model, for example for labels that must fit into a column. Empty without a GPU. */
export function gpuModels(row: GpuSpec): ResidentGpu[] {
	if (row.gpus?.length) return row.gpus;
	return row.gpu_count > 0 ? [{ model: row.gpu_profile || 'GPU', count: row.gpu_count }] : [];
}

/** The model of one GPU: what the machine said about it, or the only model that it has. Null when it is not known. */
export function gpuModelAt(row: GpuSpec, index: number, models?: Record<number, string>): string | null {
	if (models?.[index]) return models[index];
	if (row.gpus?.length) return row.gpus.length === 1 ? row.gpus[0].model : null;
	return row.gpu_profile || null;
}

/**
 * The GPUs of an instance, or of a booking on it, or the size of a system without a GPU. A server outside of OpenStack has no approved profile, so its name is
 * empty there and `gpus` says what the server reported.
 */
export function gpuLabel(row: GpuSpec): string {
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

/** Known dedicated capacity sorts first. Unified and unreported capacity are not zero VRAM. */
export function compareDedicatedVram(a: ResidentHardware, b: ResidentHardware): number {
	const av = a.memory_kind === 'unified' ? null : a.dedicated_vram_bytes;
	const bv = b.memory_kind === 'unified' ? null : b.dedicated_vram_bytes;
	if (av == null) return bv == null ? 0 : 1;
	if (bv == null) return -1;
	return bv - av;
}

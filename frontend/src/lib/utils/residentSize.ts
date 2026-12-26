import { deriveOptions } from '$lib/stores/flavorComposer';
import type { FlavorComposerSnapshot } from '$lib/types/flavor';

export interface ComputeSize { vcpus: number; ram_mb: number }
/** The composer's answer for an instance that keeps its GPUs; what the instance has counts as free. */
export interface ResidentSizeOptions extends FlavorComposerSnapshot {
	current: ComputeSize & { gpu_profile_id: string; gpu_count: number };
	/** The largest totals the project quota allows. Null: unknown as a whole, unlimited as one value. */
	quota: { vcpus: number | null; ram_mb: number | null } | null;
}
export type SizeProblem =
	/** The value the instance has cannot be combined with any other size. */
	| { kind: 'keep' }
	| { kind: 'step' }
	| { kind: 'quota'; max: number }
	| { kind: 'host'; min: number; max: number }
	/** Possible on its own, but not with the other value. */
	| { kind: 'together'; max: number | null }
	| { kind: 'none' };
type Axis = keyof ComputeSize;

export interface SizeCheck {
	changed: boolean;
	available: boolean;
	choices: { vcpus: number[]; ram_mb: number[] };
	problems: Partial<Record<Axis, SizeProblem>>;
}

const STEP: ComputeSize = { vcpus: 2, ram_mb: 1024 };
const unique = (values: number[]) => [...new Set(values)].sort((a, b) => a - b);

/** Whether the instance can change to a size, what else it could have, and why a value is not possible. */
export function checkResidentSize(options: ResidentSizeOptions, size: ComputeSize): SizeCheck {
	const { current, quota } = options;
	const gpu = { gpu_profile_id: current.gpu_profile_id, gpu_count: current.gpu_count };
	const derive = (value: ComputeSize) => deriveOptions(options, { ...value, ...gpu });
	const regions = options.variants.find(row => row.gpu_profile_id === gpu.gpu_profile_id && row.gpu_count === gpu.gpu_count)?.regions ?? [];
	const derived = derive(size);
	// Every value that is possible with some value of the other resource.
	const all = {
		vcpus: unique(regions.flatMap(region => derive({ ...size, ram_mb: region.ram_mb.min }).vcpus)),
		ram_mb: unique(regions.flatMap(region => derive({ ...size, vcpus: region.vcpus.min }).ram_mb)),
	};
	const choices = {
		vcpus: derived.vcpus.length ? derived.vcpus : all.vcpus,
		ram_mb: derived.ram_mb.length ? derived.ram_mb : all.ram_mb,
	};
	const changed = size.vcpus !== current.vcpus || size.ram_mb !== current.ram_mb;
	const available = derived.status === 'available';
	const problems: SizeCheck['problems'] = {};
	if (changed && !available) {
		for (const axis of ['vcpus', 'ram_mb'] as const) {
			const value = size[axis];
			const limit = quota?.[axis] ?? null;
			if (all[axis].includes(value)) continue;
			if (value === current[axis]) problems[axis] = all[axis].length ? { kind: 'keep' } : { kind: 'none' };
			else if (!Number.isInteger(value) || value % STEP[axis]) problems[axis] = { kind: 'step' };
			else if (limit !== null && value > limit) problems[axis] = { kind: 'quota', max: limit };
			else problems[axis] = all[axis].length ? { kind: 'host', min: all[axis][0], max: all[axis].at(-1)! } : { kind: 'none' };
		}
		// Each value is possible but not both. Explain it at the CPU count, unless only the memory was changed.
		if (!problems.vcpus && !problems.ram_mb) {
			const axis: Axis = size.vcpus === current.vcpus ? 'ram_mb' : 'vcpus';
			problems[axis] = { kind: 'together', max: derived[axis].at(-1) ?? null };
		}
	}
	return { changed, available, choices, problems };
}

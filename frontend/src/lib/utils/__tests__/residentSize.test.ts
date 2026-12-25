import { expect, it } from 'vitest';
import type { FlavorComposerRegion } from '$lib/types/flavor';
import { checkResidentSize, type ResidentSizeOptions } from '../residentSize';

const GIB = 1024;
const region = (vcpus: number, gib: number): FlavorComposerRegion => ({
	vcpus: { min: 2, max: vcpus, step: 2 }, ram_mb: { min: GIB, max: gib * GIB, step: GIB },
});
function options(regions: FlavorComposerRegion[], changes: Partial<ResidentSizeOptions> = {}): ResidentSizeOptions {
	const status = regions.length ? 'available' : 'insufficient';
	return {
		checked_at: '2026-12-06T10:00:00Z', status,
		gpu_profiles: [{ id: 'h100', name: 'NVIDIA H100' }],
		variants: [{ gpu_profile_id: 'h100', gpu_count: 1, status, regions, preview: null }],
		current: { vcpus: 14, ram_mb: 64 * GIB, gpu_profile_id: 'h100', gpu_count: 1 },
		quota: { vcpus: null, ram_mb: null },
		...changes,
	};
}
const size = (vcpus: number, gib: number) => ({ vcpus, ram_mb: gib * GIB });
/** The own host has room for 20 vCPU and 80 GiB, another one for 48 vCPU and 32 GiB. */
const two = [region(20, 80), region(48, 32)];

it('does not call the current size a problem, even when nothing can be composed', () => {
	expect(checkResidentSize(options(two), size(14, 64))).toMatchObject({ changed: false, problems: {} });
	expect(checkResidentSize(options([]), size(14, 64))).toMatchObject({ changed: false, available: false, problems: {} });
});

it('offers for one resource what is possible with the other one as it is', () => {
	const kept = checkResidentSize(options(two), size(14, 64));
	expect(kept.choices.vcpus.at(-1)).toBe(20);
	expect(kept.choices.ram_mb.at(-1)).toBe(80 * GIB);
	const less = checkResidentSize(options(two), size(14, 32));
	expect(less).toMatchObject({ changed: true, available: true, problems: {} });
	expect(less.choices.vcpus.at(-1)).toBe(48);
});

it('offers every possible value when the current one fits no size', () => {
	const odd = options(two, { current: { vcpus: 15, ram_mb: 64 * GIB, gpu_profile_id: 'h100', gpu_count: 1 } });
	expect(checkResidentSize(odd, size(15, 64)).choices.ram_mb.at(-1)).toBe(80 * GIB);
	// The memory was changed; the CPU count has to be chosen as well.
	expect(checkResidentSize(odd, size(15, 72)).problems).toEqual({ vcpus: { kind: 'keep' } });
	expect(checkResidentSize(odd, size(16, 72))).toMatchObject({ available: true, problems: {} });
});

it.each([
	['a value between the steps', size(17, 64), { vcpus: { kind: 'step' } }],
	['part of a GiB', { vcpus: 14, ram_mb: 64 * GIB + 1 }, { ram_mb: { kind: 'step' } }],
	['no number', { vcpus: Number.NaN, ram_mb: 64 * GIB }, { vcpus: { kind: 'step' } }],
	['more than the quota', size(62, 64), { vcpus: { kind: 'quota', max: 60 } }],
	['more than any host', size(50, 64), { vcpus: { kind: 'host', min: 2, max: 48 } }],
	['both at once', size(62, 101), { vcpus: { kind: 'quota', max: 60 }, ram_mb: { kind: 'quota', max: 100 * GIB } }],
	['a CPU count for which the memory leaves no room', size(24, 64), { vcpus: { kind: 'together', max: 20 } }],
])('explains %s', (_, wanted, problems) => {
	const result = checkResidentSize(options(two, { quota: { vcpus: 60, ram_mb: 100 * GIB } }), wanted);
	expect(result.available).toBe(false);
	expect(result.problems).toEqual(problems);
});

it('explains a combination at the resource that was changed', () => {
	const large = options(two, { current: { vcpus: 40, ram_mb: 16 * GIB, gpu_profile_id: 'h100', gpu_count: 1 } });
	expect(checkResidentSize(large, size(40, 48)).problems).toEqual({ ram_mb: { kind: 'together', max: 32 * GIB } });
});

it('has no range to name when no host has room', () => {
	expect(checkResidentSize(options([]), size(16, 64)).problems).toEqual({ vcpus: { kind: 'none' }, ram_mb: { kind: 'none' } });
});

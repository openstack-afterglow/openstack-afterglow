import type { FlavorOption } from '$lib/types/flavor';
import type { GpuReservationMode } from '$lib/types/gpuReservation';

/** `GET /gpu-reservations/high-performance`. Whether a size counts is always the server's answer, never computed here. */
export interface HighPerformanceRule {
	min_vcpus: number;
	/** Memory must be above this; exactly this much is an ordinary system. */
	over_ram_gib: number;
	enforced: boolean;
	max_hours: number;
	mode: GpuReservationMode;
	can_manage: boolean;
	/** Only when a size was asked for. */
	qualifies?: boolean;
}

export const HIGH_PERFORMANCE_RULE_PATH = '/api/v1/gpu-reservations/high-performance';
export const RESERVATIONS_PATH = '/dashboard/compute/gpu-reservations';
/** The server refuses anything shorter. */
export const MIN_REASON_LENGTH = 5;

/** Written like the profile name that the server gives to a booking without a GPU. */
export function systemSize(vcpus: number, ramMb: number): string {
	return `${vcpus} vCPU / ${Number((ramMb / 1024).toFixed(2))} GiB`;
}

export interface CarriedChoice { flavor: string; image: string; network: string; name: string }

export function reservationHref(choice: { flavor: string; image?: string | null; network?: string | null; name?: string | null }): string {
	const params = new URLSearchParams();
	for (const key of ['flavor', 'image', 'network', 'name'] as const) if (choice[key]) params.set(key, choice[key]);
	return `${RESERVATIONS_PATH}?${params}`;
}

export function carriedChoice(params: Pick<URLSearchParams, 'get'>): CarriedChoice | null {
	const flavor = params.get('flavor');
	return flavor ? { flavor, image: params.get('image') ?? '', network: params.get('network') ?? '', name: params.get('name') ?? '' } : null;
}

/** The address without what the wizard carried over. */
export function withoutChoice(address: string): URL {
	const url = new URL(address);
	for (const key of ['flavor', 'image', 'network', 'name']) url.searchParams.delete(key);
	return url;
}

export const isSystem = (flavor: Pick<FlavorOption, 'high_performance'> | null | undefined): boolean => flavor?.high_performance === true;

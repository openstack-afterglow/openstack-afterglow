import { fromLocalDateTime } from './instanceUsage';
import type { GpuReservation } from '$lib/types/gpuReservation';

export const HOUR_MS = 3_600_000;
export const MAX_RESERVATION_MS = 48 * HOUR_MS;
export const MAX_HORIZON_MS = 14 * 24 * HOUR_MS;

export const QUARTER_HOUR_MS = HOUR_MS / 4;
const RESIDENT_RESERVATION_STATUSES: Partial<Record<string, true>> = {
	scheduled: true, waiting_capacity: true, checking: true, preempting: true, provisioning: true,
	starting: true, active: true, unknown: true, reserved: true,
};

export function statusHoldsResidentWindow(status: string): boolean {
	return RESIDENT_RESERVATION_STATUSES[status] === true;
}

export interface ReservationSelection {
	start: number;
	end: number;
	gpuIndices?: number[];
}

export function defaultResidentSelection(now: number): ReservationSelection {
	const next = new Date(now);
	next.setMinutes(60, 0, 0);
	const start = next.getTime();
	return { start, end: start + Math.min(24 * HOUR_MS, MAX_RESERVATION_MS) };
}

/** Half-open windows: adjacent bookings can share a boundary. */
export function residentWindowConflict(
	reservations: GpuReservation[],
	residentId: string,
	start: number,
	end: number,
	excludeId?: string,
	gpuIndices?: number[] | null,
): 'gpu_resident_user_window_taken' | 'gpu_resident_window_taken' | null {
	const overlapping = reservations.filter((row) => row.resident_id === residentId && row.reservation_id !== excludeId
		&& statusHoldsResidentWindow(row.status) && Date.parse(row.starts_at) < end && Date.parse(row.ends_at) > start);
	if (overlapping.some((row) => row.can_manage)) return 'gpu_resident_user_window_taken';
	return overlapping.some((row) => !gpuIndices || !row.gpu_indices || gpuIndices.some((index) => row.gpu_indices?.includes(index)))
		? 'gpu_resident_window_taken' : null;
}

export function residentWindowTaken(...args: Parameters<typeof residentWindowConflict>): boolean {
	return residentWindowConflict(...args) !== null;
}

export function selectResidentWindow(anchor: number, cursor: number, now: number, dragging: boolean): ReservationSelection {
	const snap = (time: number) => Math.round(time / QUARTER_HOUR_MS) * QUARTER_HOUR_MS;
	const earliest = Math.ceil(now / QUARTER_HOUR_MS) * QUARTER_HOUR_MS;
	const a = Math.max(earliest, snap(anchor));
	const b = Math.max(earliest, snap(cursor));
	if (!dragging) return { start: a, end: a + Math.min(3 * HOUR_MS, MAX_RESERVATION_MS) };
	const start = Math.max(a - MAX_RESERVATION_MS, Math.min(a, b));
	return {
		start,
		end: Math.min(start + MAX_RESERVATION_MS, Math.max(start + QUARTER_HOUR_MS, a, b)),
	};
}

export function residentMutationLevel(row: GpuReservation, now: number): 0 | 1 | 2 {
	if (!row.can_manage || Date.parse(row.ends_at) <= now) return 2;
	if (Date.parse(row.starts_at) <= now) {
		const inUse = row.instance_id && (row.status === 'active' || row.status === 'starting');
		return inUse || row.status === 'scheduled' || row.status === 'waiting_capacity' ? 1 : 2;
	}
	return row.revision && !row.instance_id && (row.status === 'scheduled' || row.status === 'waiting_capacity') ? 0 : 2;
}

export function nextQuarterHour(now = Date.now()): Date {
	const date = new Date(now + 60_000);
	date.setSeconds(0, 0);
	date.setMinutes(Math.ceil(date.getMinutes() / 15) * 15);
	return date;
}

/** Mirrors the server: start within 14 days and not in the past, end after start by at most 48 hours. */
export function reservationWindowInvalid(startsLocal: string, endsLocal: string, now = Date.now()): boolean {
	const start = fromLocalDateTime(startsLocal);
	const end = fromLocalDateTime(endsLocal);
	if (!start || !end) return true;
	const startMs = Date.parse(start);
	const endMs = Date.parse(end);
	return startMs < now || startMs > now + MAX_HORIZON_MS || endMs <= startMs || endMs - startMs > MAX_RESERVATION_MS;
}

const SSH_PUBLIC_KEY = /^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com) [A-Za-z0-9+/]{16,1000}={0,2}(?: [^\r\n]{0,128})?$/;

/** One public-key line only; options such as command="..." are rejected exactly as the server does. */
export function isValidSshPublicKey(value: string): boolean {
	return SSH_PUBLIC_KEY.test(value.trim());
}

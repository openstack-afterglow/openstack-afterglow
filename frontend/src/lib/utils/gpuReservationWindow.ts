import { fromLocalDateTime, toLocalDateTime } from './instanceUsage';
import type { GpuReservation, ReservationExtensionOptions } from '$lib/types/gpuReservation';

export const HOUR_MS = 3_600_000;
export const MAX_RESERVATION_MS = 48 * HOUR_MS;
export const MAX_HORIZON_MS = 14 * 24 * HOUR_MS;

/** Bookings start and end on a multiple of 5 minutes, which is also the shortest one. */
export const RESERVATION_STEP_MS = 5 * 60_000;
export const onReservationStep = (at: number): boolean => at % RESERVATION_STEP_MS === 0;
export const floorToStep = (at: number): number => Math.floor(at / RESERVATION_STEP_MS) * RESERVATION_STEP_MS;
export const ceilToStep = (at: number): number => Math.ceil(at / RESERVATION_STEP_MS) * RESERVATION_STEP_MS;

/** A typed local time moved to the nearest booking step; iOS pickers ignore an input's `step`. */
export function snapLocalToStep(local: string): string {
	const at = Date.parse(fromLocalDateTime(local) ?? '');
	return Number.isFinite(at) ? toLocalDateTime(new Date(Math.round(at / RESERVATION_STEP_MS) * RESERVATION_STEP_MS).toISOString()) : local;
}

/** The server's rule: moved times are on a 5-minute step, 5 minutes or more apart. Old bookings keep their times. */
export function reservationStepInvalid(start: number, end: number, original?: { starts_at: string; ends_at: string } | null): boolean {
	const before = original ? [Date.parse(original.starts_at), Date.parse(original.ends_at)] : [NaN, NaN];
	if (start === before[0] && end === before[1]) return false;
	return end - start < RESERVATION_STEP_MS || [start, end].some((value, index) => value !== before[index] && !onReservationStep(value));
}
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
	/** A suggested window, not a time explicitly picked in the calendar. */
	defaultWindow?: boolean;
}

export function defaultResidentSelection(now: number): ReservationSelection {
	const start = suggestedStart(now).getTime();
	return { start, end: start + Math.min(24 * HOUR_MS, MAX_RESERVATION_MS), defaultWindow: true };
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
	const snap = (time: number) => Math.round(time / RESERVATION_STEP_MS) * RESERVATION_STEP_MS;
	const earliest = Math.ceil(now / RESERVATION_STEP_MS) * RESERVATION_STEP_MS;
	const a = Math.max(earliest, snap(anchor));
	const b = Math.max(earliest, snap(cursor));
	if (!dragging) return { start: a, end: a + Math.min(3 * HOUR_MS, MAX_RESERVATION_MS) };
	const start = Math.max(a - MAX_RESERVATION_MS, Math.min(a, b));
	return {
		start,
		end: Math.min(start + MAX_RESERVATION_MS, Math.max(start + RESERVATION_STEP_MS, a, b)),
	};
}

/** The port of a command the server built (`ssh -p N user@host`); 22 when it names none. */
export function sshPort(command: string): string {
	return /^ssh -p (\d+) /.exec(command)?.[1] ?? '22';
}

export function residentMutationLevel(row: GpuReservation, now: number): 0 | 1 | 2 {
	if (!row.can_manage || Date.parse(row.ends_at) <= now) return 2;
	if (Date.parse(row.starts_at) <= now) {
		// The API leaves instance_id out for a resident booking seen from another project and for a server
		// outside of OpenStack, so only an on-demand booking can be judged by it.
		const inUse = (row.mode === 'resident' || row.instance_id) && (row.status === 'active' || row.status === 'starting');
		return inUse || row.status === 'scheduled' || row.status === 'waiting_capacity' ? 1 : 2;
	}
	return row.revision && !row.instance_id && (row.status === 'scheduled' || row.status === 'waiting_capacity') ? 0 : 2;
}

/** The start a form suggests: the first step with at least one more before it, so it does not pass while filling in. */
export function suggestedStart(earliest = Date.now()): Date {
	return new Date(ceilToStep(earliest + RESERVATION_STEP_MS));
}

/** Mirrors the server: start within 14 days and not in the past, end after start by at most 48 hours, 5-minute steps. */
export function reservationWindowInvalid(startsLocal: string, endsLocal: string, now = Date.now(), original?: { starts_at: string; ends_at: string } | null): boolean {
	const start = fromLocalDateTime(startsLocal);
	const end = fromLocalDateTime(endsLocal);
	if (!start || !end) return true;
	const startMs = Date.parse(start);
	const endMs = Date.parse(end);
	return reservationStepInvalid(startMs, endMs, original) || startMs < now || startMs > now + MAX_HORIZON_MS || endMs <= startMs || endMs - startMs > MAX_RESERVATION_MS;
}

const SSH_PUBLIC_KEY = /^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com) [A-Za-z0-9+/]{16,1000}={0,2}(?: [^\r\n]{0,128})?$/;

/** One public-key line only; options such as command="..." are rejected exactly as the server does. */
export function isValidSshPublicKey(value: string): boolean {
	return SSH_PUBLIC_KEY.test(value.trim());
}

/** A booking of the caller that runs now and can be asked to run longer. */
export function canExtend(row: GpuReservation, now: number): boolean {
	return row.can_manage && row.status === 'active' && Date.parse(row.ends_at) > now;
}

const ENDS_SOON_MS = HOUR_MS;
export function endsSoon(row: GpuReservation, now: number): boolean {
	return canExtend(row, now) && Date.parse(row.ends_at) - now <= ENDS_SOON_MS;
}

type ExtensionWindow = Pick<ReservationExtensionOptions, 'ends_at' | 'latest_ends_at' | 'extendable'>;

/** 1, 2 and 4 more hours as far as they fit, and the latest possible end if none of them is that. */
export function extensionChoices(options: ExtensionWindow): { hours: number | null; end: number }[] {
	if (!options.extendable) return [];
	const end = Date.parse(options.ends_at);
	const latest = Date.parse(options.latest_ends_at);
	const choices: { hours: number | null; end: number }[] = [1, 2, 4]
		.map((hours) => ({ hours, end: floorToStep(end + hours * HOUR_MS) })).filter((choice) => choice.end <= latest);
	return choices.some((choice) => choice.end === latest) ? choices : [...choices, { hours: null, end: latest }];
}

/** The end to ask for, or null. The input has no seconds: its last minute means the latest end itself. */
export function extensionEnd(local: string, options: ExtensionWindow): number | null {
	const chosen = Date.parse(fromLocalDateTime(local) ?? '');
	const end = Date.parse(options.ends_at);
	const latest = Date.parse(options.latest_ends_at);
	if (!options.extendable || !Number.isFinite(chosen)) return null;
	const minute = (value: number) => Math.floor(value / 60_000);
	if (minute(chosen) === minute(latest)) return latest;
	return chosen > end && chosen < latest && onReservationStep(chosen) ? chosen : null;
}

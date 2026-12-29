import type { DesignTone } from '$lib/design/tokens';
import { t } from '$lib/i18n/ns/gpu-operations';
import type { ResidentManagement, ResidentPhase, ResidentStatus } from '$lib/types/gpuReservation';
import { gpuProblem } from './gpuProblems';
import { disconnectPosition } from './residentLeave';
import { reservationErrorCodeText } from './gpuReservationErrors';
import { residentRemovalStuck, residentShownStatus, residentStatusLabel } from './residentStatus';

export type OperationStep = 'queued' | 'creating' | 'booting' | 'connecting' | 'ready' | 'accepted' | 'waiting' | 'preparing';

export const CREATE_STEPS: readonly OperationStep[] = ['queued', 'creating', 'booting', 'connecting', 'ready'];
export const LINK_STEPS: readonly OperationStep[] = ['queued', 'connecting', 'ready'];
export const BOOKING_STEPS: readonly OperationStep[] = ['accepted', 'waiting', 'preparing', 'ready'];

/** A fresh instance refuses SSH while it boots. Only after this time does it need a person. */
export const SSH_GRACE_MS = 5 * 60_000;
/** An answer older than this no longer describes the present. */
export const READ_STALE_MS = 90_000;

/** How the instance got here. Unlike the choices in the wizard this never reads like something to press. */
export function residentOriginLabel(management: ResidentManagement = 'managed'): string {
	return t(`origin.${management}`);
}

/** `existing`: nothing is created, so the first step is not a wait for a creation. */
export function operationStepLabel(step: OperationStep, existing = false): string {
	return existing && step === 'queued' ? t('step.received') : t(`step.${step}`);
}

export function residentStep(phase: ResidentPhase, linked: boolean): OperationStep {
	if (phase === 'ready') return 'ready';
	if (phase === 'address' || phase === 'ssh') return 'connecting';
	if (linked) return phase === 'booting' ? 'connecting' : 'queued';
	return phase === 'queued' || phase === 'creating' ? phase : 'booting';
}

/** A cause that only a person can remove, as far as the server can tell. It needs no time to boot. */
function blocked(row: ResidentStatus): boolean {
	return row.status !== 'error' && residentShownStatus(row) === 'error';
}

/** Nothing moves on until someone acts: a known cause, or management SSH that still fails after the time to boot. */
export function residentStalled(row: ResidentStatus, now: number): boolean {
	return blocked(row) || row.status !== 'error' && row.ssh === 'failed'
		&& (row.last_error_code === 'gpu_resident_host_key_mismatch' || now - Date.parse(row.created_at) > SSH_GRACE_MS);
}

export interface ResidentStateView {
	tone: DesignTone;
	label: string;
	step: { label: string; index: number; total: number } | null;
	reason: string | null;
	action: string | null;
	healthy: boolean;
}

/** The one reading of a resident instance's state. `fresh` is false when the server could not be asked recently. */
export function residentStateView(row: ResidentStatus, now: number, fresh: boolean): ResidentStateView {
	const stalled = residentStalled(row, now);
	const code = row.last_error_code;
	const settling = row.ssh === 'failed' && !stalled && row.status !== 'error' && row.status !== 'ready';
	// Advice for a new instance, such as removing it, is of no use while it is being removed.
	const removal = code && (row.removal || row.status === 'removing' || row.status === 'disconnecting') ? reservationErrorCodeText(code) : undefined;
	const problem = removal ? { reason: removal, action: null } : code && !settling ? gpuProblem(code) : null;
	const view = (tone: DesignTone, label: string, extra: Partial<ResidentStateView> = {}): ResidentStateView => ({
		tone, label, step: null, reason: problem?.reason ?? null, action: problem?.action ?? null, healthy: false, ...extra,
	});
	if (!fresh) return view('neutral', t('state.unread'), { reason: t('state.unreadHelp', { status: residentStatusLabel(row.status) }), action: null });
	if (row.status === 'error') return view('danger', residentStatusLabel('error'), problem ? {} : { reason: t('reason.none'), action: t('action.inspect') });
	if (row.status === 'ready') {
		if (stalled || row.ssh === 'failed') return view('warning', t('state.sshLost'));
		if (row.check.state !== 'current') {
			return view('warning', t('state.unconfirmed'), {
				reason: row.check.state === 'stale' ? t('check.staleHelp') : t('check.neverHelp'), action: null,
			});
		}
		return problem ? view('warning', residentStatusLabel('ready')) : view('success', residentStatusLabel('ready'), { healthy: true });
	}
	if (row.status === 'removing') return view(residentRemovalStuck(row) ? 'danger' : 'neutral', residentStatusLabel('removing'));
	if (row.status === 'disconnecting') {
		return view(code ? 'warning' : 'info', residentStatusLabel('disconnecting'), { step: disconnectPosition(row.disconnect?.step, row.management) });
	}
	if (row.status === 'resizing') return view('info', residentStatusLabel('resizing'));
	if (!['pending', 'provisioning', 'starting'].includes(row.status)) return view('neutral', residentStatusLabel(row.status));
	const existing = Boolean(row.management && row.management !== 'managed');
	const steps = existing ? LINK_STEPS : CREATE_STEPS;
	const step = residentStep(row.phase, existing);
	const position = { label: operationStepLabel(step, existing), index: steps.indexOf(step) + 1, total: steps.length };
	const unwatched = row.check.state === 'stale' ? t('check.staleHelp') : null;
	return view(blocked(row) ? 'danger' : stalled || unwatched ? 'warning' : 'info', blocked(row) ? residentStatusLabel('error') : stalled ? t('state.needsAction') : residentStatusLabel(row.status), {
		step: position, reason: problem?.reason ?? unwatched,
	});
}

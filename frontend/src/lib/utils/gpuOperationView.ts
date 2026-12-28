import { t } from '$lib/i18n/ns/gpu-operations';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import { operationSteps, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
import { gpuProblem } from './gpuProblems';
import { operationStepLabel } from './residentState';

const EXTERNAL_STORAGE = 'afterglow_gpu_external_operations_v1';
const MAX_EXTERNAL = 20;
let externalIds: string[] | null = null;

/** The store follows an added server like a linked instance. These ids tell the texts which of the two it is. */
function knownExternal(): string[] {
	if (externalIds) return externalIds;
	externalIds = [];
	try {
		const saved: unknown = JSON.parse(sessionStorage.getItem(EXTERNAL_STORAGE) ?? '[]');
		if (Array.isArray(saved)) externalIds = saved.filter((id): id is string => typeof id === 'string').slice(-MAX_EXTERNAL);
	} catch { /* Without tab storage the texts are right until the page is loaded again. */ }
	return externalIds;
}

/** Call before the operation is tracked. */
export function noteExternalServer(id: string): void {
	externalIds = [...knownExternal().filter((known) => known !== id), id].slice(-MAX_EXTERNAL);
	try {
		sessionStorage.setItem(EXTERNAL_STORAGE, JSON.stringify(externalIds));
	} catch { /* See above. */ }
}

export type OperationSubject = GpuOperation['kind'] | 'external';

export function operationSubject(operation: Pick<GpuOperation, 'id' | 'kind'>): OperationSubject {
	return operation.kind === 'link' && knownExternal().includes(operation.id) ? 'external' : operation.kind;
}

export interface OperationView {
	title: string;
	/** One sentence with the present state; this is what screen readers announce. */
	headline: string;
	message: string | null;
	action: string | null;
	position: number;
	total: number;
	elapsed: string;
	tone: 'neutral' | 'info' | 'success' | 'warning' | 'danger';
	alert: 'info' | 'warning' | 'danger';
	/** Something moves on its own right now. Never true when the state could not be read. */
	active: boolean;
}

export function operationTime(iso: string): string {
	return new Intl.DateTimeFormat(intlLocale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(iso));
}

function duration(milliseconds: number): string {
	const seconds = Math.max(0, Math.floor(milliseconds / 1000));
	return t('dock.elapsed', { minutes: Math.floor(seconds / 60), seconds: seconds % 60 });
}

export function operationView(operation: GpuOperation, now: number): OperationView {
	const steps = operationSteps(operation.kind);
	const booking = operation.kind === 'booking';
	const subject = operationSubject(operation);
	const step = operationStepLabel(operation.step, operation.kind === 'link');
	const base = {
		title: t(`dock.title.${subject}`),
		position: Math.max(1, steps.indexOf(operation.step) + 1),
		total: steps.length,
		elapsed: duration((operation.finishedAt ?? now) - operation.startedAt),
	};
	const problem = operation.code ? gpuProblem(operation.code, booking ? 'booker' : 'manager') : null;
	const start = operation.startsAt ? operationTime(operation.startsAt) : null;
	const view = (tone: OperationView['tone'], headline: string, extra: Partial<OperationView> = {}): OperationView => ({
		...base, tone, headline, message: null, action: null, active: false,
		alert: tone === 'danger' ? 'danger' : tone === 'warning' ? 'warning' : 'info',
		...extra,
	});
	switch (operation.state) {
		case 'done':
			return view('success', booking ? t('dock.booking.ready') : subject === 'external' ? t('dock.external.ready') : t('dock.create.ready'), {
				message: booking && operation.vpnRequired ? t('dock.booking.vpn') : null,
			});
		case 'scheduled': return view('info', start ? t('dock.booking.scheduled', { time: start }) : step);
		case 'gone': return view('neutral', booking ? t('dock.booking.gone') : subject === 'external' ? t('dock.external.gone') : t('dock.create.gone'));
		case 'failed':
			return view('danger', t('dock.failed', { step }), { message: problem?.reason ?? t('reason.none'), action: problem?.action ?? (booking ? t('action.askManager') : t('action.inspect')) });
	}
	if (!operation.readable) return view('warning', t('dock.unreadable'), { message: t('dock.unreadableHelp', { step }) });
	if (operation.state === 'attention' && booking) {
		// These conditions are retried by the worker; they are not evidence of a stalled check.
		return view('warning', step, { message: problem?.reason ?? t('reason.none'), action: problem?.action ?? null, active: true });
	}
	if (operation.state === 'attention') {
		return view('warning', t('dock.attention', { step }), { message: problem?.reason ?? t('check.staleHelp'), action: problem?.action ?? null });
	}
	return view('info', operation.step === 'waiting' && start ? t('dock.booking.waiting', { time: start }) : step, { active: true });
}

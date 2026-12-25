import { PROVISION_ICON } from '$lib/components/wizard/provisionIcons';
import { t } from '$lib/i18n/ns/gpu-operations';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import { operationSteps, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
import { gpuProblem } from './gpuProblems';
import { operationStepLabel, type OperationStep } from './residentState';

const ICONS: Record<OperationStep, string> = {
	queued: PROVISION_ICON.clipboard,
	creating: PROVISION_ICON.server,
	booting: PROVISION_ICON.terminal,
	connecting: PROVISION_ICON.key,
	accepted: PROVISION_ICON.clipboard,
	waiting: PROVISION_ICON.archive,
	preparing: PROVISION_ICON.key,
	ready: PROVISION_ICON.checkCircle,
};

export function operationIcon(step: OperationStep): string {
	return ICONS[step];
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
	const step = operationStepLabel(operation.step);
	const base = {
		title: t(`dock.title.${operation.kind}`),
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
			return view('success', booking ? t('dock.booking.ready') : t('dock.create.ready'), {
				message: booking && operation.vpnRequired ? t('dock.booking.vpn') : null,
			});
		case 'scheduled': return view('info', start ? t('dock.booking.scheduled', { time: start }) : step);
		case 'gone': return view('neutral', booking ? t('dock.booking.gone') : t('dock.create.gone'));
		case 'failed':
			return view('danger', t('dock.failed', { step }), { message: problem?.reason ?? t('reason.none'), action: problem?.action ?? (booking ? t('action.askManager') : t('action.inspect')) });
	}
	if (!operation.readable) return view('warning', t('dock.unreadable'), { message: t('dock.unreadableHelp', { step }) });
	if (operation.state === 'attention') {
		return view('warning', t('dock.attention', { step }), { message: problem?.reason ?? t('check.staleHelp'), action: problem?.action ?? null });
	}
	return view('info', operation.step === 'waiting' && start ? t('dock.booking.waiting', { time: start }) : step, { active: true });
}

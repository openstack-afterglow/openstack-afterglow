import { t } from '$lib/i18n/ns/tutorial';
import type { TourStep } from '../tours';

const PAGE = '/dashboard/compute/gpu-reservations';
const PANEL = '[data-tour="gpu-create-panel"]';
const CANCEL = '[data-tour="wizard-cancel"]';
const VPN_TAB = '[data-tour="gpu-tab-vpn"]';
const missing = (selector: string): boolean => typeof document === 'undefined' || document.querySelector(selector) === null;

/** Booking a resident instance and connecting to it, for everybody. */
export function gpuReservationSteps(): TourStep[] {
	return [
		{
			element: '[data-tour="gpu-booking-open"]',
			route: PAGE,
			waitTimeoutMs: 20000,
			get title() { return t('tours.gpuReservation.step1.title'); },
			get description() { return t('tours.gpuReservation.step1.description'); },
			advanceOn: 'click',
		},
		{
			element: '[data-tour="gpu-booking-form"]',
			get title() { return t('tours.gpuReservation.step2.title'); },
			get description() { return t('tours.gpuReservation.step2.description'); },
			advanceOn: 'click',
			advanceElement: '[data-tour="gpu-booking-submit"]',
			cancelElement: '[data-tour="gpu-booking-cancel"]',
		},
		{
			element: '[data-tour="gpu-operation-card"]',
			waitTimeoutMs: 15000,
			get title() { return t('tours.gpuReservation.step3.title'); },
			get description() { return t('tours.gpuReservation.step3.description'); },
		},
		{
			element: VPN_TAB,
			// The tab exists only for people with a booking that needs the VPN.
			skipReadyElement: VPN_TAB,
			skipIf: () => missing(VPN_TAB),
			get title() { return t('tours.gpuReservation.step4.title'); },
			get description() { return t('tours.gpuReservation.step4.description'); },
			advanceOn: 'click',
		},
		{
			element: '[data-tour="gpu-vpn-panel"]',
			skipIf: () => missing(VPN_TAB),
			get title() { return t('tours.gpuReservation.step5.title'); },
			get description() { return t('tours.gpuReservation.step5.description'); },
		},
	];
}

/** Creating a resident instance, for domain managers. Wizard steps are numbered as in the managed sequence. */
export function gpuResidentCreateSteps(): TourStep[] {
	const wizard = (step: 1 | 2 | 3 | 4 | 5): TourStep => ({
		element: PANEL,
		get title() { return t(`tours.gpuResidentCreate.wizard${step}.title`); },
		get description() { return t(`tours.gpuResidentCreate.wizard${step}.description`); },
		advanceOn: 'wizard',
		wizardStep: step,
		cancelElement: CANCEL,
	});
	return [
		{
			element: '[data-tour="gpu-resident-list"]',
			route: `${PAGE}?tab=manage`,
			waitTimeoutMs: 20000,
			get title() { return t('tours.gpuResidentCreate.list.title'); },
			get description() { return t('tours.gpuResidentCreate.list.description'); },
		},
		{
			element: '[data-tour="gpu-resident-open"]',
			route: `${PAGE}?tab=manage`,
			get title() { return t('tours.gpuResidentCreate.open.title'); },
			get description() { return t('tours.gpuResidentCreate.open.description'); },
			advanceOn: 'click',
		},
		wizard(1), wizard(2), wizard(3), wizard(4), wizard(5),
		{
			element: PANEL,
			get title() { return t('tours.gpuResidentCreate.wizard6.title'); },
			get description() { return t('tours.gpuResidentCreate.wizard6.description'); },
			wizardStep: 6,
			advanceOn: 'click',
			advanceElement: '[data-tour="wizard-next"]',
			cancelElement: CANCEL,
		},
		{
			element: '[data-tour="gpu-create-progress"]',
			waitTimeoutMs: 20000,
			get title() { return t('tours.gpuResidentCreate.progress.title'); },
			get description() { return t('tours.gpuResidentCreate.progress.description'); },
			advanceOn: 'click',
			advanceElement: '[data-tour="gpu-create-close"]',
		},
		{
			element: '[data-tour="gpu-operation-card"]',
			waitTimeoutMs: 10000,
			get title() { return t('tours.gpuResidentCreate.card.title'); },
			get description() { return t('tours.gpuResidentCreate.card.description'); },
		},
	];
}

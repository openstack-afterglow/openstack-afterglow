import { sidebarOpen } from '$lib/stores/sidebar';
import { t } from '$lib/i18n/ns/tutorial';
import type { TourStep } from '../tours';

// Self-service application credential tour. The delete anchor exists only on the row this page just issued.
export function accountApiAccessSteps(): TourStep[] {
	return [
		{
			element: '[data-tour="api-access-create"]',
			route: '/dashboard/account/api-access',
			prepare: () => sidebarOpen.close(),
			readyElement: '[data-tour="api-access-create"]:not([disabled])',
			waitTimeoutMs: 20000,
			get title() { return t('tours.accountApiAccess.step1.title'); },
			get description() { return t('tours.accountApiAccess.step1.description'); },
			advanceOn: 'click',
		},
		{
			// The whole form stays usable; a refused save keeps it open with an alert.
			element: '[data-tour="api-access-form"]',
			readyElement: '[data-tour="api-access-submit"]:not([disabled])',
			waitTimeoutMs: 20000,
			popoverSide: 'top',
			get title() { return t('tours.accountApiAccess.step2.title'); },
			get description() { return t('tours.accountApiAccess.step2.description'); },
			advanceOn: 'click',
			advanceElement: '[data-tour="api-access-submit"]',
		},
		{
			element: '[data-tour="api-access-issued"]',
			waitTimeoutMs: 10000,
			rewindOnNew: '[data-tour="api-access-form"] [role="alert"]',
			get title() { return t('tours.accountApiAccess.step3.title'); },
			get description() { return t('tours.accountApiAccess.step3.description'); },
			advanceOn: 'click',
			advanceElement: '[data-tour="api-access-issued-done"]',
		},
		{
			element: '[data-tour="api-access-delete"]',
			waitTimeoutMs: 10000,
			get title() { return t('tours.accountApiAccess.step4.title'); },
			get description() { return t('tours.accountApiAccess.step4.description'); },
			advanceOn: 'click',
		},
		{
			element: '[data-tour="confirm-accept"]',
			get title() { return t('tours.accountApiAccess.step5.title'); },
			get description() { return t('tours.accountApiAccess.step5.description'); },
			advanceOn: 'click',
		},
		{
			element: '[data-tour="api-access-application"]',
			get title() { return t('tours.accountApiAccess.step6.title'); },
			get description() { return t('tours.accountApiAccess.step6.description'); },
		},
	];
}

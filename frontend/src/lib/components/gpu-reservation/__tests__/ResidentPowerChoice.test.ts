import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/gpu-resident';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import ResidentMethodStep from '../create/ResidentMethodStep.svelte';
import GpuResidentReservationForm from '../GpuResidentReservationForm.svelte';

vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.hoisted(() => { vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} })); });

const lane = (id: string, mode: 'resident' | 'on_demand') => ({
	resident_id: id, name: id, status: mode === 'resident' ? 'ready' : 'off', gpu_count: 1, gpu_profile: 'h100',
	power: { mode, state: mode === 'resident' ? 'on' : 'off', failed: false, kept_on: null },
}) as unknown as ResidentInstance;

function open(residents: ResidentInstance[]) {
	const start = new Date(Math.ceil((Date.now() + 5 * 60_000) / 60_000) * 60_000);
	render(GpuResidentReservationForm, {
		residents, reservations: [], keypairs: [], registeredKeys: [], onopenkeys: vi.fn(), onkeyregistered: vi.fn(),
		editing: null, draft: { residentId: residents[0].resident_id, start: start.getTime(), end: start.getTime() + 3_600_000, gpuIndices: null },
		loading: false, now: Date.now(), leadMinutes: 30, timezone: 'UTC', statusLabel: (status: string) => status,
		onsaved: vi.fn(), oncancel: vi.fn(),
	} as never);
	return () => Date.parse(document.querySelector<HTMLInputElement>('#gpu-resident-start')!.value);
}
const radio = (label: string) => screen.getByRole<HTMLInputElement>('radio', { name: new RegExp(`^${label}`) });

describe('power mode in the booking form', () => {
	afterEach(cleanup);

	it('comes first, lists only instances of the mode and moves the start past the lead time', async () => {
		const start = open([lane('always', 'resident'), lane('sleeping', 'on_demand')]);
		const form = document.querySelector('form[data-tour="gpu-booking-form"]')!;
		expect(form.firstElementChild?.tagName).toBe('FIELDSET');
		expect(screen.getByText(t('power.residentHelp'))).toBeTruthy();
		expect(screen.getByText(t('power.onDemandHelp'))).toBeTruthy();
		expect(start()).toBeLessThan(Date.now() + 30 * 60_000);

		await fireEvent.click(radio(t('power.onDemand')));
		const lanes = document.querySelector<HTMLSelectElement>('#gpu-resident-lane')!;
		expect([...lanes.options].map((option) => option.value).filter(Boolean)).toEqual(['sleeping']);
		expect(start()).toBeGreaterThanOrEqual(Date.now() + 29 * 60_000);
		expect(screen.getByText(t('power.lead', { minutes: 30 }))).toBeTruthy();
		expect(screen.queryByText(tr('error.gpu_reservation_start_must_be_future'))).toBeNull();
	});

	it('does not offer the non-resident mode when no instance has it', () => {
		open([lane('always', 'resident')]);
		expect(radio(t('power.onDemand')).disabled).toBe(true);
		expect(radio(t('power.resident')).checked).toBe(true);
	});
});

describe('power mode in the creation wizard', () => {
	afterEach(cleanup);

	it.each(['managed', 'linked', 'external'] as const)('comes first and keeps %s instances honest', (management) => {
		const draft = {
			powerMode: 'resident', selectPowerMode: vi.fn(), management, projectId: '', checks: null, preflight: null,
			selectProject: vi.fn(), selectManagement: vi.fn(), recheck: vi.fn(), blocks: [], warnings: [],
		};
		const { container } = render(ResidentMethodStep, { draft, projects: [], externalEnabled: true } as never);
		expect(container.querySelector('fieldset')).toBe(radio(t('power.resident')).closest('fieldset'));
		expect(radio(t('power.onDemand')).disabled).toBe(management !== 'managed');
		expect(screen.queryByText(t('power.unsupported')) !== null).toBe(management !== 'managed');
	});
});

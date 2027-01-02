import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/gpu-resident';
import { writable } from 'svelte/store';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import ResidentMethodStep from '../create/ResidentMethodStep.svelte';
import GpuResidentReservationForm from '../GpuResidentReservationForm.svelte';

vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({}), canWrite: writable(true) }));
vi.hoisted(() => { vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} })); });

const lane = (id: string, mode: 'resident' | 'on_demand'): ResidentInstance => ({
	resident_id: id, name: id, status: mode === 'resident' ? 'ready' : 'off', ready: mode === 'resident', gpu_count: 1, gpu_profile: 'h100',
	power: { mode, state: mode === 'resident' ? 'on' : 'off', failed: false, kept_on: null },
});
const NOW = Date.UTC(2026, 11, 27, 12, 55);
const START = NOW + 5 * 60_000;
const HOUR = 3_600_000;
const lanes = [lane('always', 'resident'), lane('sleeping', 'on_demand')];
const startInput = () => document.querySelector<HTMLInputElement>('#gpu-resident-start')!;
const endInput = () => document.querySelector<HTMLInputElement>('#gpu-resident-end')!;
const select = () => document.querySelector<HTMLSelectElement>('#gpu-resident-lane')!;
const time = (input: HTMLInputElement) => Date.parse(input.value);
const leadText = () => t('power.lead', { minutes: 30 });

function open(residentId: string, defaultWindow?: boolean) {
	render(GpuResidentReservationForm, {
		residents: lanes, reservations: [], keypairs: [], registeredKeys: [], onopenkeys: vi.fn(), onkeyregistered: vi.fn(),
		editing: null, draft: { residentId, start: START, end: START + HOUR, defaultWindow },
		loading: false, now: NOW, leadMinutes: 30, timezone: 'UTC', statusLabel: (status: string) => status,
		onsaved: vi.fn(), oncancel: vi.fn(),
	});
}
const radio = (label: string) => screen.getByRole<HTMLInputElement>('radio', { name: new RegExp(`^${label}`) });

describe('instance lead time in the booking form', () => {
	afterEach(cleanup);

	it('shows both instances without showing a policy and adjusts only the suggested time', async () => {
		open('always', true);
		expect([...select().options].map(option => option.value)).toEqual(['', 'always', 'sleeping']);
		expect(screen.queryByText(t('power.title'))).toBeNull();
		expect(screen.queryByText(t('power.residentHelp'))).toBeNull();
		expect(screen.queryByText(t('power.onDemandHelp'))).toBeNull();
		expect(time(startInput())).toBe(START);
		await fireEvent.change(select(), { target: { value: 'sleeping' } });
		expect(time(startInput())).toBeGreaterThanOrEqual(NOW + 30 * 60_000);
		expect(time(endInput()) - time(startInput())).toBe(HOUR);
		expect(screen.queryByText(leadText())).toBeNull();
		await fireEvent.change(select(), { target: { value: 'always' } });
		expect(time(startInput())).toBe(START);
	});

	it('uses the lead time when opening with a non-resident instance already chosen', () => {
		open('sleeping', true);
		expect(select().value).toBe('sleeping');
		expect(time(startInput())).toBeGreaterThanOrEqual(NOW + 30 * 60_000);
		expect(screen.queryByText(leadText())).toBeNull();
	});

	it('keeps an explicit calendar start and explains why it is too early only for the chosen instance', async () => {
		open('sleeping');
		expect(time(startInput())).toBe(START);
		expect(select().value).toBe('sleeping');
		expect(screen.getByRole('alert').textContent).toBe(leadText());
		await fireEvent.change(select(), { target: { value: 'always' } });
		expect(time(startInput())).toBe(START);
		expect(screen.queryByText(leadText())).toBeNull();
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

import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildMockAuth } from '$lib/mockup/auth';
import type { MockupProfileId } from '$lib/mockup/contracts';
import { mockGpuReservations } from '$lib/mockup/gpuReservations';
import type { OwnGpuReservation, ResidentStatus } from '$lib/types/gpuReservation';
import type { ProtectionOverview, ProtectionPlan } from '$lib/types/residentProtection';
import { enterMockAuth, exitMockAuth } from '$lib/stores/auth';
import { canStartTour } from '../access';
import { gpuReservationSteps, gpuResidentCreateSteps, gpuVolumeSteps } from '../steps/gpu-reservations';

const BASE = '/api/v1/gpu-reservations';
const call = <T>(method: string, path: string, body: unknown = null, profile: MockupProfileId = 'admin', query = ''): T =>
	mockGpuReservations(method, path, new URLSearchParams(query), body, profile) as T;

function sources(folder: string): string {
	return readdirSync(folder, { withFileTypes: true }).map((entry) => {
		const path = join(folder, entry.name);
		if (entry.isDirectory()) return entry.name.startsWith('__') ? '' : sources(path);
		return entry.name.endsWith('.svelte') ? readFileSync(path, 'utf8') : '';
	}).join('\n');
}

describe('GPU reservation tours', () => {
	it('points only at elements that exist in the product', () => {
		const markup = sources('src/lib') + sources('src/routes/dashboard/compute/gpu-reservations');
		for (const step of [...gpuReservationSteps(), ...gpuResidentCreateSteps(), ...gpuVolumeSteps()]) {
			for (const selector of [step.element, step.advanceElement, step.cancelElement, step.skipReadyElement]) {
				const name = selector?.match(/data-tour="([^"]+)"/)?.[1];
				if (selector) expect(name, selector).toBeTruthy();
				if (name) expect(new RegExp(`(data-tour|dataTour)(=|: )(\\{[^}]*\\? )?['"]${name}['"]`).test(markup), name).toBe(true);
			}
		}
	});

	it('follows the six steps of the wizard by the person\'s own input', () => {
		const wizard = gpuResidentCreateSteps().filter((step) => step.wizardStep !== undefined);
		expect(wizard.map((step) => step.wizardStep)).toEqual([1, 2, 3, 4, 5, 6]);
		expect(wizard.slice(0, 5).every((step) => step.advanceOn === 'wizard')).toBe(true);
	});

	it('starts only on example data, and the manager tour only in the administrator view', () => {
		exitMockAuth();
		expect(canStartTour('gpu-reservation')).toBe(false);
		expect(canStartTour('gpu-resident-create')).toBe(false);
		enterMockAuth(buildMockAuth('on', '/dashboard'), 'on');
		expect(canStartTour('gpu-reservation')).toBe(true);
		expect(canStartTour('gpu-resident-create')).toBe(false);
		enterMockAuth(buildMockAuth('admin', '/dashboard'), 'admin');
		expect(canStartTour('gpu-resident-create')).toBe(true);
		exitMockAuth();
	});
});

describe('volume tour', () => {
	it('starts as soon as the booking is on screen, and skips its first step when that booking is already open', () => {
		const [first] = gpuVolumeSteps();
		document.body.innerHTML = '<button data-tour="gpu-booking-own"></button>';
		expect(document.querySelector(first.skipReadyElement!)).not.toBeNull();
		expect(first.skipIf!()).toBe(false);
		document.body.innerHTML = '<section data-tour="gpu-volumes"></section>';
		expect(document.querySelector(first.skipReadyElement!)).not.toBeNull();
		expect(first.skipIf!()).toBe(true);
		document.body.innerHTML = '';
	});
});

describe('example data of the GPU reservation tours', () => {
	beforeEach(() => { vi.useFakeTimers({ now: Date.parse('2026-12-26T00:00:00Z') }); });
	afterEach(() => { vi.useRealTimers(); });
	const rows = () => call<{ residents: ResidentStatus[] }>('GET', `${BASE}/resident-instances/status`).residents;

	it('refuses the manager interface to an ordinary user', () => {
		for (const path of ['status', 'preflight', 'preflight/private-only']) {
			expect(() => call('GET', `${BASE}/resident-instances/${path}`, null, 'on')).toThrow('domain_manager_required');
		}
		expect(call<{ can_manage: boolean }>('GET', `${BASE}/settings`, null, 'on').can_manage).toBe(false);
	});

	it('shows working, stuck and failed instances', () => {
		expect(new Set(rows().map((row) => `${row.status}/${row.ssh}`)).size).toBeGreaterThan(2);
		expect(rows().filter((row) => row.status !== 'ready').every((row) => row.last_error_code)).toBe(true);
	});

	it('moves a created instance through every step', () => {
		call('POST', `${BASE}/resident-instances`, { resident_id: 'new', name: 'new-lab', management: 'managed', boot_volume_size_gb: 20 });
		const seen: string[] = [];
		for (let second = 0; second < 30; second += 1) {
			const phase = rows().find((row) => row.resident_id === 'new')!.phase;
			if (seen.at(-1) !== phase) seen.push(phase);
			vi.advanceTimersByTime(1000);
		}
		expect(seen).toEqual(['queued', 'creating', 'booting', 'ssh', 'ready']);
	});

	it('lets the disk step be finished and keeps the chosen protection', () => {
		const plan = call<ProtectionPlan>('POST', `${BASE}/resident-protection/plan`, { snapshot_daily: 3, backup_weekly: 2, resident_ids: [], new_disk_gb: 20 });
		expect(plan.fits).toBe(true);
		call('POST', `${BASE}/resident-instances`, { resident_id: 'kept', name: 'kept-lab', management: 'managed', boot_volume_size_gb: 20, protection: { snapshot_daily: 4, backup_weekly: 0, force: true } });
		const row = call<ProtectionOverview>('GET', `${BASE}/resident-protection`).residents.find((entry) => entry.resident_id === 'kept');
		expect(row).toMatchObject({ state: 'on', snapshot: { keep_daily: 4 }, backup: null });
		expect(() => call('GET', `${BASE}/resident-protection`, null, 'on')).toThrow('domain_manager_required');
	});

	it('refuses SSH from outside for a private-only instance', () => {
		const answer = call<{ refusal: string | null }>('GET', `${BASE}/resident-instances/preflight/private-only`, null, 'admin', '');
		expect(answer.refusal).toBeNull();
		const group = call<{ security_groups: { name: string; ssh: string }[] }>('GET', `${BASE}/resident-instances/preflight`).security_groups.find((row) => row.ssh === 'open');
		expect(call<{ refusal: string | null }>('GET', `${BASE}/resident-instances/preflight/private-only`, null, 'admin', `security_group=${group!.name}`).refusal).toBe('gpu_vpn_security_group_open');
	});

	it('makes a volume in the running example booking, and only with consent', () => {
		const running = `${BASE}/resident-instances/mock-resident-2/volumes/loans`;
		const body = { name: 'results', size_gb: 20 };
		expect(() => call('POST', `${running}/new`, body, 'on')).toThrow('gpu_volume_loan_transfer_consent');
		const made = call<{ id: string; step: string }>('POST', `${running}/new`, { ...body, accept_transfer: true }, 'on');
		expect(made.step).toBe('new');
		vi.advanceTimersByTime(10_000);
		expect(call<{ loans: object[] }>('GET', running, null, 'on').loans[0]).toMatchObject({ step: 'mounted', home_path: '~/data/results', initialize: false });
		call('POST', `${running}/${made.id}/release`, {}, 'on');
		expect(call<{ loans: object[] }>('GET', running, null, 'on').loans[0]).toMatchObject({ step: 'returned', home_path: null });
		expect(() => call('POST', `${BASE}/resident-instances/mock-resident-1/volumes/loans/new`, { ...body, accept_transfer: true }, 'on')).toThrow('active_booking_required');
	});

	it('keeps a booking to its own example person', () => {
		const resident = rows().find((row) => row.status === 'ready')!.resident_id;
		const start = Date.now() + 40 * 3_600_000;
		call('POST', `${BASE}/resident`, { reservation_id: 'mine', resident_id: resident, starts_at: new Date(start).toISOString(), ends_at: new Date(start + 3_600_000).toISOString() }, 'on');
		expect(call<OwnGpuReservation>('GET', `${BASE}/mine`, null, 'on')).toMatchObject({ status: 'scheduled', can_manage: true });
		expect(() => call('GET', `${BASE}/unknown`, null, 'on')).toThrow('gpu_reservation_not_found');
	});
});

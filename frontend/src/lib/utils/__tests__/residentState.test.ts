import { describe, expect, it } from 'vitest';
import { t } from '$lib/i18n/ns/gpu-operations';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tv } from '$lib/i18n/ns/gpu-vpn';
import type { ResidentStatus } from '$lib/types/gpuReservation';
import { gpuProblem } from '../gpuProblems';
import { residentStalled, residentStateView, SSH_GRACE_MS } from '../residentState';

const NOW = Date.parse('2026-12-26T00:00:00Z');
const row = (values: Partial<ResidentStatus> = {}): ResidentStatus => ({
	resident_id: 'one', name: 'Lab', gpu_profile: 'H100', gpu_count: 1, status: 'ready', ready: true, instance_id: 'srv', last_error_code: null,
	phase: 'ready', created_at: new Date(NOW - 3_600_000).toISOString(), changed_at: new Date(NOW).toISOString(),
	check: { checked_at: new Date(NOW - 10_000).toISOString(), state: 'current' }, ssh: 'ok', fixed_ip: null, access_mode: 'public',
	bookings: { current: [], next: null, count: 0 }, resize: null, volumes: { total: 0, working: 0, failed: 0 },
	vpn: { enabled: false, gateway: null, last_error_code: null }, ...values,
});
const starting = (values: Partial<ResidentStatus>): ResidentStatus => row({ status: 'starting', ready: false, phase: 'booting', ssh: 'waiting', ...values });

describe('the state of a resident instance', () => {
	it('is healthy only with a ready instance, working SSH, a recent check and a recent answer', () => {
		expect(residentStateView(row(), NOW, true)).toMatchObject({ healthy: true, tone: 'success', reason: null });
		for (const [values, fresh] of [
			[{}, false],
			[{ check: { checked_at: null, state: 'unknown' } }, true],
			[{ check: { checked_at: new Date(NOW - 3_600_000).toISOString(), state: 'stale' } }, true],
			[{ ssh: 'failed' }, true],
			[{ last_error_code: 'gpu_resident_policy_unavailable' }, true],
			[{ status: 'something_new', ready: false }, true],
		] as [Partial<ResidentStatus>, boolean][]) {
			const view = residentStateView(row(values), NOW, fresh);
			expect(view.healthy, JSON.stringify(values)).toBe(false);
			expect(view.tone, JSON.stringify(values)).not.toBe('success');
		}
	});

	it('names the step while an instance is created', () => {
		expect(residentStateView(starting({ phase: 'creating', status: 'provisioning', instance_id: null }), NOW, true).step)
			.toEqual({ label: t('step.creating'), index: 2, total: 5 });
		expect(residentStateView(starting({ management: 'linked', phase: 'ssh', ssh: 'failed' }), NOW, true).step)
			.toEqual({ label: t('step.connecting'), index: 2, total: 3 });
	});

	it('does not call refused SSH a problem before the guest had time to boot', () => {
		const code = 'gpu_resident_management_ssh_unavailable';
		const young = starting({ phase: 'ssh', ssh: 'failed', last_error_code: code, created_at: new Date(NOW - 60_000).toISOString() });
		expect(residentStalled(young, NOW)).toBe(false);
		expect(residentStateView(young, NOW, true)).toMatchObject({ tone: 'info', reason: null });
		const old = { ...young, created_at: new Date(NOW - SSH_GRACE_MS - 1).toISOString() };
		expect(residentStalled(old, NOW)).toBe(true);
		expect(residentStateView(old, NOW, true)).toMatchObject({ tone: 'warning', label: t('state.needsAction'), reason: t('reason.ssh'), action: t('action.ssh') });
	});

	it('shows a cause that only a person can remove at once, as an error', () => {
		const closed = starting({ phase: 'ssh', ssh: 'failed', last_error_code: 'gpu_resident_ssh_port_closed', created_at: new Date(NOW - 1000).toISOString() });
		expect(residentStalled(closed, NOW)).toBe(true);
		expect(residentStateView(closed, NOW, true)).toMatchObject({ tone: 'danger', label: tr('resident.status.error'), reason: tv('error.sshClosed') });
	});

	it('explains every error in a sentence with a next step', () => {
		const missing = residentStateView(row({ status: 'error', ready: false, last_error_code: 'gpu_resident_instance_missing', ssh: 'unknown' }), NOW, true);
		expect(missing).toMatchObject({ tone: 'danger', reason: t('reason.missing'), action: t('action.recreate') });
		const unknown = residentStateView(row({ status: 'error', ready: false, last_error_code: 'gpu_resident_brand_new' }), NOW, true);
		expect(unknown.reason).toBe(t('reason.other', { code: 'gpu_resident_brand_new' }));
		expect(unknown.reason).not.toBe('gpu_resident_brand_new');
		expect(unknown.action).toBe(t('action.inspect'));
	});

	it('sends the person who booked to a manager for a fault of the instance', () => {
		expect(gpuProblem('gpu_resident_ssh_port_closed', 'booker').action).toBe(t('action.askManager'));
		expect(gpuProblem('gpu_resident_ssh_port_closed', 'manager').action).toBeNull();
		expect(gpuProblem('gpu_reservation_window_elapsed', 'booker').action).toBe(t('action.rebook'));
	});
});

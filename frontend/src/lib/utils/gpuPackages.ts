import { t } from '$lib/i18n/ns/gpu-packages';
import { t as tg } from '$lib/i18n/ns/gpu-reservation';

export const PACKAGES_PATH = '/api/v1/gpu-reservations/resident-packages';

export type UpdateMode = 'none' | 'all' | 'security';

export interface PackageRequest { update: UpdateMode; packages: string[]; include_gpu: boolean; removals: string[] }
export interface GpuState {
	state: 'ok' | 'absent' | 'mismatch' | 'failed' | 'timeout';
	kernel_version: string | null;
	library_version: string | null;
	devices: number;
}
export interface PackageOperation {
	id: string;
	resident_id: string;
	kind: 'check' | 'run' | 'reboot';
	status: 'working' | 'succeeded' | 'partial' | 'failed' | 'cancelled';
	step: string;
	phase: string | null;
	error_code: string | null;
	cancel_requested: boolean;
	request: PackageRequest;
	actor: string;
	created_at: string;
	started_at: string | null;
	finished_at: string | null;
	report: {
		os: { id: string; version: string } | null;
		kernel: string | null;
		totals: { pending: number; security: number; held: number; changed: number } | null;
		steps: Record<string, { state: 'done' | 'planned' | 'unchanged' | 'failed'; code: string | null }> | null;
		warnings: string[] | null;
		gpu: GpuState | null;
		gpu_before: GpuState | null;
		reboot_required: boolean | null;
	} | null;
}
export interface PackageDetail extends PackageOperation {
	pending: { name: string; old: string; new: string; security: boolean; hold: 'protected' | 'system' | null }[] | null;
	changed: { action: 'installed' | 'upgraded' | 'removed'; name: string; old: string | null; new: string | null }[] | null;
	plan: { step: string; action: 'install' | 'upgrade'; name: string; old: string | null; new: string }[] | null;
	removals: { step: string; name: string }[] | null;
	blocked: string[] | null;
	unknown: string[] | null;
	log: string;
}
export interface PackageBooking { id: string; user: string | null; status: string; starts_at: string; ends_at: string }
export interface PackageInstance {
	resident_id: string;
	name: string;
	gpu_count: number;
	status: string;
	/** False for a server outside of OpenStack whose manager has not allowed restarts. */
	reboot_allowed?: boolean;
	blocker: string | null;
	operation: PackageOperation | null;
	reported: PackageOperation | null;
	/** The check that a run may repeat. */
	check_id: string | null;
	removals: string[];
	affected: PackageBooking[];
}
export interface PackageView { instances: PackageInstance[]; max_packages: number }
export interface PackageAnswer { items: { resident_id: string; operation: PackageOperation | null; error_code: string | null }[] }

const SPEC = /^([a-z0-9][a-z0-9+.-]{1,99})(:[a-z0-9][a-z0-9-]{1,19})?(=[0-9][A-Za-z0-9.+~:-]{0,99})?$/;

/** The entered names, and those the server would refuse. The server decides; this only answers sooner. */
export function parsePackages(text: string): { names: string[]; invalid: string[] } {
	const names = [...new Set(text.split(/[\s,]+/).filter(Boolean))];
	return { names, invalid: names.filter((name) => {
		const match = SPEC.exec(name);
		return !match || /(\.deb|[-.])$/.test(match[1]);
	}) };
}

/** A confirmation is for exactly these bookings. */
export function bookingsKey(bookings: PackageBooking[]): string {
	return bookings.map((row) => row.id).join();
}

export function packageOsText(os: { id: string; version: string }): string {
	const name = os.id === 'ubuntu' ? 'Ubuntu' : os.id === 'debian' ? 'Debian' : os.id;
	return os.version === '-' ? name : `${name} ${os.version}`;
}

export function packagePhaseText(operation: PackageOperation): string {
	switch (operation.phase) {
		case 'prepare': return t('phase.prepare');
		case 'refresh': return t('phase.refresh');
		case 'waiting_lock': return t('phase.lock');
		case 'plan': return t('phase.plan');
		case 'download': return t('phase.download');
		case 'upgrade': return t('phase.upgrade');
		case 'install': return t('phase.install');
		case 'finish': return t('phase.finish');
		case 'reboot': return t('phase.reboot');
		default: return t('phase.queued');
	}
}

export function packageKindText(kind: PackageOperation['kind']): string {
	return kind === 'check' ? t('kind.check') : kind === 'run' ? t('kind.run') : t('kind.reboot');
}

export function packageStatusText(status: PackageOperation['status']): string {
	switch (status) {
		case 'working': return t('status.working');
		case 'succeeded': return t('status.succeeded');
		case 'partial': return t('status.partial');
		case 'cancelled': return t('status.cancelled');
		default: return t('status.failed');
	}
}

export function packageStatusTone(status: PackageOperation['status']): 'info' | 'success' | 'warning' | 'danger' | 'neutral' {
	return ({ working: 'info', succeeded: 'success', partial: 'warning', failed: 'danger', cancelled: 'neutral' } as const)[status] ?? 'neutral';
}

export function gpuStateText(gpu: GpuState): string {
	switch (gpu.state) {
		case 'ok': return t('gpu.ok', { count: gpu.devices, version: gpu.library_version ?? '—' });
		case 'absent': return t('gpu.absent');
		case 'mismatch': return t('gpu.mismatch', { kernel: gpu.kernel_version ?? '—', library: gpu.library_version ?? '—' });
		case 'timeout': return t('gpu.timeout');
		default: return t('gpu.failed');
	}
}

export function packageWarningText(code: string): string {
	return code === 'holds_left' ? t('warning.holds') : packageErrorText(code);
}

/** Why an operation was refused, stopped or is only partly done. Internal codes are never shown. */
export function packageErrorText(code: string | null): string {
	switch (code?.replace(/^gpu_resident_packages_/, '')) {
		case 'in_progress': return t('error.inProgress');
		case 'confirmation': return t('error.confirmation');
		case 'check_required': return t('error.checkRequired');
		case 'nothing_requested': return t('error.nothing');
		case 'removal_required': return t('error.removal');
		case 'removals_changed': case 'plan_changed': return t('error.changed');
		case 'reboot_not_required': return t('error.rebootNotRequired');
		case 'reboot_not_allowed': return t('error.rebootNotAllowed');
		case 'gpu_not_allowed': return t('error.gpuNotAllowed');
		case 'account': return t('error.account');
		case 'not_ready': return t('error.notReady');
		case 'volume_busy': return t('error.volumeBusy');
		case 'volumes_borrowed': return t('error.borrowed');
		case 'volumes_shared': return t('error.shared');
		case 'unreachable': case 'reply_invalid': return t('error.unreachable');
		case 'slow': return t('error.slow');
		case 'cancelled': return t('error.cancelled');
		case 'dependencies': case 'held_changed': return t('error.dependencies');
		case 'disk_space': return t('error.disk');
		case 'download_failed': return t('error.download');
		case 'refresh_incomplete': return t('error.refresh');
		case 'unauthenticated': return t('error.signature');
		case 'downgrade': return t('error.downgrade');
		case 'dpkg_interrupted': return t('error.dpkgInterrupted');
		case 'gpu_broken': return t('error.gpu');
		case 'interrupted': case 'state_lost': return t('error.interrupted');
		case 'locked': return t('error.locked');
		case 'package_unknown': return t('error.unknown');
		case 'version_unknown': return t('error.version');
		case 'protected_dependency': case 'protected_package': return t('error.protected');
		case 'reboot_failed': return t('error.reboot');
		case 'unsupported': case 'unsupported_os': case 'unsupported_guest': return t('error.unsupported');
		case 'gpu_resident_resize_in_progress': case 'gpu_resident_resizing': return t('error.resizing');
		case 'gpu_resident_host_key_mismatch': return tg('error.gpu_resident_host_key_mismatch');
		default: return t('error.other');
	}
}

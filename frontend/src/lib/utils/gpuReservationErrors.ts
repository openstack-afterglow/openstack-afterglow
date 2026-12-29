import { quotaBlockedText, quotaUsageText } from './gpuBookingQuota';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as resident } from '$lib/i18n/ns/gpu-resident';
import { t as external } from '$lib/i18n/ns/gpu-external';
import { packageErrorText } from './gpuPackages';
import { isVpnErrorCode, vpnErrorText } from './gpuVpnErrors';
import { leaveErrorText } from './residentLeave';
import { residentDiskErrorText } from './residentProtection';

type ErrorKey = Parameters<typeof t>[0];

const KNOWN: ReadonlySet<string> = new Set([
	'gpu_reservation_domain_window_full',
	'gpu_reservation_project_window_full',
	'gpu_resident_window_taken',
	'gpu_resident_user_window_taken',
	'gpu_resident_gpu_indices_invalid',
	'gpu_reservation_mode_has_open_reservations',
	'gpu_reservation_mode_has_resident_instances',
	'gpu_reservation_mode_resident',
	'gpu_reservation_mode_on_demand',
	'gpu_resident_mode_required',
	'gpu_resident_name_taken',
	'gpu_resident_limit_reached',
	'gpu_resident_has_open_reservations',
	'gpu_resident_not_found',
	'gpu_resident_instance_not_found',
	'gpu_resident_instance_not_gpu',
	'gpu_resident_instance_already_linked',
	'gpu_resident_instance_not_active',
	'gpu_resident_no_reachable_address',
	'gpu_resident_management_account_invalid',
	'gpu_resident_management_ssh_unavailable',
	'gpu_resident_host_key_mismatch',
	'gpu_resident_ssh_config_unsupported',
	'gpu_resident_ssh_config_invalid',
	'gpu_resident_processes_remain',
	'gpu_resident_previous_booking_cleanup',
	'gpu_resident_gpu_uuid_unavailable',
	'gpu_resident_gpu_mig_unsupported',
	'gpu_reservation_key_unavailable',
	'gpu_reservation_key_invalid',
	'gpu_booking_keys_resident_only',
	'gpu_booking_keys_ended',
	'gpu_booking_key_limit',
	'gpu_reservation_changed',
	'gpu_reservation_not_editable',
	'gpu_reservation_already_started',
	'gpu_reservation_start_must_be_future',
	'gpu_reservation_start_too_far',
	'gpu_reservation_time_step_invalid',
	'gpu_reservation_project_write_required',
	'gpu_reservation_storage_unavailable',
	'gpu_reservation_extension_ended',
	'gpu_reservation_extension_not_later',
	'gpu_reservation_extension_too_long',
	'gpu_reservation_not_active',
	'gpu_reservation_pool_inactive',
	'gpu_reservation_policy_unavailable',
	'gpu_ssh_key_limit_reached',
	'gpu_ssh_key_not_found',
	'gpu_ssh_key_github_rate_limited',
	'gpu_ssh_key_github_unavailable',
	'gpu_ssh_key_github_not_found',
	'gpu_ssh_key_github_no_keys',
	'gpu_ssh_key_github_unsupported',
	'gpu_ssh_key_github_too_many',
	'gpu_ssh_key_github_account_changed',
]);

type ExternalKey = Parameters<typeof external>[0];
const EXTERNAL: ReadonlySet<string> = new Set([
	'address_refused', 'address_openstack', 'address_unverified', 'unreachable', 'login_failed', 'sudo', 'systemd', 'sshd_layout',
	'sshd_allow_list', 'tools', 'reply_invalid', 'too_many_checks', 'already_registered', 'still_reachable', 'server_removed', 'reboot_confirmation',
	'setup_no_address', 'setup_too_many', 'setup_busy', 'setup_not_found', 'setup_unavailable', 'setup_interrupted', 'setup_failed', 'setup_port',
	'setup_not_manager', 'setup_packages_later', 'setup_packages_failed',
]);

function externalErrorText(code: string): string {
	const key = code.slice('gpu_external_'.length);
	if (key === 'disabled') return external('disabled');
	if (key === 'removal_changed' || key === 'removal_confirmation') return external('error.changed');
	return external(EXTERNAL.has(key) ? `error.${key}` as ExternalKey : 'error.other');
}

export function reservationErrorCodeText(code: string): string | undefined {
	if (code === 'gpu_resident_power_starting') return resident('power.starting');
	if (code === 'gpu_resident_power_on_failed') return resident('power.failed');
	if (code === 'gpu_resident_power_unsupported') return resident('power.unsupported');
	if (code === 'gpu_reservation_power_off_confirmation') return resident('power.confirm');
	if (code === 'gpu_reservation_start_too_soon') return resident('power.tooSoon');
	if (code === 'gpu_resident_external_unsupported') return external('error.unsupported');
	if (code === 'gpu_resident_account_refused') return external('error.account');
	if (code.startsWith('gpu_external_')) return externalErrorText(code);
	const leaving = leaveErrorText(code);
	if (leaving) return leaving;
	if (code === 'gpu_resident_has_volumes') return resident('volumes.hasVolumes');
	if (code === 'gpu_resident_resizing' || code === 'gpu_resident_resize_in_progress') return resident('resize.inProgress');
	if (code === 'gpu_resident_resize_attention') return resident('resize.attention');
	// Another manager action, such as a resize or a removal, meets a package operation.
	if (code.startsWith('gpu_resident_packages_')) return packageErrorText(code);
	if (isVpnErrorCode(code)) return vpnErrorText(code);
	if (KNOWN.has(code)) return t(`error.${code}` as ErrorKey);
	return residentDiskErrorText(code);
}

/** Localized text for a reservation API failure; raw server codes are never shown to people. */
export function reservationErrorText(error: unknown, fallback: string): string {
	if (error instanceof ApiError) {
		if (error.bookingQuota) {
			const { used, limit } = error.bookingQuota;
			return [quotaUsageText(used, limit), quotaBlockedText(error.bookingQuota)].filter(Boolean).join(' ');
		}
		const text = reservationErrorCodeText(error.message);
		if (text) return text;
		if (error.status >= 400 && error.status < 500 && /^gpu_(reservation|resident|ssh_key)_[a-z_]+$/.test(error.message)) {
			return t('error.generic');
		}
		return error.message || fallback;
	}
	return fallback;
}

/**
 * Run a reservation mutation so every consumer, including the generic mutation toast, sees localized text
 * instead of the server's internal code.
 */
export async function withLocalizedReservationErrors<T>(run: () => Promise<T>): Promise<T> {
	try {
		return await run();
	} catch (caught) {
		if (caught instanceof ApiError) {
			const text = reservationErrorText(caught, caught.message);
			if (text !== caught.message) throw new ApiError(caught.status, text, caught.code);
		}
		throw caught;
	}
}

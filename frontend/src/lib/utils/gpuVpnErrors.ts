import { t } from '$lib/i18n/ns/gpu-vpn';

/** Localized text for a reservation VPN code; raw server codes are never shown to people. */
export function vpnErrorText(code: string): string {
	switch (code) {
		case 'gpu_vpn_waygate_disabled':
		case 'gpu_vpn_waygate_too_old':
		case 'gpu_vpn_waygate_unavailable':
			return t('error.unavailable');
		case 'gpu_vpn_project_membership_required':
		case 'gpu_vpn_owner_not_eligible':
		case 'gpu_vpn_gateway_forbidden':
		case 'gpu_vpn_download_refused':
			return t('error.membership');
		case 'gpu_vpn_reservation_required':
			return t('error.booking');
		case 'gpu_vpn_withdrawal_unconfirmed':
			return t('error.closing');
		case 'gpu_vpn_destination_policy_unsupported':
		case 'gpu_vpn_enforcement_unconfirmed':
			return t('gateway.unsupported');
		case 'gpu_vpn_profile_missing':
		case 'gpu_vpn_profile_rejected':
		case 'gpu_vpn_profile_identity_unverified':
		case 'gpu_vpn_configuration_invalid':
			return t('error.profile');
		case 'gpu_vpn_destination_refused':
			return t('error.addressRefused');
		case 'gpu_vpn_already_issued':
			return t('profile.downloaded');
		case 'gpu_vpn_changed':
		case 'gpu_vpn_profile_not_ready':
		case 'gpu_vpn_profile_not_found':
		case 'gpu_vpn_gateway_not_found':
		case 'gpu_vpn_not_enabled':
			return t('error.changed');
		case 'gpu_vpn_network_pending':
			return t('gateway.networkPending');
		case 'gpu_vpn_gateway_deleting':
			return t('gateway.deleting');
		case 'gpu_vpn_gateway_failed':
		case 'gpu_vpn_gateway_missing':
			return t('gateway.failed');
		case 'gpu_vpn_gateway_in_use':
			return t('error.inUse');
		case 'gpu_vpn_gateway_delete_unconfirmed':
			return t('error.deleteUnconfirmed');
		case 'gpu_vpn_gateway_removing':
			return t('error.replacing');
		case 'gpu_vpn_delegation_unavailable':
			return t('error.delegation');
		case 'gpu_resident_private_address_unreachable':
			return t('error.privateUnreachable');
		case 'gpu_vpn_management_unconfigured':
			return t('error.managementSetup');
		case 'gpu_vpn_management_network_unrouted':
			return t('error.managementRoute');
		case 'gpu_resident_management_address_unreachable':
			return t('error.managementUnreachable');
		case 'gpu_resident_floating_ip_unavailable':
			return t('error.floatingIp');
		case 'gpu_vpn_security_group_open':
			return t('error.groupOpen');
		case 'gpu_vpn_private_network_required':
			return t('error.privateNetwork');
		case 'gpu_resident_ssh_port_closed':
			return t('error.sshClosed');
		case 'gpu_resident_security_group_in_use':
			return t('error.groupInUse');
		case 'gpu_resident_vpn_release_pending':
			return t('error.releasePending');
		default:
			return t('error.generic');
	}
}

/** Resident codes about how the instance is reached; their texts live with the VPN ones. */
const RESIDENT_CODES: ReadonlySet<string> = new Set([
	'gpu_resident_private_address_unreachable',
	'gpu_resident_management_address_unreachable',
	'gpu_resident_floating_ip_unavailable',
	'gpu_resident_ssh_port_closed',
	'gpu_resident_security_group_in_use',
	'gpu_resident_vpn_release_pending',
]);

export function isVpnErrorCode(code: string): boolean {
	return /^gpu_vpn_[a-z_]+$/.test(code) || RESIDENT_CODES.has(code);
}

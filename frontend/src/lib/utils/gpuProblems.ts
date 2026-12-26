import { t } from '$lib/i18n/ns/gpu-operations';
import { reservationErrorCodeText } from './gpuReservationErrors';

export interface GpuProblem {
	reason: string;
	/** What the reader can do next. */
	action: string | null;
}

type Cause = 'ssh' | 'privateAddress' | 'hostKey' | 'address' | 'capacity' | 'temporary' | 'signIn' | 'build'
	| 'outcome' | 'identity' | 'missing' | 'stopped' | 'flavor' | 'vpnRelease' | 'window' | 'key';

const CAUSES: Record<string, Cause> = {
	management_ssh_unavailable: 'ssh',
	private_address_unreachable: 'privateAddress',
	host_key_mismatch: 'hostKey',
	no_reachable_address: 'address',
	waiting_for_capacity: 'capacity',
	capacity_exceeded: 'capacity',
	capacity_in_use: 'capacity',
	preemption_pending: 'capacity',
	reclaimed_rechecking_capacity: 'capacity',
	policy_unavailable: 'temporary',
	authority_unavailable: 'temporary',
	delegation_unavailable: 'temporary',
	storage_unavailable: 'temporary',
	access_unavailable: 'temporary',
	unavailable: 'temporary',
	authority_revoked: 'signIn',
	delegation_missing: 'signIn',
	requester_disabled: 'signIn',
	instance_build_failed: 'build',
	creation_outcome_unknown: 'outcome',
	retrying_after_unknown: 'outcome',
	recovered_after_worker_restart: 'outcome',
	duplicate_instances: 'identity',
	instance_identity_unverified: 'identity',
	instance_missing: 'missing',
	instance_not_found: 'missing',
	instance_not_active: 'stopped',
	flavor_ineligible: 'flavor',
	flavor_unavailable: 'flavor',
	profile_changed: 'flavor',
	manifest_invalid: 'flavor',
	vpn_release_pending: 'vpnRelease',
	window_elapsed: 'window',
	key_unavailable: 'key',
	key_invalid: 'key',
};

/** About the instance itself: the person who booked it cannot follow the advice in the text. */
const OF_INSTANCE = /^gpu_(resident|external|vpn_(security_group|management|private))_/;

/** Afterglow keeps retrying these on its own. */
const RETRIED: ReadonlySet<Cause> = new Set(['capacity', 'temporary', 'outcome', 'vpnRelease']);

function managerAction(cause: Cause): string {
	if (RETRIED.has(cause)) return t('action.wait');
	switch (cause) {
		case 'ssh': return t('action.ssh');
		case 'privateAddress': return t('action.privateAddress');
		case 'hostKey': return t('action.hostKey');
		case 'address': return t('action.address');
		case 'signIn': return t('action.signIn');
		case 'stopped': return t('action.start');
		case 'identity': return t('action.inspect');
		default: return t('action.recreate');
	}
}

/**
 * Explains a server error code. An unknown code is always embedded in a sentence, never shown alone.
 * `audience` decides the next step: a booker cannot repair the instance.
 */
export function gpuProblem(code: string, audience: 'manager' | 'booker' = 'manager'): GpuProblem {
	const cause = CAUSES[code.replace(/^gpu_(resident|reservation|access)_/, '')];
	if (!cause) {
		const known = reservationErrorCodeText(code);
		return {
			reason: known ?? t('reason.other', { code }),
			// Known texts already say what to do.
			action: audience === 'booker' && (!known || OF_INSTANCE.test(code)) ? t('action.askManager') : known ? null : t('action.inspect'),
		};
	}
	return {
		reason: t(`reason.${cause}`),
		action: audience === 'manager' ? managerAction(cause)
			: RETRIED.has(cause) ? t('action.wait')
				: cause === 'window' || cause === 'key' ? t('action.rebook') : t('action.askManager'),
	};
}

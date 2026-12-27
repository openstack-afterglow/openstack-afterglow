import { ApiError } from '$lib/api/errors';
import type { DesignTone } from '$lib/design/tokens';
import { t } from '$lib/i18n/ns/gpu-package-requests';
import { t as tp } from '$lib/i18n/ns/gpu-packages';
import { reservationErrorText } from './gpuReservationErrors';
import { PACKAGES_PATH, packageErrorText, type PackageDetail } from './gpuPackages';

export const REQUESTS_PATH = `${PACKAGES_PATH}/requests`;

export interface KeyFact { fingerprint: string; user_ids: string[]; created?: string; bits?: number | null }

/** One apt source. For people with a booking a source that is not public has only `private` and `suites`. */
export interface PackageSource {
	uri?: string;
	path?: string;
	format?: string;
	vendor?: string | null;
	login?: boolean;
	public?: boolean;
	private?: boolean;
	encrypted?: boolean;
	unreadable?: boolean;
	enabled?: boolean;
	trusted?: boolean;
	suites: { name: string; result: 'ok' | 'failed' | null; priority?: number | null }[];
	parts?: string[];
	architectures?: string[];
	key_file?: string | null;
	keys?: KeyFact[];
	managed?: { name: string; intact: boolean; added_at: string; template_id?: string; template_version?: number } | boolean | null;
}
export interface PackageUpdate {
	name: string; old: string; new: string; security: boolean; hold: 'protected' | 'system' | null; origin?: string | null;
}
export interface KnownSource { id: string; title: string; owner: string; uri: string; docs: string }
export interface PackageInventory {
	resident_id: string;
	name: string;
	manager: boolean;
	supported: boolean;
	checked: boolean;
	os: { id: string; version: string } | null;
	kernel: string | null;
	reboot_required: boolean | null;
	updated_at?: string;
	outdated?: boolean;
	statement?: 'security' | 'updates' | 'current' | 'held' | 'unknown';
	totals?: { pending: number; security: number; held: number };
	installed_total?: number;
	available_total?: number;
	upgradable?: PackageUpdate[];
	held?: string[];
	sources?: PackageSource[];
	known_sources?: KnownSource[];
	messages?: string[];
}
export interface PackageMatch { name: string; version: string; installed: string | null; update: string | null; held: boolean }
export interface PackageMatches { items: PackageMatch[]; total: number; offset: number }

export interface RepositoryPlace { address: string; suite: string; parts: string[]; key_url: string }
export interface StoredPlace extends RepositoryPlace { kind: 'ppa' | 'known' | 'https' }

export interface RepositoryAnalysis {
	id: string;
	cached: boolean;
	created_at: string;
	kind: StoredPlace['kind'];
	address: string;
	title: string;
	owner: string | null;
	docs: string | null;
	uri: string;
	suite: string;
	parts: string[];
	known: string | null;
	key_url: string | null;
	target: { os: string; version: string; codename: string; architecture: string };
	keys: KeyFact[];
	expected: { fingerprints: string[] };
	signature: string | null;
	signer: string | null;
	release: { date: string | null; architectures: string[]; origin: string } | null;
	packages: {
		name: string;
		installed: string | null;
		versions: { version: string; depends: string[]; size: number | null; description: string }[];
	}[];
	package_count: number;
	replaces: { name: string; installed: string; version: string }[];
	replaces_total: number;
	warnings: { code: string; names: string[]; blocking: boolean }[];
	usable: boolean;
}

export type RequestState = 'requested' | 'approved' | 'rejected' | 'installing' | 'installed' | 'failed' | 'cancelled';
export interface PackageRequestRow {
	template?: { id: string; version: number; name: string } | null;
	id: string;
	resident_id: string;
	name: string;
	state: RequestState;
	packages: string[];
	repository: StoredPlace | null;
	reason: string;
	approved_packages: string[] | null;
	decision_note: string | null;
	error_code: string | null;
	created_at: string;
	decided_at: string | null;
	updated_at: string;
	can_cancel: boolean;
}
export interface ManagedPackageRequest extends PackageRequestRow {
	user: string;
	decided_by: string | null;
	operation_id: string | null;
	booking: { status: string; starts_at: string; ends_at: string } | null;
}

/** What a finished simulation showed, with the digest that an approval names. */
export interface SimulationDetail extends PackageDetail {
	digest: string | null;
	affects_now?: { name: string; old: string; new: string }[] | null;
	affects_normal?: { name: string; old: string; new: string }[] | null;
	space_kib?: Record<string, { download: number; installed: number }> | null;
}

export const isOpen = (state: RequestState): boolean => state === 'requested' || state === 'approved' || state === 'installing';

export function requestStateText(state: RequestState): string {
	switch (state) {
		case 'requested': return t('status.requested');
		case 'approved': return t('status.approved');
		case 'rejected': return t('status.rejected');
		case 'installing': return t('status.installing');
		case 'installed': return t('status.installed');
		case 'cancelled': return t('status.cancelled');
		default: return t('status.failed');
	}
}

export function requestStateTone(state: RequestState): DesignTone {
	return ({
		requested: 'info', approved: 'info', installing: 'info', installed: 'success', rejected: 'warning', failed: 'danger', cancelled: 'neutral',
	} as const)[state] ?? 'neutral';
}

export function signatureText(state: string | null): string {
	switch (state) {
		case 'valid': return t('signature.valid');
		case 'unsigned': return t('signature.unsigned');
		case 'expired': return t('signature.expired');
		case 'revoked': return t('signature.revoked');
		case 'weak': return t('signature.weak');
		case 'no_key': return t('signature.noKey');
		case 'unknown_key': return t('signature.otherKey');
		case 'invalid': return t('signature.invalid');
		default: return t('signature.unavailable');
	}
}

export function analysisWarningText({ code, names: all }: { code: string; names: string[] }): string {
	const names = all.slice(0, 12).join(', ') + (all.length > 12 ? ' …' : '');
	if (code.startsWith('signature_')) return `${signatureText(code.slice('signature_'.length))}. ${t('warning.signature')}`;
	switch (code) {
		case 'key_unexpected': return t('warning.keyUnexpected', { names });
		case 'key_additional': return t('warning.keyAdditional', { names });
		case 'suite_missing': return t('warning.suiteMissing', { names });
		case 'key_short': return t('warning.keyShort', { names });
		case 'release_expired': return t('warning.expired');
		case 'old': return t('warning.old', { names });
		case 'other_system': return t('warning.otherSystem', { names });
		case 'no_packages': return t('warning.noPackages', { names });
		case 'package_missing': return t('warning.packageMissing', { names });
		case 'replaces_system': return t('warning.system', { names });
		case 'replaces_gpu': return t('warning.gpu', { names });
		case 'redirect': return t('warning.redirect', { names });
		case 'similar_name': return t('warning.similar', { name: all[0] ?? '', known: all[1] ?? '' });
		default: return names;
	}
}

/** Codes of repositories and requests; everything else is a code of a package operation. */
export function packageRequestErrorText(code: string | null): string {
	switch (code?.replace(/^gpu_resident_packages_/, '')) {
		case 'address_invalid': case 'address_login': case 'address_trusted': return t('error.address');
		case 'address_plain_http': return t('error.http');
		case 'address_refused': case 'redirect_refused': return t('error.refused');
		case 'not_for_system': return t('error.system');
		case 'ppa_not_found': return t('error.ppa');
		case 'suite_invalid': return t('error.suite');
		case 'content_invalid': case 'index_differs': case 'too_large': case 'too_many_files': return t('error.content');
		case 'analysis_limit': return t('error.analysisLimit');
		case 'analysis_required': return t('error.analysisRequired');
		case 'repository_unusable': return t('analysis.unusable');
		case 'repository_exists': return t('error.exists');
		case 'not_checked': return t('error.notChecked');
		case 'request_limit': return t('error.limit');
		case 'request_exists': return t('error.duplicate');
		case 'request_decided': return t('error.decided');
		case 'booking_required': return t('error.booking');
		case 'booking_ended': return t('queue.bookingEnded');
		case 'gpu_choice_required': return t('error.gpuChoice');
		case 'repository_failed': return t('error.repositoryFailed');
		case 'repository_missing': return t('error.repositoryMissing');
		case 'repository_unsigned': return t('error.repositoryUnsigned');
		case 'repository_conflict': return t('error.repositoryConflict');
		case 'pin_ambiguous': return t('error.pin');
		case 'source_modified': return t('error.sourceModified');
		case 'source_unknown': return t('error.sourceUnknown');
		case 'too_many_changes': return t('error.tooMany');
		case 'request_other_packages': case 'request_other_repository': case 'request_decision_required': return t('change.stale');
		default: return packageErrorText(code);
	}
}

const code = (error: unknown): string | null => {
	const value = error instanceof ApiError ? error.code ?? error.message : '';
	return value.startsWith('gpu_resident_packages_') ? value : null;
};

/** The reason of a refused call. A failure without a code may have reached the server. */
export function callErrorText(error: unknown, analysis = false): string {
	const found = code(error);
	const short = found?.replace('gpu_resident_packages_', '');
	// The same word for a repository that does not answer and for an instance that does not.
	if (analysis && short === 'unreachable') return t('error.unreachable');
	if (analysis && short === 'not_found') return t('error.notFound');
	if (found) return packageRequestErrorText(found);
	if (error instanceof ApiError && error.status === 422) return tp('requestInvalid');
	return reservationErrorText(error, tp('requestFailed'));
}

/** `null` when no repository is meant. */
export function placeBody(place: RepositoryPlace): RepositoryPlace | null {
	const address = place.address.trim();
	return address ? { address, suite: place.suite.trim(), parts: place.parts, key_url: place.key_url.trim() } : null;
}

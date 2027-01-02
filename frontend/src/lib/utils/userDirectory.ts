import { t } from '$lib/i18n/ns/admin-identity';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import type { CreationPath, CreationSource, DirectoryUser, RoleScope } from '$lib/types/adminDirectory';
import type { TableColumn } from './tableView.svelte';

export const ROLE_SCOPES = ['system', 'domain', 'project'] as const satisfies readonly RoleScope[];
export const ROLE_SCOPE_LABELS = { system: 'userRoles.system', domain: 'userRoles.domain', project: 'userRoles.project' } as const;
export const CREATION_PATH_LABELS = {
	email_signup: 'userOrigin.emailSignup',
	invitation: 'userOrigin.invitation',
	administrator: 'userOrigin.administrator',
	oidc: 'userOrigin.oidc',
	federation: 'userOrigin.federation',
	service_account: 'userOrigin.serviceAccount',
	keystone: 'userOrigin.keystone',
	unknown: 'userOrigin.unknown',
	unchecked: 'userOrigin.unchecked',
} as const satisfies Record<CreationPath, string>;
const CREATION_SOURCE_LABELS = {
	record: 'userCreated.record',
	observed: 'userCreated.observed',
	first_activity: 'userCreated.firstActivity',
} as const satisfies Record<CreationSource, string>;

// Role names come from Keystone and may be any text, so the two states below live outside their namespace.
const NONE = 'state:none';
const UNCHECKED = 'state:unchecked';
const ROLE = 'role:';

/** "Unchecked" and "no role" are different answers; an unreadable source never yields the second one. */
function roleFacets(user: DirectoryUser, scope: RoleScope, unchecked: boolean): string[] {
	const names = user.roles[scope].map((role) => ROLE + role.name);
	if (unchecked) return [...names, UNCHECKED];
	return names.length ? names : [NONE];
}

function roleFacetLabel(value: unknown): string {
	const text = String(value);
	if (text === NONE) return t('userRoles.none');
	if (text === UNCHECKED) return t('userRoles.unchecked');
	return text.startsWith(ROLE) ? text.slice(ROLE.length) : text;
}

export function roleColumn(scope: RoleScope, unchecked: readonly RoleScope[]): TableColumn<DirectoryUser> {
	const incomplete = unchecked.includes(scope);
	return {
		key: `${scope}Roles`,
		label: t(ROLE_SCOPE_LABELS[scope]),
		value: (row) => row.roles[scope].map((role) => role.name).join(', ') || null,
		filterValues: (row) => roleFacets(row, scope, incomplete),
		format: roleFacetLabel,
	};
}

export function creationPathLabel(user: Pick<DirectoryUser, 'creation_path' | 'creation_provider'>): string {
	const path = t(CREATION_PATH_LABELS[user.creation_path]);
	return user.creation_provider ? t('userOrigin.withProvider', { path, provider: user.creation_provider }) : path;
}

export function creationPathColumn(): TableColumn<DirectoryUser> {
	return {
		key: 'creationPath',
		label: t('userOrigin.label'),
		value: (row) => creationPathLabel(row),
		filterValues: (row) => [row.creation_path],
		format: (value) => t(CREATION_PATH_LABELS[value as CreationPath]),
	};
}

/** Sorts by moment; the filter answers how far the date can be trusted. */
export function creationDateColumn(): TableColumn<DirectoryUser> {
	return {
		key: 'created',
		label: t('userCreated.label'),
		value: (row) => (row.created_at ? Date.parse(row.created_at) : null),
		filterValues: (row) => [row.created_at_source ?? 'unknown'],
		format: (value) => t(Object.hasOwn(CREATION_SOURCE_LABELS, String(value))
			? CREATION_SOURCE_LABELS[value as CreationSource] : 'userCreated.unknown'),
	};
}

export function formatMoment(value: string): string {
	return new Date(value).toLocaleString(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' });
}

export function formatDay(value: string): string {
	return new Date(value).toLocaleDateString(intlLocale(), { dateStyle: 'medium' });
}

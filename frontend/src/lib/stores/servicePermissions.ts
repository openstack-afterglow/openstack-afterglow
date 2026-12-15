import { derived, readable, readonly, writable } from 'svelte/store';
import { auth, authReady, projectSwitching } from './auth';
import { t } from '$lib/i18n/ns/account';
import { api } from '$lib/api/client';
import { authorityReadInFlight, settleBootGate } from '$lib/utils/bootDeferral';

export interface ProjectPermissions {
	is_owner: boolean;
	is_manager: boolean;
	can_write: boolean;
	service_permissions: Record<string, string[]>;
	service_permission_errors?: Record<string, string>;
}
export interface PermissionState {
	permissions: ProjectPermissions | null;
	loading: boolean;
	error: string;
}
const empty: PermissionState = { permissions: null, loading: false, error: '' };
// Display-lifetime observers must not start a native authority request merely
// by mounting a layout. Only existing permission consumers drive the loader.
const permissionObservation = writable<PermissionState>(empty);
export const observedProjectPermissions = readonly(permissionObservation);
let refresh: (() => Promise<void>) | null = null;
// Pages whose own actions need only some native services read those first; every other
// configured service arrives as policy_deferred (unavailable, never denied) and is read next.
// Only routes keyed by the chat domain scope qualify: a later merge must not remount them.
const FIRST_SERVICES: readonly [RegExp, string][] = [[/^\/dashboard\/chat(?:\/projects(?:\/[^/]+)?)?\/?$/, 'lumen']];
export function firstPermissionServices(pathname: string): string | null {
	return FIRST_SERVICES.find(([route]) => route.test(pathname))?.[1] ?? null;
}
const LATE_CODES: Record<string, true> = { policy_timeout: true, policy_deferred: true };

// Never hydrate service authority from local storage or projected role names.
export const projectPermissions = readable<PermissionState>(empty, (publish) => {
	const set = (state: PermissionState) => {
		permissionObservation.set(state);
		authorityReadInFlight.set(state.loading);
		publish(state);
	};
	let generation = 0;
	let current: { token: string; projectId: string; userId: string | null } | null = null;
	async function load() {
		const scope = current;
		if (!scope) return;
		const request = ++generation;
		const owned = () => current === scope && request === generation;
		set({ permissions: null, loading: true, error: '' });
		let permissions: ProjectPermissions;
		try {
			const first = typeof location === 'undefined' ? null : firstPermissionServices(location.pathname);
			const path = first ? `/api/v1/projects/current/permissions?first=${first}` : '/api/v1/projects/current/permissions';
			permissions = await api.get<ProjectPermissions>(path, scope.token, scope.projectId, { refresh: true });
		} catch (error) {
			if (owned()) { set({ permissions: null, loading: false, error: error instanceof Error ? error.message : t('projectSettings.permissionsFailed') }); settleBootGate(); }
			return;
		}
		if (!owned()) return;
		set({ permissions, loading: false, error: '' });
		settleBootGate();
		// The snapshot waits a bounded time per service; a slow one arrives as policy_timeout and
		// one the page did not need first as policy_deferred (its actions stay disabled, never
		// denied). Both are read again on their own.
		const late = Object.entries(permissions.service_permission_errors ?? {}).filter(([, code]) => LATE_CODES[code]).map(([service]) => service);
		if (!late.length) return;
		try {
			const extra = await api.get<ProjectPermissions>(`/api/v1/projects/current/permissions?services=${late.join(',')}`, scope.token, scope.projectId, { refresh: true });
			if (!owned()) return;
			const errors = Object.fromEntries(Object.entries(permissions.service_permission_errors ?? {}).filter(([service]) => !late.includes(service)));
			for (const service of late) {
				if (extra.service_permission_errors?.[service]) errors[service] = extra.service_permission_errors[service];
			}
			const leaves = Object.fromEntries(late.map((service) => [service, extra.service_permissions?.[service] ?? []]));
			set({ permissions: { ...permissions, service_permissions: { ...permissions.service_permissions, ...leaves }, service_permission_errors: errors }, loading: false, error: '' });
		} catch {
			// The late services keep their unavailable state; nothing is inferred.
		}
	}
	refresh = load;
	const unsubscribe = derived([auth, authReady, projectSwitching], ([state, ready, switching]) => ({
		scope: ready && !switching && state.token && state.projectId
			? { token: state.token, projectId: state.projectId, userId: state.userId } : null,
		// A verified session without a token or project has no authority read to wait for.
		settled: ready && !switching && !(state.token && state.projectId),
	})).subscribe(({ scope, settled }) => {
		if (settled) settleBootGate();
		if (scope && current && scope.token === current.token && scope.projectId === current.projectId && scope.userId === current.userId) return;
		current = scope;
		++generation;
		set(empty);
		if (scope) void load();
	});
	return () => { current = null; ++generation; refresh = null; unsubscribe(); permissionObservation.set(empty); authorityReadInFlight.set(false); };
});

export async function refreshProjectPermissions(): Promise<void> { await refresh?.(); }

const serviceAuthority = derived(
	[projectPermissions, auth, authReady, projectSwitching],
	([state, identity, ready, switching]) => {
		const active = ready && !switching && !!identity.token && !!identity.projectId && !state.loading && !state.error && state.permissions !== null;
		const leaves = new Set(Object.values(state.permissions?.service_permissions ?? {}).flat());
		const available = (leaf: string): boolean => !state.permissions?.service_permission_errors?.[leaf.split('-', 1)[0]];
		return {
			can: (leaf: string): boolean => active && available(leaf) && leaves.has(leaf),
			denied: (leaf: string): boolean => active && available(leaf) && !leaves.has(leaf),
		};
	}
);
export const serviceCapabilities = derived(serviceAuthority, (state) => state.can);
// Unavailable permission checks disable actions, but are not evidence of revocation.
export const serviceDenials = derived(serviceAuthority, (state) => state.denied);
export const isProjectOwner = derived(projectPermissions, (state) => !state.loading && !state.error && state.permissions?.is_owner === true);
export const canManageProject = derived(
	[projectPermissions, auth, authReady, projectSwitching],
	([state, identity, ready, switching]) => ready && !switching && !!identity.token && !!identity.projectId && !state.loading && !state.error && state.permissions !== null &&
		(state.permissions?.is_owner === true || state.permissions?.is_manager === true)
);

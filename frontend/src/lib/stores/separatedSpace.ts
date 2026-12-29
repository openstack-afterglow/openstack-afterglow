import { derived } from 'svelte/store';
import { auth, type AuthState } from './auth';

export function isSeparatedKind(kind: string | undefined): boolean {
	return kind === 'personal' || kind === 'account';
}

export function isSeparatedSpace(state: Pick<AuthState, 'domainId' | 'availableDomains'>): boolean {
	return !!state.domainId && isSeparatedKind(state.availableDomains?.find(row => row.id === state.domainId)?.kind);
}

export function isSeparatedFeaturePath(path: string): boolean {
	return ['/dashboard/compute/gpu-reservations', '/dashboard/iam', '/dashboard/project-settings']
		.some(base => path === base || path.startsWith(`${base}/`));
}

export const separatedSpace = derived(auth, isSeparatedSpace);

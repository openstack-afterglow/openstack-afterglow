import { api } from '$lib/api/client';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import type { GpuSshKey } from '$lib/types/gpuReservation';
import type { Keypair } from '$lib/types/keypair';

export type GpuKeySource = 'mine' | 'paste' | 'github';

/** The saved keys of a person, for one list: `kp:<key pair name>` and `reg:<registered key ID>`. */
export function keyOptions(keypairs: Keypair[], registeredKeys: GpuSshKey[]): string[] {
	return [...keypairs.map((row) => `kp:${row.name}`), ...registeredKeys.map((key) => `reg:${key.key_id}`)];
}

export function keyReference(option: string): { key_name: string } | { key_id: string } {
	return option.startsWith('kp:') ? { key_name: option.slice(3) } : { key_id: option.slice(4) };
}

export const GPU_SSH_KEYS_PATH = '/api/v1/gpu-reservations/keys';
export const GPU_GITHUB_PATH = '/api/v1/gpu-reservations/github-accounts';

export async function registerGpuSshKey(publicKey: string, token: string, projectId: string, comment?: string): Promise<GpuSshKey> {
	try {
		return await api.post<GpuSshKey>(GPU_SSH_KEYS_PATH, { public_key: publicKey, ...(comment && { comment }) }, token, projectId);
	} catch (caught) {
		// The registry's only 422 from a locally bounded add form is key validation.
		// Do not present provider error details for submitted key material.
		if (caught instanceof ApiError && caught.status === 422) throw new ApiError(422, t('reserve.publicKeyInvalid'));
		throw caught;
	}
}

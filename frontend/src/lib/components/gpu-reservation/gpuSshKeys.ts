import { api } from '$lib/api/client';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import type { GpuSshKey } from '$lib/types/gpuReservation';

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

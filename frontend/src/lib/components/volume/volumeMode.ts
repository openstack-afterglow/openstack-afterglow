import { t } from '$lib/i18n/ns/volume';
import type { Volume } from '$lib/types/volume';

/** How many instances may attach a volume at once. Its type decides that, and Cinder may not say. */
export function volumeModeText(volume: Pick<Volume, 'multiattach'>): string {
	return volume.multiattach === true ? t('mode.several') : volume.multiattach === false ? t('mode.single') : t('mode.unknown');
}

import type source from '../messages/ko/gpu-reservation.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-reservation',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-reservation.json', { eager: true, import: 'default' }),
);

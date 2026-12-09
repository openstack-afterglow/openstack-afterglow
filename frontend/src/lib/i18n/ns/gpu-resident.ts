import type source from '../messages/ko/gpu-resident.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-resident',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-resident.json', { eager: true, import: 'default' }),
);

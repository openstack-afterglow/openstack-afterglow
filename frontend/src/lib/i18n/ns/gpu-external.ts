import type source from '../messages/ko/gpu-external.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-external',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-external.json', { eager: true, import: 'default' }),
);

import type source from '../messages/ko/gpu-packages.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-packages',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-packages.json', { eager: true, import: 'default' }),
);

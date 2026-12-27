import type source from '../messages/ko/gpu-metrics.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-metrics',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-metrics.json', { eager: true, import: 'default' }),
);

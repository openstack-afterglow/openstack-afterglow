import type source from '../messages/ko/gpu-operations.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-operations',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-operations.json', { eager: true, import: 'default' }),
);

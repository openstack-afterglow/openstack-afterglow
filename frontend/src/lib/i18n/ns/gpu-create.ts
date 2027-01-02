import type source from '../messages/ko/gpu-create.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-create',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-create.json', { eager: true, import: 'default' }),
);

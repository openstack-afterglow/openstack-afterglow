import type source from '../messages/ko/gpu-leave.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-leave',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-leave.json', { eager: true, import: 'default' }),
);

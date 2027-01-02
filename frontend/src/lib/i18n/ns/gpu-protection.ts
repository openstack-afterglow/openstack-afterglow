import type source from '../messages/ko/gpu-protection.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-protection',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-protection.json', { eager: true, import: 'default' }),
);

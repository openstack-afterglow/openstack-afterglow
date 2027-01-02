import type source from '../messages/ko/physical-ports.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'physical-ports',
	import.meta.glob<Record<string, string>>('../messages/*/physical-ports.json', { eager: true, import: 'default' }),
);

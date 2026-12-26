import type source from '../messages/ko/operations.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'operations',
	import.meta.glob<Record<string, string>>('../messages/*/operations.json', { eager: true, import: 'default' }),
);

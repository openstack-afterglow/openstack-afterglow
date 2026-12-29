import type source from '../messages/ko/port-panel.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'port-panel',
	import.meta.glob<Record<string, string>>('../messages/*/port-panel.json', { eager: true, import: 'default' }),
);

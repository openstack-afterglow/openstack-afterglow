import type source from '../messages/ko/host-providers.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'host-providers',
	import.meta.glob<Record<string, string>>('../messages/*/host-providers.json', { eager: true, import: 'default' }),
);

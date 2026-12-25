import type source from '../messages/ko/gpu-vpn.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-vpn',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-vpn.json', { eager: true, import: 'default' }),
);

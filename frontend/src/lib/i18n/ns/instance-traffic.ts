import type source from '../messages/ko/instance-traffic.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'instance-traffic',
	import.meta.glob<Record<string, string>>('../messages/*/instance-traffic.json', { eager: true, import: 'default' }),
);

import type source from '../messages/ko/chat-limits.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'chat-limits',
	import.meta.glob<Record<string, string>>('../messages/*/chat-limits.json', { eager: true, import: 'default' }),
);

import type source from '../messages/ko/gpu-package-requests.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'gpu-package-requests',
	import.meta.glob<Record<string, string>>('../messages/*/gpu-package-requests.json', { eager: true, import: 'default' }),
);

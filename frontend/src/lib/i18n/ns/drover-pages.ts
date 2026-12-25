import source from '../messages/ko/drover-pages.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'drover-pages',
	import.meta.glob<Record<string, string>>('../messages/*/drover-pages.json', { eager: true, import: 'default' }),
);

// Drover publishes catalogue message keys; unknown templates use their stable ID.
export function applicationTitle(template: { id: string; title_key?: string }): string {
	const key = template.title_key;
	return key?.startsWith('applications.') && Object.hasOwn(source, key) ? t(key as keyof typeof source) : template.id;
}

import source from '../messages/ko/drover-pages.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
	'drover-pages',
	import.meta.glob<Record<string, string>>('../messages/*/drover-pages.json', { eager: true, import: 'default' }),
);

// Drover publishes catalogue message keys; unknown templates use their stable ID.
export function applicationTitle(template: { id: string; title_key?: string }): string {
	const key = template.title_key;
	if (key?.startsWith('applications.') && Object.hasOwn(source, key)) return t(key as keyof typeof source);
	const canonical = `applications.${template.id.replaceAll('-', '_')}.title`;
	return Object.hasOwn(source, canonical) ? t(canonical as keyof typeof source) : template.id;
}

/** Localised copy for a known template; undefined lets unknown templates use the generic fallback. */
export function applicationText(template: { id: string }, part: 'description' | 'requirements' | 'access' | 'deleteData'): string | undefined {
	const key = `applications.${template.id.replaceAll('-', '_')}.${part}`;
	return Object.hasOwn(source, key) ? t(key as keyof typeof source) : undefined;
}

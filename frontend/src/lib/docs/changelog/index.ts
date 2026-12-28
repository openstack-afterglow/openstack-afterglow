import type { DocsLocale } from '../locales';

export type ReleaseKind = 'added' | 'changed' | 'fixed' | 'removed' | 'deprecated' | 'security' | 'other';
export interface ReleaseItem { lang: 'ko' | 'en'; text: string }
export interface ReleaseSection { kind: ReleaseKind; title?: string; items: ReleaseItem[] }
export interface Release { version: string; date: string | null; note: string | null; sections: ReleaseSection[] }

export const releaseAnchor = (version: string): string => `v-${version}`;

/** The entries for one language: its own, else English, else Korean. The changelog is written in those two languages only. */
export function itemsFor(items: ReleaseItem[], locale: DocsLocale): ReleaseItem[] {
	const want = locale === 'ko' ? 'ko' : 'en';
	const own = items.filter(({ lang }) => lang === want);
	if (own.length) return own;
	return items.filter(({ lang }) => lang !== want);
}

export type Inline = { text: string; code?: boolean; strong?: boolean };

/** Splits the few inline marks the changelog uses (`code`, **bold**) so they render without raw HTML. */
export function inlineParts(text: string): Inline[] {
	const parts: Inline[] = [];
	for (const piece of text.split(/(`[^`]+`|\*\*[^*]+\*\*)/)) {
		if (!piece) continue;
		if (piece.startsWith('`')) parts.push({ text: piece.slice(1, -1), code: true });
		else if (piece.startsWith('**')) parts.push({ text: piece.slice(2, -2), strong: true });
		else parts.push({ text: piece });
	}
	return parts;
}

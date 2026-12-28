import type { DocGuide } from './types';

export interface ReadingLink { href: string; label: string; current?: boolean }
export interface ReadingGroup { label: string; links: ReadingLink[] }
export interface OutlineItem { id: string; title: string }
export const readingOutlineKey = Symbol('reading-outline');

export function docsOutline(guide: DocGuide, messages: { prerequisites: string; consoleUsage: string; related: string }): OutlineItem[] {
	return [
		{ id: 'prerequisites', title: messages.prerequisites },
		...guide.sections.map(({ id, title }) => ({ id, title })),
		{ id: 'console', title: messages.consoleUsage },
		{ id: 'related', title: messages.related },
	];
}

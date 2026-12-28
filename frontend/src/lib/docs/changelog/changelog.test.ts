import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { CHANGELOG, OUTPUT, parseChangelog, render } from '../../../../scripts/changelog-data.mjs';
import { inlineParts, itemsFor, releaseAnchor } from './index';

describe('release notes', () => {
	it('match CHANGELOG.md (run `node scripts/changelog-data.mjs` after editing it)', () => {
		expect(readFileSync(OUTPUT, 'utf8') === render()).toBe(true);
	});

	it('lists every version of CHANGELOG.md, newest first, with its date', () => {
		const text = readFileSync(CHANGELOG, 'utf8');
		const releases = parseChangelog(text);
		const headings = [...text.matchAll(/^## \[([^\]]+)\]/gm)].map((match) => match[1]);
		expect(releases.map(({ version }: { version: string }) => version)).toEqual(headings);
		expect(releases[0].version).toBe('Unreleased');
		expect(releases.find(({ version }: { version: string }) => version === '1.58.34')).toMatchObject({ date: '2026-12-27', note: null });
	});

	it('groups Added/Changed/Fixed and tells the two languages apart', () => {
		const [release] = (parseChangelog as (text: string) => Array<{ version: string; sections: Array<{ kind: string; title?: string; items: unknown[] }> }>)([
			'## [2.0.0] - 2027-01-02 (UTC)', '', '### Added', '', '- 한국어 항목', '  이어지는 줄', '- English item with `code`', '',
			'### Fixed (English)', '', '- Only English', '', '### 검증', '', '- 기타 항목',
		].join('\n'));
		expect(release).toMatchObject({ version: '2.0.0', date: '2027-01-02' });
		expect(release.sections.map(({ kind }: { kind: string }) => kind)).toEqual(['added', 'fixed', 'other']);
		expect(release.sections[0].items).toEqual([
			{ lang: 'ko', text: '한국어 항목 이어지는 줄' }, { lang: 'en', text: 'English item with `code`' },
		]);
		expect(release.sections[2].title).toBe('검증');
	});

	it('shows the reader\'s language, then English, then Korean', () => {
		const items = [{ lang: 'ko' as const, text: '가' }, { lang: 'en' as const, text: 'a' }];
		expect(itemsFor(items, 'ko')).toEqual([items[0]]);
		expect(itemsFor(items, 'ja')).toEqual([items[1]]);
		expect(itemsFor([items[0]], 'vi')).toEqual([items[0]]);
	});

	it('anchors versions and splits inline marks without HTML', () => {
		expect(releaseAnchor('1.58.35')).toBe('v-1.58.35');
		expect(inlineParts('a `b` **c** <i>d</i>')).toEqual([
			{ text: 'a ' }, { text: 'b', code: true }, { text: ' ' }, { text: 'c', strong: true }, { text: ' <i>d</i>' },
		]);
	});
});

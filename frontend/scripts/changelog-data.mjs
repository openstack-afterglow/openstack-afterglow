#!/usr/bin/env node
// @ts-nocheck
/**
 * Builds the in-docs release notes from CHANGELOG.md.
 *   node scripts/changelog-data.mjs           write src/lib/docs/changelog/releases.json
 *   node scripts/changelog-data.mjs --check   fail when the checked-in JSON is stale
 * The Docker build context excludes *.md, so the generated JSON is checked in and a unit test keeps it current;
 * `npm run build` regenerates it first when CHANGELOG.md is present.
 */
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
export const CHANGELOG = resolve(here, '../../CHANGELOG.md');
export const OUTPUT = resolve(here, '../src/lib/docs/changelog/releases.json');

const KINDS = [
	[/^added\b/i, 'added'], [/^changed\b/i, 'changed'], [/^fixed\b/i, 'fixed'], [/^security\b/i, 'security'],
	[/^deprecated\b/i, 'deprecated'], [/^removed\b/i, 'removed'],
];
const HANGUL = /[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]/;

const sectionKind = (title) => {
	const match = KINDS.find(([pattern]) => pattern.test(title.trim()));
	return match ? { kind: match[1] } : { kind: 'other', title: title.trim() };
};

export function parseChangelog(text) {
	const releases = [];
	let release;
	let section;
	let item;
	const flush = () => {
		if (item && section) {
			const value = item.join(' ').replace(/\s+/g, ' ').trim();
			if (value) section.items.push({ lang: HANGUL.test(value) ? 'ko' : 'en', text: value });
		}
		item = undefined;
	};
	const open = (heading) => {
		flush();
		const info = sectionKind(heading);
		section = release.sections.find((entry) => entry.kind === info.kind && entry.title === info.title);
		if (!section) {
			section = { ...info, items: [] };
			release.sections.push(section);
		}
	};
	for (const line of text.split(/\r?\n/)) {
		const head = /^## \[([^\]]+)\](?:\s*-\s*(\d{4}-\d{2}-\d{2}))?\s*(.*)$/.exec(line);
		if (head) {
			flush();
			release = { version: head[1], date: head[2] ?? null, note: head[3].replace(/^\(UTC\)\s*/, '').trim() || null, sections: [] };
			releases.push(release);
			section = undefined;
			continue;
		}
		if (!release) continue;
		const sub = /^### (.+)$/.exec(line);
		if (sub) { open(sub[1]); continue; }
		if (/^#{1,2} /.test(line)) { flush(); section = undefined; continue; }
		if (!line.trim()) { flush(); continue; }
		if (!section) open('Changed');
		const bullet = /^[-*] (.*)$/.exec(line);
		if (bullet) { flush(); item = [bullet[1]]; }
		else if (item) item.push(line.trim());
		else item = [line.trim()];
	}
	flush();
	return releases.map((entry) => ({ ...entry, sections: entry.sections.filter(({ items }) => items.length) }));
}

export const render = () => {
	const releases = parseChangelog(readFileSync(CHANGELOG, 'utf8'));
	return `[\n${releases.map((entry) => JSON.stringify(entry)).join(',\n')}\n]\n`;
};

if (process.argv[1] === fileURLToPath(import.meta.url)) {
	if (!existsSync(CHANGELOG)) {
		console.log('CHANGELOG.md not found; keeping the checked-in release notes');
	} else if (process.argv.includes('--check')) {
		if (!existsSync(OUTPUT) || readFileSync(OUTPUT, 'utf8') !== render()) {
			console.error('Release notes are stale: cd frontend && node scripts/changelog-data.mjs');
			process.exit(1);
		}
	} else {
		writeFileSync(OUTPUT, render());
		console.log(`wrote ${OUTPUT}`);
	}
}

// @vitest-environment node
import { describe, expect, it } from 'vitest';
import {
	conversationSources,
	domainMonogram,
	isFetchTool,
	isSearchTool,
	messageSources,
	sourceBadges,
	sourceCount,
	urlsFromText
} from '../chatSourceIndex';
import { citationLocation } from '../chatCitations';
import type { RunActivityItem } from '../chatRunReducer';

function tool(seq: number, name: string, args: Record<string, unknown>, text: string, status: 'running' | 'completed' | 'failed' = 'completed'): RunActivityItem {
	return {
		id: `tool:${seq}`, kind: 'tool', seq, createdAt: '2026-12-08T00:00:00Z', callId: `call-${seq}`, name,
		source: 'managed', category: '관리형 도구', arguments: args, status,
		content: text ? [{ type: 'text', text }] : [], errorCode: null, durationMs: 10
	};
}

describe('chatSourceIndex', () => {
	it('classifies search and fetch tools', () => {
		expect(isSearchTool('managed_web_search')).toBe(true);
		expect(isSearchTool('mcp__7__search')).toBe(true);
		expect(isSearchTool('managed_web_fetch')).toBe(false);
		expect(isFetchTool('managed_web_fetch')).toBe(true);
		expect(isFetchTool('afterglow_vm_delete')).toBe(false);
	});

	it('extracts safe result URLs in order without duplicates', () => {
		expect(urlsFromText('a https://a.com/x, b (https://b.org/y) https://a.com/x javascript:alert(1)')).toEqual([
			'https://a.com/x',
			'https://b.org/y'
		]);
	});

	it('collects search queries, fetched pages and document locations for one answer', () => {
		const sources = messageSources({
			citations: [
				{ source_kind: 'web', url: 'https://docs.openstack.org/nova/', title: 'Nova', snippet: '요약' },
				{ source_kind: 'document', path: 'docs/runbook.pdf', page: 3, line_start: 12, line_end: 14, quote: '정확한 구문', title: null }
			],
			activityItems: [
				tool(1, 'managed_web_search', { query: 'nova live migration' }, '1. https://docs.openstack.org/nova/ 2. https://wiki.example.org/a'),
				tool(2, 'managed_web_fetch', { url: 'https://docs.openstack.org/nova/' }, '본문 내용'),
				tool(3, 'managed_web_fetch', { url: 'https://blog.example.com/post' }, '열람만 한 글')
			]
		});
		expect(sources.searches).toHaveLength(1);
		expect(sources.searches[0].query).toBe('nova live migration');
		expect(sources.searches[0].resultUrls).toEqual(['https://docs.openstack.org/nova/', 'https://wiki.example.org/a']);
		expect(sources.web.map((entry) => [entry.domain, entry.cited, entry.fetched])).toEqual([
			['docs.openstack.org', true, true],
			['blog.example.com', false, true]
		]);
		expect(sources.web[1].preview).toBe('열람만 한 글');
		expect(sources.documents[0].quote).toBe('정확한 구문');
		expect(citationLocation(sources.documents[0])).toBe('p.3 · 12–14행');
		expect(sourceCount(sources)).toBe(3);
	});

	it('falls back to legacy tool_calls arguments', () => {
		const sources = messageSources({
			tool_calls: [{ id: 'c1', type: 'function', function: { name: 'managed_web_search', arguments: '{"queries":["a","b"]}' } }]
		});
		expect(sources.searches.map((search) => search.query)).toEqual(['a', 'b']);
	});

	it('dedupes conversation sources and builds domain badges', () => {
		const message = { citations: [{ source_kind: 'web', url: 'https://www.openstack.org/a' }, { source_kind: 'web', url: 'https://www.openstack.org/b' }] };
		const all = conversationSources([message, message]);
		expect(all.web).toHaveLength(2);
		const badges = sourceBadges(all);
		expect(badges).toHaveLength(1);
		expect(badges[0]).toMatchObject({ kind: 'web', domain: 'openstack.org', monogram: 'O' });
		expect(domainMonogram('docs.openstack.org')).toBe('O');
		expect(domainMonogram('access.redhat.com')).toBe('R');
		expect(domainMonogram('news.naver.co.kr')).toBe('N');
	});
});

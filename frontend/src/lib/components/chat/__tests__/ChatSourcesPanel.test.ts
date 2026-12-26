import { fireEvent, render } from '@testing-library/svelte';
import { expect, it, vi } from 'vitest';
import ChatSourcesPanel from '../ChatSourcesPanel.svelte';
import type { MessageSources } from '$lib/api/chatSourceIndex';

const sources: MessageSources = {
	searches: [{ key: 's1', query: 'nova live migration', tool: 'managed_web_search', status: 'completed', resultUrls: ['https://docs.openstack.org/nova/'] }],
	web: [{ key: 'w1', url: 'https://docs.openstack.org/nova/', domain: 'docs.openstack.org', title: 'Nova 가이드', preview: '라이브 마이그레이션 요약', quote: null, cited: true, fetched: true, status: 'completed' }],
	documents: [{ source_kind: 'document', path: 'docs/runbook.pdf', page: 3, line_start: 12, line_end: 14, quote: '정확한 구문', title: null }]
};

vi.stubGlobal('matchMedia', (query: string) => ({
	matches: query.includes('prefers-reduced-motion'),
	media: query,
	onchange: null,
	addEventListener: () => {},
	removeEventListener: () => {},
	addListener: () => {},
	removeListener: () => {},
	dispatchEvent: () => false
}));

it('shows search queries, web pages and document locations in tabs', async () => {
	const onShowConversation = vi.fn();
	const view = render(ChatSourcesPanel, { open: true, sources, scope: 'message', tab: 'web', onShowConversation, onClose: () => {} });
	expect(view.getByRole('heading', { name: '이 답변의 근거' })).toBeTruthy();
	const link = view.getByRole('link', { name: /Nova 가이드/ });
	expect(link.getAttribute('href')).toBe('https://docs.openstack.org/nova/');
	expect(view.getByText('인용')).toBeTruthy();
	expect(view.getByText('라이브 마이그레이션 요약')).toBeTruthy();

	await fireEvent.click(view.getByRole('tab', { name: '검색 1' }));
	expect(view.getByText('“nova live migration”')).toBeTruthy();

	await fireEvent.click(view.getByRole('tab', { name: '문서 1' }));
	expect(view.getByText('runbook.pdf')).toBeTruthy();
	expect(view.getByText('docs/runbook.pdf')).toBeTruthy();
	expect(view.getByText('p.3 · 12–14행')).toBeTruthy();
	expect(view.getByText('정확한 구문')).toBeTruthy();

	await fireEvent.click(view.getByRole('button', { name: '대화 전체 보기' }));
	expect(onShowConversation).toHaveBeenCalled();
});

/**
 * 채팅 답변 출처(citations) — 표시/집계 순수 함수.
 *
 * 백엔드는 web URL 또는 provider 입력 문서의 index 기반 citation을 저장/스트리밍한다.
 * 메시지 상단 출처 리스트와 "대화 전체 출처" 패널이 이 유틸을 공유한다.
 */

import { t } from '$lib/i18n/ns/chat-panel';

export interface Citation {
	source_kind: 'web' | 'document';
	url?: string;
	document_index?: number;
	title?: string | null;
	snippet?: string | null;
	/** 문서 내부 경로(워크스페이스 파일 경로·첨부 파일명). document_index 대신 locator 로 쓸 수 있다. */
	path?: string | null;
	/** 1부터 시작하는 페이지 번호. */
	page?: number | null;
	/** 1부터 시작하는 줄 범위. line_end 가 없으면 한 줄. */
	line_start?: number | null;
	line_end?: number | null;
	/** 답변이 근거로 삼은 원문 구문(정확 인용). */
	quote?: string | null;
}

/** URL 에서 표시용 도메인(호스트, www 제거) 추출. */
export function citationDomain(url: string | undefined): string {
	if (!url) return t('citations.inputDocument');
	try {
		const host = new URL(url).hostname;
		return host.replace(/^www\./, '');
	} catch {
		return url.replace(/^https?:\/\//, '').split('/')[0] || url;
	}
}

/** 경로의 마지막 구간(파일명). */
export function pathBasename(path: string): string {
	const trimmed = path.replace(/[\\/]+$/, '');
	return trimmed.split(/[\\/]/).at(-1) || trimmed;
}

/** 출처의 표시 라벨 — title 우선, 문서 파일명/index 또는 도메인. */
export function citationLabel(c: Citation): string {
	const title = c.title?.trim();
	if (title) return title;
	if (c.source_kind === 'document') {
		if (c.path) return pathBasename(c.path);
		return t('citations.document', { index: (c.document_index ?? 0) + 1 });
	}
	return citationDomain(c.url);
}

/** 문서 위치 표기 — "p.3 · 12–14행". 위치 정보가 없으면 null. */
export function citationLocation(c: Citation): string | null {
	const parts: string[] = [];
	if (c.page) parts.push(t('citations.page', { page: c.page }));
	if (c.line_start) {
		parts.push(
			c.line_end && c.line_end > c.line_start
				? t('citations.lines', { start: c.line_start, end: c.line_end })
				: t('citations.line', { line: c.line_start })
		);
	}
	return parts.length ? parts.join(' · ') : null;
}

/** 출처 중복 제거 키. 문서는 같은 파일이라도 위치가 다르면 별도 항목이다. */
export function citationKey(c: Citation): string {
	if (c.source_kind === 'web') return `web:${c.url}`;
	const doc = c.path ? `path:${c.path}` : `index:${c.document_index}`;
	return `document:${doc}:${c.page ?? ''}:${c.line_start ?? ''}:${c.line_end ?? ''}`;
}

/** http/https URL 만 허용(javascript:·data: 등 스킴 클릭 실행 방어). */
function isSafeHttpUrl(url: string): boolean {
	try {
		const u = new URL(url);
		return u.protocol === 'http:' || u.protocol === 'https:';
	} catch {
		return false;
	}
}

function positiveInt(value: unknown): number | null {
	return Number.isInteger(value) && (value as number) >= 1 ? (value as number) : null;
}

function nonEmpty(value: unknown): string | null {
	return typeof value === 'string' && value.trim().length > 0 ? value : null;
}

/** unknown(저장/스트림) → Citation[] 방어적 정규화. */
export function normalizeCitations(value: unknown): Citation[] {
	if (!Array.isArray(value)) return [];
	const out: Citation[] = [];
	for (const raw of value) {
		if (!raw || typeof raw !== 'object') continue;
		const c = raw as Record<string, unknown>;
		const title = typeof c.title === 'string' ? c.title : null;
		const snippet = typeof c.snippet === 'string' ? c.snippet : null;
		const quote = nonEmpty(c.quote);
		if (typeof c.url === 'string' && isSafeHttpUrl(c.url)) {
			out.push({ source_kind: 'web', url: c.url, title, snippet, ...(quote ? { quote } : {}) });
			continue;
		}
		if (c.source_kind !== 'document') continue;
		const documentIndex =
			Number.isInteger(c.document_index) && (c.document_index as number) >= 0 ? (c.document_index as number) : null;
		const path = nonEmpty(c.path);
		if (documentIndex === null && path === null) continue;
		const page = positiveInt(c.page);
		const lineStart = positiveInt(c.line_start);
		const lineEnd = lineStart !== null ? positiveInt(c.line_end) : null;
		out.push({
			source_kind: 'document',
			...(documentIndex !== null ? { document_index: documentIndex } : {}),
			title,
			snippet,
			...(path ? { path } : {}),
			...(page ? { page } : {}),
			...(lineStart ? { line_start: lineStart } : {}),
			...(lineEnd && lineStart && lineEnd >= lineStart ? { line_end: lineEnd } : {}),
			...(quote ? { quote } : {})
		});
	}
	return out;
}

/**
 * 여러 메시지의 출처를 URL 또는 입력 문서 index 기준으로 중복 제거한다.
 * 더 풍부한 항목(title/snippet 보유)으로 업그레이드한다.
 */
export function aggregateCitations(messages: { citations?: unknown }[]): Citation[] {
	const bySource = new Map<string, Citation>();
	for (const message of messages) {
		for (const citation of normalizeCitations(message.citations)) {
			const key = citationKey(citation);
			const existing = bySource.get(key);
			if (!existing) {
				bySource.set(key, citation);
			} else {
				if (!existing.title && citation.title) existing.title = citation.title;
				if (!existing.snippet && citation.snippet) existing.snippet = citation.snippet;
				if (!existing.quote && citation.quote) existing.quote = citation.quote;
			}
		}
	}
	return [...bySource.values()];
}

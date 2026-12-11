/**
 * 채팅 답변 근거 인덱스 — 출처 패널(검색·웹 페이지·문서)과 메시지 하단 출처 스트립이 공유하는 순수 함수.
 *
 * 근거는 세 곳에서 모은다.
 * - 제공자가 반환해 저장한 citation(웹 URL, 문서 경로·페이지·줄·구문)
 * - 실행 기록(run activity)의 검색 도구 호출 인자 → 검색어, 결과 텍스트의 URL → 검색 결과 도메인
 * - 실행 기록의 웹 열람 도구 호출 인자 → 실제로 열어 본 페이지, 결과 텍스트 → 내용 미리보기
 *
 * 레거시 메시지는 activity 대신 assistant tool_calls 만 있으므로 그 인자에서도 검색어/열람 URL 을 읽는다.
 */

import type { RunActivityItem } from './chatRunReducer';
import { parseAssistantToolCalls, type ToolActivityItem } from './chatToolActivity';
import { citationDomain, citationKey, normalizeCitations, type Citation } from './chatCitations';

export type SourceToolStatus = 'running' | 'completed' | 'failed';

export interface SearchQueryEntry {
	key: string;
	query: string;
	tool: string;
	status: SourceToolStatus;
	/** 검색 결과 텍스트에서 찾은 URL(중복 제거, 최대 RESULT_URL_LIMIT). */
	resultUrls: string[];
}

export interface WebSourceEntry {
	key: string;
	url: string;
	domain: string;
	title: string | null;
	/** 제공자가 준 스니펫 또는 열람 결과 앞부분. */
	preview: string | null;
	quote: string | null;
	/** 답변 citation 으로 인용됐는지. false 면 열람만 한 페이지다. */
	cited: boolean;
	/** 웹 열람 도구로 실제 내용을 확인했는지. */
	fetched: boolean;
	status: SourceToolStatus | null;
}

export interface MessageSources {
	searches: SearchQueryEntry[];
	web: WebSourceEntry[];
	documents: Citation[];
}

export type SourceBadge =
	| { key: string; kind: 'web'; domain: string; monogram: string; tone: number }
	| { key: string; kind: 'document'; label: string; tone: number };

export const RESULT_URL_LIMIT = 8;
export const PREVIEW_LIMIT = 1200;
export const SOURCE_TONE_COUNT = 6;

const QUERY_KEYS = ['query', 'q', 'search_query', 'search', 'keywords', 'keyword', 'term'] as const;
const QUERY_LIST_KEYS = ['queries', 'search_queries'] as const;
const URL_KEYS = ['url', 'uri', 'href', 'link', 'page_url'] as const;
const URL_LIST_KEYS = ['urls', 'links'] as const;

/** 검색 도구 여부 — managed_web_search, mcp__x__search, memory_search 등. */
export function isSearchTool(name: string): boolean {
	const tail = name.split('__').at(-1) ?? name;
	return /search|query|lookup/i.test(tail) && !/fetch/i.test(tail);
}

/** 웹 열람 도구 여부 — managed_web_fetch, browse, open_url 등. */
export function isFetchTool(name: string): boolean {
	const tail = name.split('__').at(-1) ?? name;
	return /fetch|browse|open_?url|read_?url|scrape|crawl|visit/i.test(tail);
}

function safeHttpUrl(value: unknown): string | null {
	if (typeof value !== 'string') return null;
	try {
		const parsed = new URL(value.trim());
		return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.toString() : null;
	} catch {
		return null;
	}
}

function nonEmptyString(value: unknown): string | null {
	return typeof value === 'string' && value.trim().length > 0 ? value.trim() : null;
}

/** 도구 인자에서 검색어 목록을 뽑는다. */
export function queriesFromArguments(args: Record<string, unknown>): string[] {
	const out: string[] = [];
	for (const key of QUERY_KEYS) {
		const value = nonEmptyString(args[key]);
		if (value) out.push(value);
	}
	for (const key of QUERY_LIST_KEYS) {
		const list = args[key];
		if (!Array.isArray(list)) continue;
		for (const entry of list) {
			const value = nonEmptyString(entry);
			if (value) out.push(value);
		}
	}
	return [...new Set(out)];
}

/** 도구 인자에서 열람 URL 목록을 뽑는다. */
export function urlsFromArguments(args: Record<string, unknown>): string[] {
	const out: string[] = [];
	for (const key of URL_KEYS) {
		const value = safeHttpUrl(args[key]);
		if (value) out.push(value);
	}
	for (const key of URL_LIST_KEYS) {
		const list = args[key];
		if (!Array.isArray(list)) continue;
		for (const entry of list) {
			const value = safeHttpUrl(entry);
			if (value) out.push(value);
		}
	}
	return [...new Set(out)];
}

/** 결과 텍스트에서 http(s) URL 을 순서대로 중복 없이 뽑는다. */
export function urlsFromText(text: string, limit = RESULT_URL_LIMIT): string[] {
	const out: string[] = [];
	const seen = new Set<string>();
	for (const match of text.matchAll(/https?:\/\/[^\s<>"'`)\]}]+/g)) {
		const url = safeHttpUrl(match[0].replace(/[.,;:!?]+$/, ''));
		if (!url || seen.has(url)) continue;
		seen.add(url);
		out.push(url);
		if (out.length >= limit) break;
	}
	return out;
}

function clip(text: string | null, limit = PREVIEW_LIMIT): string | null {
	if (!text) return null;
	const trimmed = text.trim();
	if (!trimmed) return null;
	return trimmed.length > limit ? `${trimmed.slice(0, limit).trimEnd()}…` : trimmed;
}

function parseArgs(raw: string | null | undefined): Record<string, unknown> {
	if (!raw) return {};
	try {
		const parsed: unknown = JSON.parse(raw);
		return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, unknown>) : {};
	} catch {
		return {};
	}
}

interface ToolEvidence {
	id: string;
	name: string;
	args: Record<string, unknown>;
	status: SourceToolStatus;
	text: string | null;
}

function toolEvidence(message: SourceMessage): ToolEvidence[] {
	const activity = message.activityItems ?? message.execution?.activity ?? [];
	const tools = activity
		.filter((item): item is Extract<RunActivityItem, { kind: 'tool' }> => item.kind === 'tool')
		.sort((left, right) => left.seq - right.seq)
		.map((item) => ({
			id: item.callId,
			name: item.name,
			args: item.arguments ?? {},
			status: item.status,
			text:
				item.content
					.filter((part): part is Extract<typeof part, { type: 'text' }> => part.type === 'text')
					.map((part) => part.text)
					.join('\n') || null
		}));
	if (tools.length) return tools;
	// activity 가 없는 메시지: 라이브 toolItems·표시용 tool_items(결과 포함) → 레거시 tool_calls(인자만) 순.
	const presented = message.toolItems?.length ? message.toolItems : message.tool_items ?? [];
	const fallback = presented.length ? presented : parseAssistantToolCalls(message.tool_calls).map((item) => ({ ...item, running: false }));
	return fallback.map((item, index) => ({
		id: item.id ?? `legacy:${index}`,
		name: item.name,
		args: parseArgs(item.args),
		status: item.running ? ('running' as const) : item.status === 'failed' ? ('failed' as const) : ('completed' as const),
		text: item.result ?? null
	}));
}

export interface SourceMessage {
	id?: string;
	citations?: unknown;
	parts?: unknown;
	tool_calls?: unknown;
	activityItems?: RunActivityItem[];
	toolItems?: ToolActivityItem[];
	tool_items?: ToolActivityItem[];
	execution?: { activity?: RunActivityItem[] | null } | null;
}

/** 같은 문서(위치만 다른 인용 포함)를 하나로 셀 때 쓰는 식별자. */
export function documentIdentity(doc: Citation): string {
	return doc.path ?? doc.source_id ?? doc.asset_id ?? doc.url ?? `index:${doc.document_index}`;
}

/** 한 답변 메시지의 근거를 모은다. */
export function messageSources(message: SourceMessage): MessageSources {
	// 저장된 citations 와 정식 parts 의 citation 을 함께 읽는다(aggregateCitations 와 같은 입력).
	const canonical = Array.isArray(message.parts)
		? message.parts.filter((part) => part && typeof part === 'object' && (part as { type?: unknown }).type === 'citation')
		: [];
	const citations = normalizeCitations([...(Array.isArray(message.citations) ? message.citations : []), ...canonical]);
	const searches: SearchQueryEntry[] = [];
	const web = new Map<string, WebSourceEntry>();
	const documents = new Map<string, Citation>();

	for (const citation of citations) {
		// 웹이 아닌 출처(문서·데이터 소스·도구 결과·사용자 입력·자산)는 문서 탭에 모은다.
		if (citation.source_kind !== 'web' || !citation.url) {
			const key = citationKey(citation);
			if (!documents.has(key)) documents.set(key, { ...citation });
			continue;
		}
		const url = citation.url;
		if (web.has(url)) continue;
		web.set(url, {
			key: `web:${url}`,
			url,
			domain: citationDomain(url),
			title: citation.title?.trim() || null,
			preview: clip(citation.snippet ?? null),
			quote: citation.quote ?? null,
			cited: true,
			fetched: false,
			status: null
		});
	}

	for (const tool of toolEvidence(message)) {
		if (isFetchTool(tool.name)) {
			for (const url of urlsFromArguments(tool.args)) {
				const existing = web.get(url);
				if (existing) {
					existing.fetched = true;
					existing.status = tool.status;
					existing.preview ??= clip(tool.text);
					continue;
				}
				web.set(url, {
					key: `web:${url}`,
					url,
					domain: citationDomain(url),
					title: null,
					preview: clip(tool.text),
					quote: null,
					cited: false,
					fetched: true,
					status: tool.status
				});
			}
			continue;
		}
		if (!isSearchTool(tool.name)) continue;
		const resultUrls = tool.text ? urlsFromText(tool.text) : [];
		for (const query of queriesFromArguments(tool.args)) {
			searches.push({ key: `search:${tool.id}:${query}`, query, tool: tool.name, status: tool.status, resultUrls });
		}
	}

	return { searches, web: [...web.values()], documents: [...documents.values()] };
}

/** 대화 전체 근거 — 메시지 순서를 유지하며 URL·문서 위치·검색어 기준으로 중복 제거한다. */
export function conversationSources(messages: SourceMessage[]): MessageSources {
	const searches = new Map<string, SearchQueryEntry>();
	const web = new Map<string, WebSourceEntry>();
	const documents = new Map<string, Citation>();
	for (const message of messages) {
		const sources = messageSources(message);
		for (const search of sources.searches) {
			const key = `${search.tool}:${search.query}`;
			if (!searches.has(key)) searches.set(key, search);
		}
		for (const entry of sources.web) {
			const existing = web.get(entry.url);
			if (!existing) {
				web.set(entry.url, { ...entry });
				continue;
			}
			existing.cited ||= entry.cited;
			existing.fetched ||= entry.fetched;
			existing.title ??= entry.title;
			existing.preview ??= entry.preview;
			existing.quote ??= entry.quote;
		}
		for (const doc of sources.documents) {
			const key = citationKey(doc);
			if (!documents.has(key)) documents.set(key, doc);
		}
	}
	return { searches: [...searches.values()], web: [...web.values()], documents: [...documents.values()] };
}

export function sourceCount(sources: MessageSources): number {
	return sources.web.length + sources.documents.length;
}

export function hasAnySource(sources: MessageSources): boolean {
	return sources.searches.length > 0 || sourceCount(sources) > 0;
}

/** 문자열 → 0..SOURCE_TONE_COUNT-1 안정 해시(도메인마다 같은 색). */
export function sourceTone(value: string): number {
	let hash = 0;
	for (let index = 0; index < value.length; index++) hash = (hash * 31 + value.charCodeAt(index)) >>> 0;
	return hash % SOURCE_TONE_COUNT;
}

const SECOND_LEVEL_SUFFIXES = new Set(['co', 'com', 'ac', 'go', 'or', 'ne', 'net', 'org', 'gov', 'edu']);

/** 등록 도메인의 이름 부분 — docs.openstack.org → openstack, news.naver.co.kr → naver. */
export function registrableName(domain: string): string {
	const labels = domain.toLowerCase().split('.').filter(Boolean);
	if (labels.length < 2) return labels[0] ?? domain;
	const secondLast = labels.at(-2)!;
	const countryTld = labels.at(-1)!.length === 2;
	if (countryTld && labels.length >= 3 && SECOND_LEVEL_SUFFIXES.has(secondLast)) return labels.at(-3)!;
	return secondLast;
}

/** 등록 도메인 이름의 첫 글자 대문자 모노그램(사이트 브랜드에 가깝게). */
export function domainMonogram(domain: string): string {
	const letter = registrableName(domain).match(/[\p{L}\p{N}]/u)?.[0] ?? '?';
	return letter.toUpperCase();
}

/**
 * 메시지 하단 favicon 스택용 배지 — 도메인 단위로 묶어 앞에서부터 limit 개.
 * 이미지 요청 없이(CSP img-src·외부 추적 회피) 모노그램으로 그린다.
 */
export function sourceBadges(sources: MessageSources, limit = 5): SourceBadge[] {
	const badges: SourceBadge[] = [];
	const seenDomains = new Set<string>();
	for (const entry of sources.web) {
		if (seenDomains.has(entry.domain)) continue;
		seenDomains.add(entry.domain);
		badges.push({ key: entry.key, kind: 'web', domain: entry.domain, monogram: domainMonogram(entry.domain), tone: sourceTone(entry.domain) });
	}
	const seenDocs = new Set<string>();
	for (const doc of sources.documents) {
		const id = documentIdentity(doc);
		if (seenDocs.has(id)) continue;
		seenDocs.add(id);
		badges.push({ key: citationKey(doc), kind: 'document', label: id, tone: sourceTone(id) });
	}
	return badges.slice(0, limit);
}

/** 서로 다른 출처 도메인/문서 수 — 스트립의 "N곳" 표기용. */
export function distinctOriginCount(sources: MessageSources): number {
	const domains = new Set(sources.web.map((entry) => entry.domain));
	const docs = new Set(sources.documents.map(documentIdentity));
	return domains.size + docs.size;
}

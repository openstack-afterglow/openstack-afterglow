/**
 * 채팅 토큰 사용량·컨텍스트 구성 막대 — 순수 함수.
 *
 * - 대화 누적: 현재 경로 assistant 메시지의 token_prompt/token_completion 합.
 * - 최근 실행: 가장 마지막 assistant 메시지(스트리밍 중이면 라이브 usage 우선).
 * - 컨텍스트 막대: ContextState.breakdown 의 포함 구성 요소를 context_limit 대비 비율로 쌓는다.
 */

import type { ContextState } from './chatContracts';

export interface TokenPair {
	input: number;
	output: number;
}

export interface ChatTokenUsage {
	conversation: TokenPair;
	/** 마지막 응답 1회분. 측정값이 없으면 null. */
	last: TokenPair | null;
	/** 토큰이 기록된 응답 수. */
	responses: number;
	/** 진행 중 응답의 라이브 사용량이 포함됐는지. */
	live: boolean;
}

interface UsageMessage {
	role: string;
	token_prompt?: number | null;
	token_completion?: number | null;
}

function count(value: number | null | undefined): number | null {
	return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null;
}

export function tokenUsageFromMessages(
	messages: UsageMessage[],
	live: { promptTokens: number; completionTokens: number } | null = null
): ChatTokenUsage {
	const conversation: TokenPair = { input: 0, output: 0 };
	let last: TokenPair | null = null;
	let responses = 0;
	for (const message of messages) {
		if (message.role !== 'assistant') continue;
		const input = count(message.token_prompt);
		const output = count(message.token_completion);
		if (input === null && output === null) continue;
		responses += 1;
		conversation.input += input ?? 0;
		conversation.output += output ?? 0;
		last = { input: input ?? 0, output: output ?? 0 };
	}
	if (live) {
		conversation.input += live.promptTokens;
		conversation.output += live.completionTokens;
		last = { input: live.promptTokens, output: live.completionTokens };
	}
	return { conversation, last, responses, live: live !== null };
}

export interface ContextSegment {
	id: string;
	tokens: number;
	/** context_limit 대비 %(0..100). */
	percent: number;
	/** 막대 색 tone 인덱스(0..7). */
	tone: number;
}

const SEGMENT_ORDER = ['messages', 'mcp_tools', 'tools', 'system_prompt', 'skills', 'workspace', 'memory', 'agent', 'summary', 'attachments', 'overhead'];

/** 포함된 구성 요소를 큰 순서가 아닌 고정 순서로 쌓아 회차 간 색·위치가 흔들리지 않게 한다. */
export function contextSegments(state: ContextState | null): ContextSegment[] {
	const limit = state?.context_limit;
	const components = state?.breakdown?.components;
	if (!limit || limit <= 0 || !components) return [];
	return components
		.filter((component) => component.included && component.tokens !== null && component.tokens > 0)
		.map((component) => {
			const order = SEGMENT_ORDER.indexOf(component.id);
			return {
				id: component.id,
				tokens: component.tokens!,
				percent: Math.min(100, (component.tokens! / limit) * 100),
				tone: order >= 0 ? order % 8 : 7,
				order: order >= 0 ? order : SEGMENT_ORDER.length
			};
		})
		.sort((left, right) => left.order - right.order)
		.map(({ order: _order, ...segment }) => segment);
}

/** 출력·안전 예약을 뺀 남은 입력 여유(%). 알 수 없으면 null. */
export function contextFreePercent(state: ContextState | null): number | null {
	if (!state?.context_limit || state.input_budget === null || state.input_tokens === null) return null;
	return Math.max(0, ((state.input_budget - state.input_tokens) / state.context_limit) * 100);
}

/**
 * 입력창 모델 메뉴의 "빠른 선택" 목록 — 순수 함수.
 *
 * 현재 모델을 맨 위에 두고, 최근에 고른 모델, 그다음 카탈로그 순서로 채운다.
 * 도메인 과금이 준비되지 않은 모델은 빠른 목록에서 뺀다(전체 목록 창에서 이유와 함께 보인다).
 */

const RECENT_KEY = 'afterglow.chat.recentModels';

interface StorageLike {
	getItem(key: string): string | null;
	setItem(key: string, value: string): void;
}

export function readRecentModels(storage: StorageLike | null | undefined): number[] {
	try {
		const parsed: unknown = JSON.parse(storage?.getItem(RECENT_KEY) ?? '[]');
		return Array.isArray(parsed) ? parsed.filter((id): id is number => Number.isInteger(id)) : [];
	} catch {
		return [];
	}
}

/** 고른 모델을 최근 목록 맨 앞에 둔다. 저장이 막힌 환경에서는 메모리 값만 돌려준다. */
export function rememberRecentModel(storage: StorageLike | null | undefined, id: number, limit = 8): number[] {
	const next = [id, ...readRecentModels(storage).filter((entry) => entry !== id)].slice(0, limit);
	try {
		storage?.setItem(RECENT_KEY, JSON.stringify(next));
	} catch {
		/* storage 차단 시 이번 세션에서만 유지 */
	}
	return next;
}

export function quickModels<T extends { id: number; recommend_rank?: number | null }>(
	models: T[],
	selectedId: number | null,
	recentIds: number[],
	isReady: (model: T) => boolean,
	limit = 4
): T[] {
	const byId = new Map(models.map((model) => [model.id, model]));
	const out: T[] = [];
	const push = (model: T | undefined) => {
		if (model && out.length < limit && !out.includes(model) && (model.id === selectedId || isReady(model))) out.push(model);
	};
	const recommended = models
		.filter((model) => model.recommend_rank != null)
		.toSorted((a, b) => a.recommend_rank! - b.recommend_rank! || a.id - b.id);
	if (recommended.length) {
		const selected = byId.get(selectedId ?? -1);
		const selectedIsRecommended = selected !== undefined && recommended.some((model) => model.id === selected.id);
		const recommendationLimit = selected && !selectedIsRecommended ? Math.max(0, limit - 1) : limit;
		for (const model of recommended.slice(0, recommendationLimit)) push(model);
		push(selected);
		for (const id of recentIds) push(byId.get(id));
	} else {
		push(byId.get(selectedId ?? -1));
		for (const id of recentIds) push(byId.get(id));
	}
	for (const model of models) push(model);
	return out;
}

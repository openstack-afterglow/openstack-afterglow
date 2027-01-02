<script lang="ts">
	/**
	 * 출처 favicon 대용 모노그램. 외부 favicon 이미지를 요청하지 않는다(CSP img-src, 방문 추적 회피).
	 * tone 은 도메인 해시(0..5)이며 기존 의미 토큰에 매핑된다 — 새 색상 토큰을 만들지 않는다.
	 */
	interface Props {
		kind: 'web' | 'document' | 'search';
		/** web: 한 글자 모노그램. */
		monogram?: string;
		tone?: number;
		size?: 'sm' | 'md';
		/** 스택 안에서 겹쳐 그릴 때 테두리로 분리. */
		stacked?: boolean;
		title?: string;
	}
	let { kind, monogram = '?', tone = 0, size = 'sm', stacked = false, title }: Props = $props();
	const toneIndex = $derived(((Math.trunc(tone) % 6) + 6) % 6);
</script>

<span
	class="source-monogram tone-{toneIndex} {size}"
	class:stacked
	class:document={kind === 'document'}
	class:search={kind === 'search'}
	{title}
	aria-hidden="true"
>
	{#if kind === 'document'}
		<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" stroke-linejoin="round" /><path d="M14 3v5h5M9 13h6M9 17h4" stroke-linecap="round" stroke-linejoin="round" /></svg>
	{:else if kind === 'search'}
		<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="11" cy="11" r="6.5" /><path d="M20 20l-4.2-4.2" stroke-linecap="round" /></svg>
	{:else}
		{monogram}
	{/if}
</span>

<style>
	.source-monogram {
		--source-tone: var(--color-accent);
		display: inline-flex;
		flex: 0 0 auto;
		align-items: center;
		justify-content: center;
		border-radius: 999px;
		background: color-mix(in oklab, var(--source-tone) 24%, var(--color-surface-raised));
		color: var(--color-ink-0);
		font-weight: 650;
		line-height: 1;
		user-select: none;
	}
	.sm { inline-size: 1.25rem; block-size: 1.25rem; font-size: 0.625rem; }
	.md { inline-size: 1.75rem; block-size: 1.75rem; font-size: 0.8125rem; }
	.sm svg { inline-size: 0.7rem; block-size: 0.7rem; }
	.md svg { inline-size: 0.95rem; block-size: 0.95rem; }
	.stacked { box-shadow: 0 0 0 2px var(--color-surface-base); }
	.document { border-radius: var(--radius-sm); }
	.tone-0 { --source-tone: var(--color-accent); }
	.tone-1 { --source-tone: var(--color-accent-2); }
	.tone-2 { --source-tone: var(--color-warm); }
	.tone-3 { --source-tone: var(--color-state-info); }
	.tone-4 { --source-tone: var(--color-state-success); }
	.tone-5 { --source-tone: var(--color-state-warning); }
	.search { --source-tone: var(--color-state-neutral); }
	@media (forced-colors: active) {
		.source-monogram { border: 1px solid CanvasText; }
	}
</style>

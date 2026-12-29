<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/port-panel';
	// 일반 사용자 상세의 논리 포트 그림 한 구역. 좁은 패널에서는 케이블이 세로로 선다.
	let { title, children }: { title: string; children: Snippet } = $props();
</script>

<section class="ports-section" aria-label={title}>
	<header><h3>{title}</h3><p>{t('logical')}</p></header>
	{@render children()}
</section>

<style>
	.ports-section { container: ports / inline-size; display: grid; gap: .5rem; min-width: 0; margin-bottom: 1rem; }
	header { display: flex; flex-wrap: wrap; align-items: baseline; gap: .125rem .75rem; min-width: 0; }
	h3 { font-size: var(--type-body); font-weight: 600; color: var(--color-ink-1); overflow-wrap: anywhere; }
	p { font-size: var(--type-support); color: var(--color-ink-2); }
</style>

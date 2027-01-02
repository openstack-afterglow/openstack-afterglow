<script lang="ts">
	import { onDestroy } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { PACKAGES_PATH } from '$lib/utils/gpuPackages';

	let { residentId, token, projectId }: { residentId: string; token: string; projectId: string } = $props();
	interface Row { name: string; description: string; candidate: string | null; installed: string | null; origin: string | null }
	interface Page { items: Row[]; offset: number; next_offset: number | null }
	let query = $state('');
	let submitted = $state('');
	let result = $state.raw<Page | null>(null);
	let busy = $state(false);
	let failed = $state(false);
	const controller = new AbortController();
	onDestroy(() => controller.abort());
	async function search(offset: number) {
		if (busy) return;
		const value = offset === 0 ? query.trim() : submitted;
		busy = true;
		failed = false;
		result = null;
		try {
			const params = new URLSearchParams({ q: value, offset: String(offset) });
			result = await api.get<Page>(`${PACKAGES_PATH}/instances/${encodeURIComponent(residentId)}/apt-cache?${params}`, token, projectId,
				{ signal: controller.signal, refresh: true });
			submitted = value;
		} catch { if (!controller.signal.aborted) failed = true; }
		finally { busy = false; }
	}
</script>

<details class="space-y-3 rounded-md border border-line p-3">
	<summary class="min-h-11 cursor-pointer py-2 font-medium text-ink-0">{t('cache.title')}</summary>
	<form class="flex flex-wrap gap-2" onsubmit={(event) => { event.preventDefault(); void search(0); }}>
		<div class="min-w-52 flex-1"><TextInput bind:value={query} type="search" maxlength={100} ariaLabel={t('cache.query')} placeholder={t('cache.query')} /></div>
		<Button type="submit" disabled={busy}>{t('cache.search')}</Button>
	</form>
	<div aria-live="polite" aria-busy={busy}>
		{#if failed}<Alert flat tone="danger">{t('cache.failed')}</Alert>{/if}
		{#if result}
			<ul class="divide-y divide-line" role="list">
				{#each result.items as item (item.name)}
					<li class="space-y-2 py-3 text-sm">
						<p class="break-all font-mono text-ink-0">{item.name}</p>
						<p class="break-words text-ink-2">{item.description}</p>
						<dl class="grid gap-1 sm:grid-cols-3">
							{#each [['cache.candidate', item.candidate], ['col.installed', item.installed], ['col.origin', item.origin]] as [label, value]}
								<div class="min-w-0"><dt class="text-ink-2">{t(label as 'cache.candidate' | 'col.installed' | 'col.origin')}</dt><dd class="break-all text-ink-1">{value ?? '—'}</dd></div>
							{/each}
						</dl>
					</li>
				{:else}<li class="text-sm text-ink-2">{t('list.empty')}</li>{/each}
			</ul>
			<div class="flex flex-wrap gap-2">
				{#if result.offset > 0}<Button size="sm" variant="secondary" onclick={() => void search(Math.max(0, (result?.offset ?? 0) - 30))}>{t('cache.previous')}</Button>{/if}
				{#if result.next_offset !== null}<Button size="sm" variant="secondary" onclick={() => void search(result?.next_offset ?? 0)}>{t('cache.next')}</Button>{/if}
			</div>
		{/if}
	</div>
</details>

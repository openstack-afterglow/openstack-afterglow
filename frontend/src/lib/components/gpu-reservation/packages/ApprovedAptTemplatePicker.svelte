<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Field } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { TEMPLATES_PATH, type AptTemplate, type TemplatePage } from '$lib/utils/gpuAptTemplates';

	let { token, projectId, disabled = false, value = $bindable<AptTemplate | null>(null) }: {
		token: string; projectId: string; disabled?: boolean; value?: AptTemplate | null;
	} = $props();
	const id = $props.id();
	const controller = new AbortController();
	let rows = $state.raw<AptTemplate[]>([]);
	let offset = $state<number | null>(0);
	let busy = $state(false);
	let failed = $state(false);
	async function load() {
		if (busy || offset === null) return;
		busy = true;
		try {
			const result = await api.get<TemplatePage>(`${TEMPLATES_PATH}?offset=${offset}`, token, projectId, { signal: controller.signal, refresh: true });
			rows = [...rows, ...result.items];
			offset = result.next_offset;
			failed = false;
		} catch {
			if (!controller.signal.aborted) failed = true;
		} finally { busy = false; }
	}
	onMount(() => { void load(); return () => controller.abort(); });
</script>

<Field label={t('template.choice')} for={id}>
	<select id={id} class="min-h-11 w-full rounded-md border border-line bg-surface-base px-3 text-sm text-ink-0" disabled={disabled}
		value={value?.id ?? ''} onchange={(event) => { value = rows.find(row => row.id === event.currentTarget.value) ?? null; }}>
		<option value="">{t('template.plain')}</option>
		{#each rows as row (row.id)}<option value={row.id}>{row.name} · v{row.version}</option>{/each}
	</select>
</Field>
{#if value}
	<p class="break-words text-sm text-ink-2">{value.description}</p>
	<p class="break-words font-mono text-sm text-ink-1">{value.packages.join(', ')}</p>
{/if}
{#if failed}<Alert flat tone="warning">{t('template.loadFailed')}</Alert>{/if}
{#if offset !== null && !busy}<Button size="sm" variant="secondary" onclick={() => void load()}>{t(failed ? 'template.retry' : 'template.more')}</Button>{/if}

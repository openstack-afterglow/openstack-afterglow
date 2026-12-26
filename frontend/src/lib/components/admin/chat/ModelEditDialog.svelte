<script module lang="ts">
	export interface EditEntry {
		id: string;
		label: string;
		value: string;
		action: string;
		onselect: () => void;
	}
</script>

<script lang="ts">
	import { t } from '$lib/i18n/ns/admin-chat';
	import Button from '$lib/components/ui/Button.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';

	let { name, modelId, entries, onclose }: { name: string; modelId: string; entries: EditEntry[]; onclose: () => void } = $props();
</script>

<!-- One entry point for every editing function of a model, next to the value it changes. -->
<FormModal open title={t('configuration.editModelTitle', { model: name })} onClose={onclose}>
	<p class="mb-3 break-all font-mono text-xs text-ink-2">{modelId}</p>
	<ul class="divide-y divide-line border-y border-line">
		{#each entries as entry (entry.id)}
			<li class="flex items-center justify-between gap-3 py-2">
				<div class="min-w-0">
					<p class="text-sm text-ink-1">{entry.label}</p>
					<p class="break-words text-xs text-ink-2">{entry.value}</p>
				</div>
				<Button variant="outline" size="sm" class="shrink-0" onclick={entry.onselect}>{entry.action}</Button>
			</li>
		{/each}
	</ul>
	{#snippet actions()}<Button variant="secondary" onclick={onclose}>{t('configuration.replaceClose')}</Button>{/snippet}
</FormModal>

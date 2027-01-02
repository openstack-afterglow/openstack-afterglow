<script lang="ts">
	import { t } from '$lib/i18n/ns/gpu-packages';

	/** Names and versions come from the guest: they are only ever shown as text. */
	let { label, rows, total = rows.length }: {
		label: string;
		rows: { name: string; old?: string | null; new?: string | null; note?: string }[];
		/** All of them, when the guest reported more than it may list. */
		total?: number;
	} = $props();
	const id = $props.id();
</script>

{#if rows.length}
	<section class="min-w-0" aria-labelledby={id}>
		<h4 {id} class="text-sm font-medium text-ink-0">{label}</h4>
		<!-- svelte-ignore a11y_no_noninteractive_tabindex (a scrollable region needs keyboard focus) -->
		<div class="mt-1 max-h-60 overflow-y-auto rounded-md border border-line bg-surface-sunken px-3" role="region" aria-labelledby={id} tabindex="0">
			<ul class="divide-y divide-line">
				{#each rows as row, index (index)}
					<li class="min-w-0 py-1.5 text-sm">
						<code class="break-all font-mono text-ink-0">{row.name}</code>
						{#if row.old || row.new}<span class="break-all font-mono text-xs text-ink-2">{[row.old, row.new].filter(Boolean).join(' → ')}</span>{/if}
						{#if row.note}<span class="text-xs text-ink-2">· {row.note}</span>{/if}
					</li>
				{/each}
			</ul>
		</div>
		{#if total > rows.length}<p class="mt-1 text-sm text-ink-2">{t('detail.more', { count: total - rows.length })}</p>{/if}
	</section>
{/if}

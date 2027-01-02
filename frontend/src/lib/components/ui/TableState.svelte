<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import Alert from './Alert.svelte';
	import LoadingState from './LoadingState.svelte';

	/**
	 * What a table without rows shows, inside its body and in its card view: the first load, a
	 * failure, "no matches" while rows are filtered away, or the empty text. A refresh keeps its
	 * rows, so this never replaces them.
	 */
	let { loading, error = '', total = 0, empty, label, actions }: {
		loading: boolean;
		error?: string;
		/** Rows before filters. More than none means that the filters hide them. */
		total?: number;
		empty: string;
		/** Text of the loader. */
		label?: string;
		/** Next to the error, "no matches" or empty text, such as a retry. */
		actions?: Snippet;
	} = $props();
</script>

{#if loading}
	<LoadingState variant="surface" {label} />
{:else if error}
	<Alert flat tone="danger" {actions}>{error}</Alert>
{:else}
	<div class="table-state" role="status"><p>{total ? t('table.noMatches') : empty}</p>{@render actions?.()}</div>
{/if}

<style>
	.table-state { display: grid; justify-items: center; gap: 0.75rem; padding: 2rem 1rem; color: var(--color-ink-2); font-size: var(--type-body); text-align: center; }
	.table-state p { margin: 0; }
</style>

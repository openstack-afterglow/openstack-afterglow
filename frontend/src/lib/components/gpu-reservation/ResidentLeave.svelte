<script lang="ts">
	import { Button, Card } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-leave';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import { residentCanDelete, residentCanDisconnect } from '$lib/utils/residentStatus';
	import ResidentDisconnect from './ResidentDisconnect.svelte';
	import ResidentRemoval from './ResidentRemoval.svelte';

	/** The two separate ways to leave, on the detail page. An external server only has the first one. */
	let { resident, projects, onchanged }: {
		resident: ResidentInstance;
		projects: readonly { id: string; name: string }[];
		onchanged: () => void | Promise<void>;
	} = $props();
	const id = $props.id();
	let disconnecting = $state<ResidentInstance | null>(null);
	let deleting = $state<ResidentInstance | null>(null);
	const internal = $derived(resident.management === 'managed');
</script>

{#snippet way(help: string, label: string, enabled: boolean, start: () => void)}
	<div class="flex flex-wrap items-center justify-between gap-3">
		<p class="min-w-0 flex-1 basis-64 text-sm text-ink-2">{help}</p>
		<Button variant="danger-outline" disabled={!enabled} onclick={start}>{label}</Button>
	</div>
{/snippet}

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<h2 id={`${id}-title`} class="mb-3 text-lg font-semibold text-ink-0">{internal ? t('section.title') : t('action.disconnect')}</h2>
		<div class="space-y-3">
			{@render way(t('section.disconnectHelp'), t('action.disconnect'), residentCanDisconnect(resident), () => { disconnecting = resident; })}
			{#if internal}{@render way(t('section.deleteHelp'), t('action.delete'), residentCanDelete(resident), () => { deleting = resident; })}{/if}
		</div>
		<ResidentDisconnect bind:resident={disconnecting} {onchanged} />
		{#if internal}<ResidentRemoval bind:resident={deleting} {projects} {onchanged} />{/if}
	</Card>
</section>

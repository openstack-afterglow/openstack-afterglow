<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-operations';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { gpuOperations, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
	import { copyText } from '$lib/utils/clipboard';
	import { operationView } from '$lib/utils/gpuOperationView';

	/** Only what the person changed. By default the newest operation is open and the ones before it are folded. */
	let folded = $state<Record<string, boolean>>({});
	let now = $state(Date.now());
	let copied = $state<{ id: string; ok: boolean } | null>(null);
	onMount(() => gpuOperations.mount());
	const entries = $derived.by(() => {
		// Reading the session here hides another person's operations in the same frame in which it changes.
		if (!$auth.token || !$authReady || $projectSwitching || $logoutInProgress || gpuOperations.held) return [];
		return gpuOperations.list;
	});
	const ticking = $derived(entries.some((entry) => entry.finishedAt === null));
	$effect(() => {
		if (!ticking) return;
		now = Date.now();
		const timer = setInterval(() => { now = Date.now(); }, 1000);
		return () => clearInterval(timer);
	});

	function href(operation: GpuOperation): string {
		if (operation.kind !== 'booking') return `/dashboard/compute/gpu-reservations?tab=manage&resident=${encodeURIComponent(operation.id)}`;
		if (operation.vpnRequired && operation.state === 'done') return '/dashboard/compute/gpu-reservations?tab=vpn';
		return `/dashboard/compute/gpu-reservations?booking=${encodeURIComponent(operation.id)}`;
	}
	function isFolded(id: string): boolean {
		return folded[id] ?? id !== entries.at(-1)?.id;
	}
	function toggle(id: string): void {
		folded = { ...folded, [id]: !isFolded(id) };
	}
	async function copy(operation: GpuOperation): Promise<void> {
		if (!operation.command) return;
		copied = { id: operation.id, ok: await copyText(operation.command) };
	}
</script>

{#if entries.length}
	<section class="operations relative flex w-full shrink-0 flex-col gap-2" aria-label={t('dock.label')} data-tour="gpu-operation-card">
		{#each entries as entry (entry.id)}
			{@const view = operationView(entry, now)}
			{@const small = isFolded(entry.id)}
			<article class="rounded-xl border border-line-2 bg-surface-raised p-4 text-sm text-ink-0 shadow-[var(--shadow-restraint)]" aria-label={`${view.title}: ${entry.name}`} data-state={entry.state}>
				<div class="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
					<div class="min-w-0">
						<p class="font-medium">{view.title}</p>
						{#if entry.name}<p class="break-words text-ink-2">{entry.name}</p>{/if}
					</div>
					<div class="flex shrink-0 flex-wrap justify-end gap-1">
						<Button variant="ghost" size="sm" ariaExpanded={!small} onclick={() => toggle(entry.id)}>{small ? t('dock.expand') : t('dock.collapse')}</Button>
						<Button variant="ghost" size="sm" ariaLabel={`${t('dock.dismiss')}: ${entry.name}`} onclick={() => gpuOperations.dismiss(entry.id)}>{t('dock.dismiss')}</Button>
					</div>
				</div>
				<p class="mt-2 break-words font-medium {view.tone === 'danger' ? 'text-state-danger-text' : view.tone === 'warning' ? 'text-state-warning-text' : view.tone === 'success' ? 'text-state-success-text' : 'text-ink-0'}" class:line-clamp-2={small} role="status" aria-live="polite" aria-atomic="true">{view.headline}</p>
				{#if !small}
					<div class="mt-3 flex gap-1" aria-hidden="true">
						{#each { length: view.total } as _, index (index)}
							<span class="h-1 flex-1 rounded-full {index + 1 < view.position || entry.state === 'done' ? view.tone === 'success' ? 'bg-state-success' : 'bg-accent'
								: index + 1 === view.position ? view.tone === 'danger' ? 'bg-state-danger' : view.tone === 'warning' ? 'bg-state-warning' : `bg-accent ${view.active ? 'motion-safe:animate-pulse' : ''}` : 'bg-surface-sunken'}"></span>
						{/each}
					</div>
					<div class="mt-1 flex flex-wrap justify-between gap-2 text-xs text-ink-2">
						<span>{t('dock.position', { current: view.position, total: view.total })}</span>
						{#if entry.state !== 'scheduled'}<span class="tabular-nums">{view.elapsed}</span>{/if}
					</div>
					{#if view.message}<p class="mt-2 break-words text-ink-1">{view.message}</p>{/if}
					{#if view.action}<p class="mt-1 break-words text-ink-2">{view.action}</p>{/if}
					{#if entry.state === 'done' && entry.command}
						<div class="mt-2 flex items-start gap-2 rounded-md border border-line bg-surface-sunken p-2">
							<code class="min-w-0 flex-1 select-all break-all text-xs">{entry.command}</code>
							<Button variant="secondary" size="sm" onclick={() => void copy(entry)}>{t('dock.copy')}</Button>
						</div>
						<p class="min-h-4 text-xs text-ink-2" role="status">{#if copied?.id === entry.id}{copied.ok ? t('dock.copied') : t('dock.copyFailed')}{/if}</p>
					{/if}
					<div class="mt-2 flex flex-wrap justify-end gap-1">
						{#if !entry.readable && entry.finishedAt === null}<Button variant="ghost" size="sm" onclick={() => gpuOperations.refresh()}>{t('dock.retry')}</Button>{/if}
						{#if entry.state !== 'gone'}<Button variant="ghost" size="sm" href={href(entry)} onclick={(event) => {
							if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
							event.preventDefault();
							void goto(href(entry));
						}}>{entry.vpnRequired && entry.state === 'done' ? t('dock.openVpn') : t('dock.open')}</Button>{/if}
					</div>
				{/if}
			</article>
		{/each}
	</section>
{/if}

<style>
	/* The card must not cover the buttons of a wizard or, where there is no room beside it, of a dialog.
	   Tracking goes on, and the card returns when they close. */
	:global(body:has([data-tour='wizard-nav'])) .operations { display: none; }
	@media (max-width: 1279px) {
		:global(body:has([role='dialog'][aria-modal='true'])) .operations { display: none; }
	}
</style>

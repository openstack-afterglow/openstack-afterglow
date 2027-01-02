<script lang="ts">
	import { separatedSpace } from '$lib/stores/separatedSpace';
	import { onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { Button } from '$lib/components/ui';
	import K3sProgressModal from '$lib/components/dashboard/drover/K3sProgressModal.svelte';
	import { K3S_CREATE_STEPS, K3S_DELETE_STEPS } from '$lib/components/k3sSteps';
	import { siteConfig } from '$lib/config/site';
	import { t } from '$lib/i18n/ns/operations';
	import { DOCK_GAP, liftDock, NARROW, openDialogs, placeDock } from '$lib/operations/placement';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { gpuOperations, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
	import { k3sOperations } from '$lib/stores/k3sOperations.svelte';
	import { operations, type Operation } from '$lib/stores/operations.svelte';
	import { observedProjectPermissions } from '$lib/stores/servicePermissions';
	import { uploadQueue, type UploadJob } from '$lib/stores/uploadQueue';
	import { fadeMotion, reflow } from '$lib/utils/motion';
	import GpuOperationCard from './GpuOperationCard.svelte';
	import K3sOperationCard from './K3sOperationCard.svelte';
	import ResourceOperationCard from './ResourceOperationCard.svelte';
	import UploadCard from './UploadCard.svelte';

	/** Cards that are shown at once; the summary counts the others and opens them. */
	const VISIBLE = 4;
	/** Time in view after which a successful card leaves. Failures and everything uncertain stay. */
	const LEAVE_INSTANT_S = 8;
	const LEAVE_WATCHED_S = 60;

	let { uploads = true }: { uploads?: boolean } = $props();

	type K3sEntry = (typeof k3sOperations.entries)[number];
	type Phase = 'running' | 'finished' | 'failed';
	type Card = { key: string; at: number; phase: Phase }
		& ({ kind: 'resource'; entry: Operation } | { kind: 'gpu'; entry: GpuOperation } | { kind: 'k3s'; entry: K3sEntry } | { kind: 'uploads'; jobs: UploadJob[] });

	/** Only what the person changed. By default the newest card is open and the ones before it are folded. */
	let folded = $state<Record<string, boolean>>({});
	let all = $state(false);
	let now = $state(Date.now());
	let jobs = $state.raw<UploadJob[]>([]);
	let width = $state(typeof window === 'undefined' ? 1280 : window.innerWidth);
	const CORNER = { right: DOCK_GAP, bottom: DOCK_GAP };
	let height = $state(typeof window === 'undefined' ? 720 : window.innerHeight);
	let place = $state<{ right: number; bottom: number } | null>(CORNER);
	let dock = $state<HTMLElement | null>(null);
	let attention = $state(false);
	const inView = new Map<string, number>();

	onMount(() => {
		const stop = [operations.mount(), gpuOperations.mount(), k3sOperations.mount(), uploadQueue.subscribe((list) => { jobs = list; })];
		return () => { for (const end of stop) end(); };
	});

	/** Reading the session here hides another person's operations in the same frame in which it changes. */
	const signedIn = $derived(!!$auth.token && $authReady && !$projectSwitching && !$logoutInProgress);
	const k3s = $derived.by(() => {
		void $siteConfig.runtime.api_base; void $observedProjectPermissions; void $auth.projectId; void $auth.userId; void $auth.sessionId;
		return signedIn ? k3sOperations.entries : [];
	});
	const cards = $derived.by((): Card[] => {
		const list: Card[] = [];
		if (signedIn) {
			for (const entry of operations.list) list.push({ kind: 'resource', key: entry.id, at: entry.startedAt, entry,
				phase: entry.items.some((item) => item.state === 'failed') ? 'failed' : entry.finishedAt === null ? 'running' : 'finished' });
			if (!$separatedSpace && !gpuOperations.held) for (const entry of gpuOperations.list) list.push({ kind: 'gpu', key: `gpu:${entry.id}`, at: entry.startedAt, entry,
				phase: entry.state === 'failed' ? 'failed' : entry.finishedAt === null ? 'running' : 'finished' });
			for (const entry of k3s) list.push({ kind: 'k3s', key: `k3s:${entry.id}`, at: entry.startedAt, entry,
				phase: entry.progress.step === 'failed' ? 'failed' : entry.progress.isTerminal ? 'finished' : 'running' });
		}
		if (uploads && jobs.length) list.push({ kind: 'uploads', key: 'uploads', at: Math.max(...jobs.map((job) => job.startTime)), jobs,
			phase: jobs.some((job) => job.status === 'uploading') ? 'running' : jobs.some((job) => job.status === 'error') ? 'failed' : 'finished' });
		return list.sort((a, b) => a.at - b.at);
	});
	const narrow = $derived(width < NARROW);
	const limit = $derived(narrow ? 1 : VISIBLE);
	const visible = $derived(all ? cards : cards.slice(-limit));
	const count = (phase: Phase) => cards.filter((card) => card.phase === phase).length;
	const running = $derived(count('running'));
	const failed = $derived(count('failed'));
	const finished = $derived(count('finished'));

	/** Height under which an open card would reach the buttons at the top of the page. */
	const OPEN_HEIGHT = 360;
	const low = $derived(place !== null && height - place.bottom < OPEN_HEIGHT);
	// Where there is little room even the newest card starts folded, because it stands over the page.
	const isFolded = (key: string): boolean => folded[key] ?? (narrow || low || key !== cards.at(-1)?.key);
	const toggle = (key: string): void => { folded = { ...folded, [key]: !isFolded(key) }; };

	function clearFinished(): void {
		operations.clearFinished();
		for (const card of cards) {
			if (card.phase !== 'finished') continue;
			if (card.kind === 'gpu') gpuOperations.dismiss(card.entry.id);
			else if (card.kind === 'k3s') k3sOperations.dismiss(card.entry.id);
			else if (card.kind === 'uploads') for (const job of card.jobs) uploadQueue.remove(job.id);
		}
	}

	const leaving = $derived(visible.flatMap((card) => card.kind === 'resource' && card.phase === 'finished' && card.entry.items.every((item) => item.state === 'done')
		? [{ id: card.entry.id, after: card.entry.instant ? LEAVE_INSTANT_S : LEAVE_WATCHED_S }] : []));
	const ticking = $derived(running > 0 || leaving.length > 0);
	$effect(() => {
		if (!ticking) return;
		now = Date.now();
		const timer = setInterval(() => {
			now = Date.now();
			// Time counts only while the card can be read, and stops while somebody points at the cards or uses them.
			if (attention || !place || document.visibilityState === 'hidden') return;
			for (const { id, after } of leaving) {
				const seen = (inView.get(id) ?? 0) + 1;
				inView.set(id, seen);
				if (seen >= after) { inView.delete(id); operations.dismiss(id); }
			}
		}, 1000);
		return () => clearInterval(timer);
	});

	const busy = $derived(jobs.some((job) => job.status === 'uploading'));
	$effect(() => {
		if (!busy) return;
		const hold = (event: BeforeUnloadEvent) => event.preventDefault();
		window.addEventListener('beforeunload', hold);
		return () => window.removeEventListener('beforeunload', hold);
	});

	const present = $derived(cards.length > 0);
	$effect(() => {
		if (!present) { place = CORNER; return; }
		let frame = 0;
		let late: ReturnType<typeof setTimeout> | undefined;
		// A message field grows while somebody writes, which changes no element.
		const sizes = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => soon());
		let watched: Element[] = [];
		const measure = () => {
			width = window.innerWidth;
			height = window.innerHeight;
			const main = document.getElementById('main-content')?.getBoundingClientRect();
			const wizard = document.querySelector("[data-tour='wizard-nav']") !== null;
			const boxes = openDialogs(document).filter((element) => !dock?.contains(element)).map((element) => element.getBoundingClientRect()).filter((box) => box.width > 0 && box.height > 0);
			const bars = [...document.querySelectorAll('[data-bottom-bar]')];
			for (const bar of watched) if (!bars.includes(bar)) sizes?.unobserve(bar);
			for (const bar of bars) if (!watched.includes(bar)) sizes?.observe(bar);
			watched = bars;
			const beside = wizard ? null : placeDock(width, boxes, main?.left ?? 0);
			const bottom = beside && liftDock(width, height, beside.right, bars.map((bar) => bar.getBoundingClientRect()));
			const next = beside && bottom !== null ? { right: beside.right, bottom } : null;
			if (next?.right !== place?.right || next?.bottom !== place?.bottom) place = next;
		};
		const soon = () => {
			cancelAnimationFrame(frame);
			frame = requestAnimationFrame(measure);
			// A panel slides in; its last position counts.
			clearTimeout(late);
			late = setTimeout(measure, 350);
		};
		const changes = new MutationObserver((records) => {
			if (records.some((record) => !dock?.contains(record.target))) soon();
		});
		changes.observe(document.body, { childList: true, subtree: true });
		window.addEventListener('resize', soon);
		document.addEventListener('pointerup', soon);
		untrack(measure);
		return () => {
			changes.disconnect();
			sizes?.disconnect();
			cancelAnimationFrame(frame);
			clearTimeout(late);
			window.removeEventListener('resize', soon);
			document.removeEventListener('pointerup', soon);
		};
	});
	$effect(() => {
		operations.setShown(place !== null);
		return () => operations.setShown(false);
	});

	/** Room at the end of the page, so that everything under the cards can be scrolled out from behind them. */
	$effect(() => {
		const element = dock;
		if (!element) return;
		const root = document.documentElement;
		const edge = place?.bottom ?? DOCK_GAP;
		const reserve = () => root.style.setProperty('--operation-dock-space', `${element.offsetHeight ? element.offsetHeight + edge + DOCK_GAP : 0}px`);
		reserve();
		const size = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(reserve);
		size?.observe(element);
		return () => { size?.disconnect(); root.style.removeProperty('--operation-dock-space'); };
	});
</script>

{#if present}
	<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
	<section bind:this={dock} data-operation-dock aria-label={t('label')} data-tour="gpu-operation-card"
		class="operations fixed z-[var(--z-toast)] flex max-h-[calc(100dvh-4rem-var(--dock-bottom))] w-96 max-w-[calc(100vw-2rem)] flex-col gap-2 overflow-y-auto max-md:w-[calc(100vw-1rem)] max-md:max-w-none max-md:max-h-[min(60dvh,calc(100dvh-4rem-var(--dock-bottom)))]"
		style:right={`${place?.right ?? DOCK_GAP}px`} style:bottom="var(--dock-bottom)" style:--dock-bottom={`${place?.bottom ?? DOCK_GAP}px`} style:display={place ? undefined : 'none'}
		onpointerenter={() => { attention = true; }} onpointerleave={() => { attention = false; }}
		onfocusin={() => { attention = true; }} onfocusout={(event) => { if (!dock?.contains(event.relatedTarget as Node | null)) attention = false; }}>
		{#if cards.length > 1}
			<div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-xl border border-line-2 bg-surface-raised px-4 py-2 text-xs text-ink-1 shadow-[var(--shadow-restraint)] max-md:px-3 max-md:py-1">
				<p>{t('summary.running', { count: running })}{#if finished} · {t('summary.finished', { count: finished })}{/if}{#if failed} · <span class="font-medium text-state-danger-text">{t('summary.failed', { count: failed })}</span>{/if}</p>
				<div class="flex flex-wrap gap-1">
					{#if cards.length > limit}<Button variant="ghost" size="xs" ariaExpanded={all} onclick={() => { all = !all; }}>{all ? t('summary.less') : t('summary.all', { count: cards.length })}</Button>{/if}
					{#if finished}<Button variant="ghost" size="xs" onclick={clearFinished}>{t('summary.clear')}</Button>{/if}
				</div>
			</div>
		{/if}
		{#each visible as card (card.key)}
			<div out:fadeMotion animate:reflow>
				{#if card.kind === 'resource'}
					<ResourceOperationCard entry={card.entry} {now} folded={isFolded(card.key)} ontoggle={() => toggle(card.key)} />
				{:else if card.kind === 'gpu'}
					<GpuOperationCard entry={card.entry} {now} folded={isFolded(card.key)} ontoggle={() => toggle(card.key)} />
				{:else if card.kind === 'k3s'}
					<K3sOperationCard entry={card.entry} folded={isFolded(card.key)} ontoggle={() => toggle(card.key)} />
				{:else}
					<UploadCard jobs={card.jobs} folded={isFolded(card.key)} ontoggle={() => toggle(card.key)} />
				{/if}
			</div>
		{/each}
	</section>
{/if}
<!-- Outside of the dock, which hides while a dialog is open. -->
{#each k3s.filter((entry) => entry.progress.visible) as entry (entry.id)}
	<K3sProgressModal controller={entry.progress} activeSteps={entry.progress.mode === 'delete' ? K3S_DELETE_STEPS : K3S_CREATE_STEPS}
		onClose={() => { entry.progress.visible = false; }}
		onViewCluster={(id) => { entry.progress.visible = false; void goto(`/dashboard/drover/${encodeURIComponent(id)}`); }} />
{/each}

<style>
	/* The cards must not cover the buttons of a wizard or, where there is no room beside it, of a dialog.
	   `placeDock` decides the rest; these rules already apply in the frame in which the dialog opens. */
	:global(body:has([data-tour='wizard-nav'])) .operations { display: none; }
	@media (max-width: 1279px) {
		:global(body:has([role='dialog'][aria-modal='true'])) .operations { display: none; }
	}
	:global(#main-content)::after { content: ''; display: block; height: var(--operation-dock-space, 0px); }
</style>

<script lang="ts">
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/physical-ports';
	import { evidenceErrors } from './labels';
	import { ApiError } from '$lib/api/client';
	import { getPhysicalPath, type PathSubject } from '$lib/api/physicalPaths';
	import type { PhysicalPath } from '$lib/types/physicalPath';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import PhysicalPathView from './PhysicalPathView.svelte';
	import PortLegend from './PortLegend.svelte';

	interface Props { kind: PathSubject; id: string }
	let { kind, id }: Props = $props();

	// Physical infrastructure (hosts, switches, ports, cabling) is system-admin only. Tenants never
	// issue this request; the backend also rejects it (403) with no upstream reads.
	const admin = $derived($auth.isSystemAdmin === true && Boolean($auth.token));
	let path = $state<PhysicalPath | null>(null);
	let error = $state<string | null>(null);
	let loading = $state(false);
	let generation = 0;

	async function load() {
		const current = ++generation;
		loading = true;
		try {
			const next = await getPhysicalPath(kind, id, $auth.token ?? undefined, $auth.projectId ?? undefined);
			if (current !== generation) return;
			if (!next || !Array.isArray(next.vnics) || !Array.isArray(next.hosts) || !Array.isArray(next.cables) || !Array.isArray(next.switches) || !Array.isArray(next.errors)) throw new Error('malformed physical path');
			path = next;
			error = null;
		} catch (cause) {
			if (current !== generation) return;
			error = cause instanceof ApiError && cause.status === 404 ? t('section.notFound') : t('section.loadFailed');
		} finally {
			if (current === generation) loading = false;
		}
	}

	// Collapsed by default: detail pages poll, and the path is only read when an admin opens it.
	// The choice is remembered so operators who always want it see it loaded on the next page.
	const STORAGE_KEY = 'afterglow.physicalPaths.open';
	let open = $state(typeof localStorage !== 'undefined' && localStorage.getItem(STORAGE_KEY) === '1');
	function toggle() {
		open = !open;
		try { localStorage.setItem(STORAGE_KEY, open ? '1' : '0'); } catch { /* storage unavailable */ }
	}

	$effect(() => {
		void kind; void id;
		if (!admin || !open) { path = null; error = null; generation++; loading = false; return; }
		untrack(load);
	});
</script>

{#if admin}
	<section class="physical-section" aria-labelledby="physical-path-title-{kind}">
		<header class="flex flex-wrap items-start justify-between gap-2">
			<div class="min-w-0">
				<h2 id="physical-path-title-{kind}" class="text-base font-semibold">{t('section.title')}</h2>
				<p class="text-xs text-ink-2">{t('section.adminOnly')} {t('section.help')}</p>
			</div>
			<div class="flex gap-2">
				{#if open}<Button variant="ghost" size="sm" onclick={load} ariaBusy={loading} disabled={loading}>{t('section.refresh')}</Button>{/if}
				<Button variant="secondary" size="sm" onclick={toggle} ariaExpanded={open}>{open ? t('section.hide') : t('section.show')}</Button>
			</div>
		</header>
		{#if open}
		<div id="physical-path-body-{kind}" class="grid gap-3 min-w-0">
		<PortLegend />
		{#if loading && !path}
			<LoadingState variant="surface" label={t('section.loading')} />
		{:else if error}
			<Alert tone="danger">{error}</Alert>
		{:else if path}
			{#if !path.observer_enabled}<Alert tone="info">{t('section.observerOff')}</Alert>{/if}
			{#if path.errors.length}<Alert tone="warning">{t('section.partial', { errors: evidenceErrors(path.errors) })}</Alert>{/if}
			{#if path.vnics_truncated}<Alert tone="info">{t('section.truncated', { count: String(path.vnics.length) })}</Alert>{/if}
			{#if path.vnics.length === 0}
				<p class="text-sm text-ink-2">{t('section.empty')}</p>
			{:else}
				<PhysicalPathView {path} />
			{/if}
		{/if}
		</div>
		{/if}
	</section>
{/if}

<style>
	.physical-section { display: grid; gap: 0.75rem; margin-top: 1.25rem; padding: 1rem; border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-surface-base); min-width: 0; }
</style>

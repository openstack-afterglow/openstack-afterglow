<script lang="ts">
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { auth } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { t } from '$lib/i18n/ns/instance-traffic';
	import InstanceTraffic from '$lib/components/network-traffic/InstanceTraffic.svelte';
	import { Alert, Button, Card, EmptyState, LoadingState, PageHeader, PageShell } from '$lib/components/ui';
	import type { TrafficReports, TrafficSection, TrafficTargets } from '$lib/types/networkTraffic';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import { fullTime } from '$lib/utils/networkTraffic';

	interface Access { at: string; username: string; scope: string | null; reason: string | null }

	const base = '/api/v1/network-traffic';
	const owner = $derived(sessionScopeKey($auth));
	const signedIn = $derived(!!$auth.token && !!$auth.projectId);
	let targets = $state<TrafficTargets | null>(null);
	let failure = $state<unknown>(null);
	let loadedFor = $state('');
	let log = $state<Access[] | null>(null);
	let logFailed = $state(false);

	const get = <T,>(path: string) => api.get<T>(base + path, $auth.token ?? undefined, $auth.projectId ?? undefined);
	const read = <K extends TrafficSection>(section: K, query: string) => get<TrafficReports[K]>(`/report/${section}?${query}`);

	async function loadTargets(who: string) {
		failure = null;
		try {
			const value = await get<TrafficTargets>('/targets');
			if (who !== owner) return;
			targets = value;
			loadedFor = who;
		} catch (error) {
			if (who === owner) failure = error;
		}
	}
	async function loadLog(who: string) {
		logFailed = false;
		try {
			const { items } = await get<{ items: Access[] }>('/access-log');
			if (who === owner) log = items;
		} catch {
			if (who === owner) logFailed = true;
		}
	}
	$effect(() => {
		const who = owner;
		if (!signedIn) return;
		untrack(() => {
			targets = null;
			log = null;
			void loadTargets(who);
			void loadLog(who);
		});
	});

	// Opened from an instance or a network. An ID this project cannot see is not asked for.
	const wanted = (list: { id: string }[], name: string) => {
		const id = page.url.searchParams.get(name) ?? '';
		return list.some(one => one.id === id) ? id : '';
	};
	const missing = $derived(targets && ((page.url.searchParams.get('instance') && !wanted(targets.instances, 'instance'))
		|| (page.url.searchParams.get('network') && !wanted(targets.networks, 'network'))));
	const code = $derived(failure instanceof ApiError ? failure.message : '');
</script>

<svelte:head><title>{t('title')}</title></svelte:head>

<PageShell wide>
	<PageHeader breadcrumb={t('breadcrumb')} title={t('title')} subtitle={t('description')}>
		{#snippet actions()}{#if targets?.instances.length}<TutorialStartButton tour="instance-traffic" compactOnMobile />{/if}{/snippet}
	</PageHeader>
	{#if failure}
		{#if code.includes('network_traffic_disabled')}
			<Card><EmptyState headline={t('page.disabled')} /></Card>
		{:else if code.includes('network_traffic_admin_view_required')}
			<Alert tone="info">{t('page.adminRequired')}{#snippet actions()}<Button size="sm" href="/admin/monitoring/instance-traffic">{t('page.adminLink')}</Button>{/snippet}</Alert>
		{:else if code.includes('network_traffic_member_required')}
			<Card><EmptyState headline={t('page.memberRequired')} /></Card>
		{:else}
			<Alert tone="danger">{t('state.failed')}{#snippet actions()}<Button size="sm" variant="secondary" onclick={() => loadTargets(owner)}>{t('action.retry')}</Button>{/snippet}</Alert>
		{/if}
	{:else if !targets || loadedFor !== owner}
		<LoadingState variant="surface" label={t('title')} />
	{:else}
		{#if missing}<Alert tone="warning" class="mb-3">{t('page.targetMissing')}</Alert>{/if}
		{#if targets.withheld_instances}<Alert tone="info" class="mb-3">{t('page.withheld', { count: targets.withheld_instances })}</Alert>{/if}
		{#if targets.instances.length}
			{#key owner}
				<InstanceTraffic {owner} {targets} {read} instanceId={wanted(targets.instances, 'instance')} networkId={wanted(targets.networks, 'network')} />
			{/key}
		{:else}
			<Card><EmptyState headline={t('page.noInstances')} /></Card>
		{/if}
	{/if}
	{#if !code.includes('network_traffic_disabled')}
		<details class="log">
			<summary>{t('log.title')}{#if log?.length} ({log.length}){/if}</summary>
			<p>{t('log.hint')}</p>
			{#if logFailed}<p role="alert">{t('log.unavailable')}</p>
			{:else if log && !log.length}<p>{t('log.empty')}</p>
			{:else if log}<ul>{#each log as entry (entry.at + entry.username)}<li><time datetime={entry.at}>{fullTime(Date.parse(entry.at) / 1000)}</time> <b>{entry.username}</b> {entry.reason ?? ''}</li>{/each}</ul>{/if}
		</details>
	{/if}
</PageShell>

<style>
	.log { margin-top: 0.75rem; font-size: var(--type-support); color: var(--color-ink-2); }
	.log summary { width: fit-content; cursor: pointer; border-radius: var(--radius-md); color: var(--color-ink-1); }
	.log summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.log p, .log ul { margin: 0.375rem 0 0; }
	.log ul { padding: 0; list-style: none; }
	.log li { padding-block: 0.25rem; overflow-wrap: anywhere; }
	.log b { margin-inline: 0.375rem; color: var(--color-ink-0); }
</style>

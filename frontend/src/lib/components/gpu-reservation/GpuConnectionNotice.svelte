<script lang="ts">
	import { tick } from 'svelte';
	import { Alert, Button } from '$lib/components/ui';
	import { api } from '$lib/api/client';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, authReady } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';

	type Access = { user: string; host: string; command: string };
	type Item = { reservation_id: string; ends_at: string; gpu_profile: string; access: Access | null; vpn_required: boolean };
	type Ready = Item & { access: Access };
	let rows = $state<Ready[]>([]);
	let hidden = $state<string[]>([]);
	let open = $state(false);
	let title = $state<HTMLElement>();
	let copyStatus = $state('');
	const titleId = $props.id();
	const format = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const pending = $derived(rows.filter((row) => !hidden.includes(row.reservation_id)));
	const storageKey = $derived('afterglow:gpu-connect:' + JSON.stringify([$auth.sessionId, $auth.userId]));

	$effect(() => {
		const { token, projectId, userId } = $auth;
		const owner = sessionScopeKey($auth);
		const key = storageKey;
		rows = [];
		open = false;
		copyStatus = '';
		hidden = [];
		try { hidden = JSON.parse(sessionStorage.getItem(key) ?? '[]'); } catch { /* storage can be unavailable */ }
		if (!$authReady || !token || !userId) return;
		let alive = true;
		let request = 0;
		async function refresh() {
			const id = ++request;
			rows = rows.filter((row) => Date.parse(row.ends_at) > Date.now());
			if (document.visibilityState !== 'visible') return;
			try {
				const value = await api.get<{ items: Item[] }>('/api/v1/gpu-reservations/mine', token!, projectId ?? undefined, { refresh: true });
				if (alive && id === request && owner === sessionScopeKey($auth)) {
					rows = value.items.filter((row): row is Ready => !!row.access?.user && !!row.access.host && !!row.access.command && Date.parse(row.ends_at) > Date.now());
				}
			} catch {
				if (alive && id === request) rows = [];
			}
		}
		void Promise.resolve().then(refresh);
		const timer = setInterval(() => void refresh(), 15_000);
		document.addEventListener('visibilitychange', refresh);
		return () => {
			alive = false;
			clearInterval(timer);
			document.removeEventListener('visibilitychange', refresh);
		};
	});

	async function reveal() {
		open = true;
		await tick();
		title?.focus();
	}

	async function later() {
		hidden = [...new Set([...hidden, ...pending.map((row) => row.reservation_id)])];
		try { sessionStorage.setItem(storageKey, JSON.stringify(hidden)); } catch { /* keep in memory */ }
		await tick();
		document.getElementById(`${titleId}-open`)?.focus();
	}

	async function copy(value: string) {
		copyStatus = '';
		try {
			await navigator.clipboard.writeText(value);
			copyStatus = t('access.copied');
		} catch { copyStatus = t('access.copyFailed'); }
	}
</script>

{#if rows.length}
	<section aria-labelledby={titleId} class="min-w-0 space-y-3">
		<h2 id={titleId} bind:this={title} tabindex="-1" class="sr-only">{t('access.title')}</h2>
		{#if open}
			<ul class="space-y-3">
				{#each rows as row (row.reservation_id)}
					<li class="min-w-0 rounded-lg border border-line bg-surface-base p-4">
						<h3 class="font-semibold [overflow-wrap:anywhere]">{row.gpu_profile || row.access.host}</h3>
						<p class="text-sm text-ink-2">{t('access.until', { time: format.format(new Date(row.ends_at)) })}</p>
						<dl class="my-2 space-y-2">
							{@render field(t('access.account'), row.access.user, t('access.copyAccount'))}
							{@render field('IP', row.access.host, t('notice.copyIp'))}
							{@render field(t('access.command'), row.access.command, t('access.copy'))}
						</dl>
						{#if row.vpn_required}<Alert tone="info">{to('vpn.thisBooking')}</Alert>{/if}
					</li>
				{/each}
			</ul>
			<p role="status" class="text-sm text-ink-2">{copyStatus}</p>
			<Button variant="secondary" onclick={async () => { open = false; await tick(); document.getElementById(`${titleId}-open`)?.focus(); }}>{t('access.close')}</Button>
		{:else if pending.length}
			<Alert tone="info">
				<span>{t('notice.ready', { count: pending.length })}</span>
				{#snippet actions()}
					<Button id={`${titleId}-open`} size="sm" onclick={reveal}>{t('notice.connect')}</Button>
					<Button variant="secondary" size="sm" onclick={later}>{t('notice.later')}</Button>
				{/snippet}
			</Alert>
		{:else}
			<Button id={`${titleId}-open`} variant="secondary" onclick={reveal}>{t('access.title')}</Button>
		{/if}
	</section>
{/if}

{#snippet field(label: string, value: string, copyLabel: string)}
	<div class="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3">
		<dt class="col-span-2 text-sm text-ink-2">{label}</dt>
		<dd><code class="select-all break-all text-sm">{value}</code></dd>
		<dd><Button variant="secondary" size="sm" onclick={() => copy(value)}>{copyLabel}</Button></dd>
	</div>
{/snippet}

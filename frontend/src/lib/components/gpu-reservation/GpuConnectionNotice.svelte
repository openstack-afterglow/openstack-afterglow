<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as to } from '$lib/i18n/ns/gpu-operations';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { useBookingNotices, type BookingNotice } from '$lib/stores/bookingNotices';
	import { auth } from '$lib/stores/auth';
	import { copyText } from '$lib/utils/clipboard';
	import { sshPort } from '$lib/utils/gpuReservationWindow';

	type Ready = BookingNotice & { access: NonNullable<BookingNotice['access']> };
	const { current, reload } = useBookingNotices();
	let hidden = $state<string[]>([]);
	let open = $state(false);
	let title = $state<HTMLElement>();
	let section = $state<HTMLElement>();
	let copyStatus = $state('');
	const titleId = $props.id();
	const format = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const rows = $derived($current.filter((row): row is Ready => !!row.access?.user && !!row.access.host && !!row.access.command));
	const pending = $derived(rows.filter((row) => !hidden.includes(row.reservation_id)));
	const storageKey = $derived('afterglow:gpu-connect:' + JSON.stringify([$auth.sessionId, $auth.userId]));

	onMount(() => void reload());

	$effect(() => {
		const key = storageKey;
		untrack(() => {
			open = false;
			copyStatus = '';
			hidden = [];
			try { hidden = JSON.parse(sessionStorage.getItem(key) ?? '[]'); } catch { /* storage can be unavailable */ }
		});
	});

	async function reveal() {
		open = true;
		await tick();
		title?.focus();
	}

	// The first button of the section is the way back in: Connect, or Connection details.
	async function focusEntry() {
		await tick();
		section?.querySelector('button')?.focus();
	}

	async function close() {
		open = false;
		await focusEntry();
	}

	async function later() {
		hidden = [...new Set([...hidden, ...pending.map((row) => row.reservation_id)])];
		try { sessionStorage.setItem(storageKey, JSON.stringify(hidden)); } catch { /* keep in memory */ }
		await focusEntry();
	}

	async function copy(value: string) {
		copyStatus = '';
		copyStatus = (await copyText(value)) ? t('access.copied') : t('access.copyFailed');
	}
</script>

{#if rows.length}
	<section bind:this={section} aria-labelledby={titleId} class="min-w-0 space-y-3">
		<h2 id={titleId} bind:this={title} tabindex="-1" class="sr-only">{t('access.title')}</h2>
		{#if open}
			<ul class="space-y-3">
				{#each rows as row (row.reservation_id)}
					<li class="min-w-0 rounded-lg border border-line bg-surface-base p-4">
						<h3 class="font-semibold [overflow-wrap:anywhere]">{[row.instance_name, row.gpu_profile && (row.gpu_count > 0 ? `${row.gpu_profile} ×${row.gpu_count}` : row.gpu_profile)].filter(Boolean).join(' · ') || row.access.host}</h3>
						<p class="text-sm text-ink-2">{t('access.until', { time: format.format(new Date(row.ends_at)) })}</p>
						<dl class="my-2 space-y-2">
							{@render field(t('access.command'), row.access.command, t('access.copy'))}
							{@render field(t('access.account'), row.access.user, t('access.copyAccount'))}
							{@render field('IP', row.access.host, t('notice.copyIp'))}
							{@render field(t('access.port'), sshPort(row.access.command))}
						</dl>
						{#if row.vpn_required}<Alert tone="info">{to('vpn.thisBooking')}</Alert>{/if}
					</li>
				{/each}
			</ul>
			<p role="status" class="text-sm text-ink-2">{copyStatus}</p>
			<Button variant="secondary" onclick={close}>{t('access.close')}</Button>
		{:else if pending.length}
			<Alert tone="info">
				<span>{t('notice.ready', { count: pending.length })}</span>
				{#snippet actions()}
					<Button size="sm" onclick={reveal}>{t('notice.connect')}</Button>
					<Button variant="secondary" size="sm" onclick={later}>{t('notice.later')}</Button>
				{/snippet}
			</Alert>
		{:else}
			<Button variant="secondary" onclick={reveal}>{t('access.title')}</Button>
		{/if}
	</section>
{/if}

{#snippet field(label: string, value: string, copyLabel?: string)}
	<div class="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3">
		<dt class="col-span-2 text-sm text-ink-2">{label}</dt>
		<dd><code class="select-all break-all text-sm">{value}</code></dd>
		{#if copyLabel}<dd><Button variant="secondary" size="sm" onclick={() => copy(value)}>{copyLabel}</Button></dd>{/if}
	</div>
{/snippet}

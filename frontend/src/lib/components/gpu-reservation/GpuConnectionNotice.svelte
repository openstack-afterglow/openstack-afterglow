<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import NoticeToasts from '$lib/components/ui/NoticeToasts.svelte';
	import { noticeHidden } from '$lib/utils/noticeDismissals.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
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
	let open = $state(false);
	let title = $state<HTMLElement>();
	let entry = $state<HTMLElement>();
	let copyStatus = $state('');
	const titleId = $props.id();
	const format = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const rows = $derived($current.filter((row): row is Ready => !!row.access?.user && !!row.access.host && !!row.access.command));
	const pending = $derived(rows.filter((row) => !noticeHidden($auth, 'gpu-connect', `connect:${row.reservation_id}`)));
	onMount(() => void reload());

	$effect(() => {
		void $auth.sessionId;
		void $auth.userId;
		untrack(() => {
			open = false;
			copyStatus = '';
		});
	});

	async function reveal() {
		open = true;
		await tick();
		title?.focus();
	}

	// The way back in after the notice is closed.
	async function focusEntry() {
		await tick();
		entry?.querySelector('button')?.focus();
	}

	async function close() {
		open = false;
		await focusEntry();
	}

	async function copy(value: string) {
		copyStatus = '';
		copyStatus = (await copyText(value)) ? t('access.copied') : t('access.copyFailed');
	}
</script>

{#if rows.length}
	<span bind:this={entry} class="contents">
		<Button variant="secondary" size="sm" onclick={reveal}>{t('access.title')}</Button>
	</span>
	<NoticeToasts
		notices={pending.length ? [{
			kind: 'gpu-connect',
			keys: pending.map((row) => `connect:${row.reservation_id}`),
			tone: 'info',
			lines: [t('notice.ready', { count: pending.length })],
			actions: [{ label: t('notice.connect'), onclick: () => void reveal() }],
		}] : []}
		ondismiss={() => void focusEntry()}
	/>
	{#if open}
		<Modal open={true} onClose={close} labelledBy={titleId}>
			<div class="max-h-[85dvh] w-[min(36rem,calc(100vw_-_2rem))] space-y-3 overflow-y-auto rounded-lg border border-line bg-surface-raised p-4">
				<h2 id={titleId} bind:this={title} tabindex="-1" class="text-lg font-semibold text-ink-0">{t('access.title')}</h2>
				<ul class="space-y-3">
					{#each rows as row (row.reservation_id)}
						<li class="min-w-0 rounded-lg border border-line bg-surface-base p-4">
							<h3 class="font-semibold [overflow-wrap:anywhere]">{[row.instance_name, row.gpu_profile && (row.gpu_count > 0 ? `${row.gpu_profile} ×${row.gpu_count}` : row.gpu_profile)].filter(Boolean).join(' · ') || row.access.host}</h3>
							<p class="text-sm text-ink-2">{t('access.until', { time: format.format(new Date(row.login_window?.ends_at ?? row.ends_at)) })}</p>
							{#if row.login_window?.phase === 'post' && row.login_window.ends_at}
								<p class="text-sm text-ink-2">{t('loginWindow.after', { time: format.format(new Date(row.login_window.ends_at)) })}</p>
							{:else if row.login_window?.phase === 'pre'}
								<p class="text-sm text-ink-2">{t('loginWindow.reconnect', { start: format.format(new Date(row.starts_at)), end: format.format(new Date(row.ends_at)) })}</p>
							{/if}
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
			</div>
		</Modal>
	{/if}
{/if}

{#snippet field(label: string, value: string, copyLabel?: string)}
	<div class="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3">
		<dt class="col-span-2 text-sm text-ink-2">{label}</dt>
		<dd><code class="select-all break-all text-sm">{value}</code></dd>
		{#if copyLabel}<dd><Button variant="secondary" size="sm" onclick={() => copy(value)}>{copyLabel}</Button></dd>{/if}
	</div>
{/snippet}

<script lang="ts">
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { copyText } from '$lib/utils/clipboard';
	import { sshPort } from '$lib/utils/gpuReservationWindow';
	import type { BookingNotice } from '$lib/stores/bookingNotices';

	let { booking, ondismiss }: { booking: BookingNotice; ondismiss: () => void } = $props();
	let copied = $state<{ command: string; ok: boolean } | null>(null);
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	const number = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 3 }));
	const parts = $derived([
		booking.gpu_count > 0 && t('notice.gpu', { count: number.format(booking.gpu_count), profile: booking.gpu_profile }),
		booking.compute && t('timeline.vcpu', { count: number.format(booking.compute.vcpus) }),
		booking.compute && t('timeline.ramGiB', { value: number.format(booking.compute.ram_mb / 1024) }),
	].filter(Boolean));
	const summary = $derived([booking.instance_name, ...parts].filter(Boolean).join(' · '));
	const start = $derived(date.format(new Date(booking.starts_at)));

	async function copy(command: string) {
		copied = null;
		copied = { command, ok: await copyText(command) };
	}
</script>

<li class="flex min-w-0 flex-col gap-2 py-3 first:pt-0 last:pb-0">
	<p class="text-sm font-semibold text-ink-0">{summary || t('notice.specUnavailable')}</p>
	<dl class="flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink-2">
		<div class="flex flex-wrap gap-x-1.5"><dt class="font-medium">{t('reserve.start')}</dt><dd><time datetime={booking.starts_at}>{start}</time></dd></div>
		<div class="flex flex-wrap gap-x-1.5"><dt class="font-medium">{t('reserve.end')}</dt><dd><time datetime={booking.ends_at}>{date.format(new Date(booking.ends_at))}</time></dd></div>
	</dl>
	{#if booking.login_window?.phase === 'post' && booking.login_window.ends_at}
		<p class="text-sm text-ink-2">{t('loginWindow.after', { time: date.format(new Date(booking.login_window.ends_at)) })}</p>
	{/if}
	{#if booking.ssh_command}
		{#if booking.vpn_required}<p class="text-sm text-ink-2">{t('notice.vpn')}</p>{/if}
		<code class="rounded-md bg-surface-sunken px-2 py-1.5 text-sm break-all text-ink-1" dir="ltr">{booking.ssh_command}</code>
		{#if booking.access}
			<dl class="flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink-2">
				<div class="flex flex-wrap gap-x-1.5"><dt class="font-medium">{t('access.account')}</dt><dd><code class="select-all break-all text-ink-1">{booking.access.user}</code></dd></div>
				<div class="flex flex-wrap gap-x-1.5"><dt class="font-medium">IP</dt><dd><code class="select-all break-all text-ink-1">{booking.access.host}</code></dd></div>
				<div class="flex flex-wrap gap-x-1.5"><dt class="font-medium">{t('access.port')}</dt><dd><code class="select-all text-ink-1">{sshPort(booking.ssh_command)}</code></dd></div>
			</dl>
		{/if}
	{:else}
		<p class="text-sm text-ink-2">{t('notice.pending')}</p>
	{/if}
	<div class="flex flex-wrap items-center gap-2">
		{#if booking.ssh_command}
			<Button size="sm" variant="secondary" ariaLabel={`${t('access.copy')} — ${start}`} onclick={() => { if (booking.ssh_command) void copy(booking.ssh_command); }}>{t('access.copy')}</Button>
		{/if}
		<Button size="sm" variant="subtle" ariaLabel={`${t('notice.dismiss')} — ${start}`} onclick={ondismiss}>{t('notice.dismiss')}</Button>
		{#if booking.ssh_command}
			<span role="status" class="text-sm text-ink-2">{copied && copied.command === booking.ssh_command ? t(copied.ok ? 'access.copied' : 'access.copyFailed') : ''}</span>
		{/if}
	</div>
</li>

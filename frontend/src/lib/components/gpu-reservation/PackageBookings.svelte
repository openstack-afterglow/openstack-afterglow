<script lang="ts">
	import { Alert, Pill } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-packages';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { PackageBooking } from '$lib/utils/gpuPackages';
	import { reservationStatusLabel } from '$lib/utils/residentStatus';

	let { bookings, agreed, disabled = false, onagree }: {
		bookings: PackageBooking[];
		agreed: boolean;
		disabled?: boolean;
		onagree: (agreed: boolean) => void;
	} = $props();
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
</script>

{#if bookings.length}
	<Alert tone="danger" title={t('bookings.title', { count: bookings.length })}>
		<ul class="space-y-2" role="list">
			{#each bookings as row (row.id)}
				<li class="min-w-0">
					<span class="break-words font-medium">{row.user ?? '—'}</span>
					<Pill tone={row.status === 'active' ? 'success' : 'neutral'}>{reservationStatusLabel(row.status)}</Pill>
					<span class="block text-sm"><time datetime={row.starts_at}>{date.format(new Date(row.starts_at))}</time> – <time datetime={row.ends_at}>{date.format(new Date(row.ends_at))}</time></span>
				</li>
			{/each}
		</ul>
		<label class="mt-3 flex min-h-11 items-start gap-2 text-sm">
			<input type="checkbox" class="mt-1 shrink-0" checked={agreed} {disabled} onchange={(event) => onagree(event.currentTarget.checked)} />
			{t('bookings.agree')}
		</label>
	</Alert>
{:else}
	<p class="text-sm text-ink-2">{t('bookings.none')}</p>
{/if}

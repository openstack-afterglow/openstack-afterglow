<script lang="ts">
	import { api } from '$lib/api/client';
	import { Alert, Button, Pill } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import {
		REQUESTS_PATH, callErrorText, packageRequestErrorText, requestStateText, requestStateTone, type PackageRequestRow,
	} from '$lib/utils/gpuPackageRequests';

	/** The person's own requests for one instance. */
	let { requests, token, projectId, onchanged }: {
		requests: PackageRequestRow[];
		token: string;
		projectId: string;
		onchanged: () => void;
	} = $props();
	const id = $props.id();
	let busy = $state('');
	let error = $state('');
	const time = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));

	async function cancel(row: PackageRequestRow): Promise<void> {
		if (busy || !await confirmDialog(t('request.cancelConfirm', { names: row.packages.join(', ') }), { confirmLabel: t('request.cancel') })) return;
		busy = row.id;
		error = '';
		try {
			await api.post(`${REQUESTS_PATH}/${encodeURIComponent(row.id)}/cancel`, {}, token, projectId);
		} catch (caught) {
			error = callErrorText(caught);
		} finally {
			busy = '';
			onchanged();
		}
	}
</script>

{#if requests.length}
	<section class="min-w-0" aria-labelledby={id}>
		<h3 {id} class="font-medium text-ink-0">{t('request.mine')}</h3>
		{#if error}<Alert flat tone="danger" class="mt-2">{error}</Alert>{/if}
		<ul class="mt-1 divide-y divide-line" role="list">
			{#each requests as row (row.id)}
				<li class="flex min-w-0 flex-wrap items-start justify-between gap-2 py-3 text-sm">
					<div class="min-w-0 space-y-1">
						<div class="flex flex-wrap items-center gap-2">
							<code class="min-w-0 break-all font-mono text-ink-0">{row.packages.join(', ')}</code>
							<Pill tone={requestStateTone(row.state)}>{requestStateText(row.state)}</Pill>
						</div>
						{#if row.repository}<p class="break-all text-ink-2">{t('request.repository', { address: row.repository.address })}</p>{/if}
						{#if row.approved_packages && row.approved_packages.length < row.packages.length}<p class="break-words text-ink-1">{t('request.part', { names: row.approved_packages.join(', ') })}</p>{/if}
						{#if row.decision_note}<p class="whitespace-pre-wrap break-words text-ink-1">{t('request.answer', { note: row.decision_note })}</p>{/if}
						{#if row.error_code}<p class="break-words text-state-danger-text">{packageRequestErrorText(row.error_code)}</p>{/if}
						<p class="text-ink-2"><time datetime={row.updated_at}>{time.format(new Date(row.updated_at))}</time></p>
					</div>
					{#if row.can_cancel}
						<Button size="sm" variant="danger-outline" disabled={Boolean(busy)} ariaLabel={`${t('request.cancel')}: ${row.packages.join(', ')}`} onclick={() => void cancel(row)}>{t('request.cancel')}</Button>
					{/if}
				</li>
			{/each}
		</ul>
	</section>
{/if}

<script lang="ts">
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import type { ResidentManagement } from '$lib/types/gpuReservation';

	let { management, account, publicKey }: {
		management: ResidentManagement;
		account: string;
		publicKey: string;
	} = $props();
	let feedback = $state<{ field: 'account' | 'publicKey'; copied: boolean } | null>(null);

	async function copy(field: 'account' | 'publicKey', value: string): Promise<void> {
		let copied = false;
		try {
			await navigator.clipboard.writeText(value);
			copied = true;
		} catch {
			// The displayed value stays selectable when clipboard access is denied.
		}
		feedback = { field, copied };
	}
</script>

<div class="min-w-0 space-y-2 border-y border-line py-3">
	<p class="text-sm text-ink-2">{management === 'linked' ? t('management.linkedHelp', { account }) : t('management.managedHelp', { account })}</p>
	<dl class="space-y-2">
		{@render copyValue('account', t('management.account'), t('management.copyAccount'), account)}
		{@render copyValue('publicKey', t('management.publicKey'), t('management.copyPublicKey'), publicKey)}
	</dl>
</div>

{#snippet copyValue(field: 'account' | 'publicKey', label: string, action: string, value: string)}
	<div class="min-w-0">
		<dt class="text-sm font-medium text-ink-0">{label}</dt>
		<dd class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<code class="min-w-0 break-all text-sm text-ink-2">{value}</code>
			<Button type="button" variant="secondary" size="sm" onclick={() => copy(field, value)}>{action}</Button>
		</dd>
		<p role="status" class="text-sm text-ink-2">
			{#if feedback?.field === field}{feedback.copied ? t('management.copied') : t('management.copyFailed')}{/if}
		</p>
	</div>
{/snippet}

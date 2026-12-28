<script lang="ts">
	import { tick } from 'svelte';
	import GpuQuotaRequests from '$lib/components/iam/GpuQuotaRequests.svelte';
	import ComputePoolPanel from '$lib/components/iam/ComputePoolPanel.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { t as tp } from '$lib/i18n/ns/compute-pools';

	let { onReviewed }: { onReviewed?: () => void } = $props();
	let domainId = $state('');
	async function open(id: string) {
		domainId = id;
		await tick();
		document.getElementById('gpu-request-domain-editor')?.focus();
	}
</script>

<GpuQuotaRequests adminMode onSelectDomain={open} {onReviewed} />
<Alert tone="info" class="my-4">{tp('legacyHelp')}<div class="mt-2"><Button variant="link" href={domainId ? `/admin/domains/${encodeURIComponent(domainId)}?tab=compute` : '/admin/domains'}>{tp('managePools')}</Button></div></Alert>
{#if domainId}<div id="gpu-request-domain-editor" tabindex="-1" class="mb-6 scroll-mt-4">{#key domainId}<ComputePoolPanel {domainId} adminMode />{/key}</div>{/if}

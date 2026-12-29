<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { domainsApi, type AdminDomain } from '$lib/api/domains';
	import GpuQuotaRequests from '$lib/components/iam/GpuQuotaRequests.svelte';
	import ComputePoolPanel from '$lib/components/iam/ComputePoolPanel.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { t as tp } from '$lib/i18n/ns/compute-pools';

	let { onReviewed }: { onReviewed?: () => void } = $props();
	let domainId = $state('');
	let domains = $state.raw<AdminDomain[]>([]);
	const canManageDomain = (id: string) => {
		const kind = domains.find(domain => domain.id === id)?.kind;
		return kind === 'organization' || kind === 'legacy';
	};
	onMount(() => {
		let live = true;
		void domainsApi.list({ token: $auth.token ?? undefined, projectId: $auth.projectId ?? undefined })
			.then(response => { if (live) domains = response.items; })
			.catch(() => { /* Domain actions remain unavailable without the directory; rejection still works. */ });
		return () => { live = false; };
	});
	async function open(id: string) {
		if (!canManageDomain(id)) return;
		domainId = id;
		await tick();
		document.getElementById('gpu-request-domain-editor')?.focus();
	}
</script>

<GpuQuotaRequests adminMode onSelectDomain={open} {canManageDomain} {onReviewed} />
<Alert tone="info" class="my-4">{tp('legacyHelp')}<div class="mt-2"><Button variant="link" href={domainId ? `/admin/domains/${encodeURIComponent(domainId)}?tab=compute` : '/admin/domains'}>{tp('managePools')}</Button></div></Alert>
{#if domainId}<div id="gpu-request-domain-editor" tabindex="-1" class="mb-6 scroll-mt-4">{#key domainId}<ComputePoolPanel {domainId} adminMode />{/key}</div>{/if}

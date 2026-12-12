<script lang="ts">
	import { t } from '$lib/i18n/ns/chat-settings';

	let { domainId, domainName }: { domainId?: string | null; domainName?: string | null } = $props();
</script>

<p class="mt-0.5 whitespace-normal break-words text-xs text-ink-2">
	{domainId ? t('apiKeys.createdDomain', { domain: domainName ?? domainId.slice(0, 8) }) : t('apiKeys.createdDomainUnknown')}
</p>

<script lang="ts">
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-packages';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { residentSettingsHref } from './residentDetailLink';

	let { residentId, flat = false }: { residentId: string; flat?: boolean } = $props();
</script>

<Alert {flat} tone="warning">
	{t('reboot.blocked')}
	{#snippet actions()}
		<Button variant="secondary" size="sm" href={residentSettingsHref(residentId)}>{tr('settings.title')}</Button>
	{/snippet}
</Alert>

<script lang="ts">
	import type { SecondFactorStatus } from '$lib/api/secondFactor';
	import { t } from '$lib/i18n/ns/domain-auth';
	import Alert from '$lib/components/ui/Alert.svelte';
	let { status }: { status: SecondFactorStatus } = $props();
</script>

<ul class="space-y-1 text-sm text-ink-1" role="list">
	<li>{t(`secondFactor.state.${status.state}`)}</li>
	{#if status.state === 'active'}
		<li>{t(status.enforced ? 'secondFactor.status.enforced' : 'secondFactor.status.notEnforced')}</li>
		<li>{t('secondFactor.status.remaining', { count: status.recovery_codes_remaining })}</li>
	{/if}
	{#if status.stray_credentials > 0}<li>{t('secondFactor.status.stray', { count: status.stray_credentials })}</li>{/if}
</ul>
{#if status.required}<p class="text-sm text-ink-2">{t('secondFactor.required')}</p>{/if}
{#if !status.ready}<Alert tone="warning">{t('secondFactor.error.notReady')}</Alert>{/if}
{#if status.operator_rules}<Alert tone="warning">{t('secondFactor.error.rules')}</Alert>{/if}

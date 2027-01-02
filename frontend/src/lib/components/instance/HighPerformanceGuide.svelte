<script lang="ts">
	import { separatedSpace } from '$lib/stores/separatedSpace';
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Field, TextInput } from '$lib/components/ui';
	import { t as nav } from '$lib/i18n/ns/nav';
	import { t } from '$lib/i18n/ns/vm-wizard';
	import { auth } from '$lib/stores/auth';
	import type { FlavorOption } from '$lib/types/flavor';
	import { HIGH_PERFORMANCE_RULE_PATH, systemSize, type HighPerformanceRule } from '$lib/utils/highPerformance';

	/**
	 * Why a size has to be booked, where, and what to do when a booking does not fit. The server decides about the size
	 * (`high_performance`, `reservation_required`); this only shows it.
	 */
	let { flavor, onreserve, reason = $bindable(''), exception = false, resize = false }: {
		flavor: Pick<FlavorOption, 'vcpus' | 'ram' | 'reservation_required'>;
		/** Leads to the reservation page. Left out where a booking for this project cannot be made. */
		onreserve?: () => void;
		reason?: string;
		/** A system administrator may go on with a reason. */
		exception?: boolean;
		resize?: boolean;
	} = $props();

	let rule = $state<HighPerformanceRule | null>(null);
	let root = $state<HTMLElement | null>(null);
	const required = $derived(Boolean(flavor.reservation_required));
	const title = $derived(t(required ? (resize ? 'hpc.resize' : 'hpc.required') : 'hpc.recommended'));

	onMount(() => {
		if ($separatedSpace) return;
		const { token, projectId } = $auth;
		let current = true;
		void api.get<HighPerformanceRule>(HIGH_PERFORMANCE_RULE_PATH, token ?? undefined, projectId ?? undefined)
			.then((value) => { if (current) rule = value; }, () => undefined);
		root?.scrollIntoView?.({ block: 'nearest' });
		return () => { current = false; };
	});
</script>

{#snippet actions()}
	{#if onreserve && !$separatedSpace}<Button variant={required ? 'primary' : 'secondary'} size="sm" onclick={onreserve}>{t('hpc.reserve')}</Button>{/if}
{/snippet}

<div bind:this={root} data-testid="high-performance-guide">
	<Alert tone={required ? 'warning' : 'info'} {title} {actions}>
		<div class="space-y-1.5">
			{#if rule}
				<p>{t('hpc.rule', { size: systemSize(flavor.vcpus, flavor.ram), vcpus: rule.min_vcpus, ram: rule.over_ram_gib, hours: rule.max_hours })}</p>
				{#if rule.mode === 'resident'}<p>{t('hpc.resident')}</p>
				{:else if onreserve && !resize}<p>{t('hpc.onDemand')}</p>{/if}
				<p>{t('hpc.permanent', { vcpus: rule.min_vcpus, ram: rule.over_ram_gib })}</p>
			{/if}
			{#if $separatedSpace}<p>{nav('spaceUnavailable.body')}</p>
			{:else if !required}<p>{t('hpc.optional')}</p>{/if}
		</div>
		{#if required && exception}
			<div class="mt-3 max-w-xl">
				<Field label={t('hpc.reasonLabel')} for="high-performance-reason" help={t('hpc.reasonHelp')}>
					<TextInput id="high-performance-reason" bind:value={reason} maxlength={500} autocomplete="off" />
				</Field>
			</div>
		{/if}
	</Alert>
</div>

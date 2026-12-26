<script lang="ts">
	import { api } from '$lib/api/client';
	import { Alert, Button } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-protection';
	import type { ProtectionChoice, ProtectionCreation, ProtectionOptions } from '$lib/types/residentProtection';
	import { choiceBody } from '$lib/utils/residentProtection';
	import ResidentProtectionFields from './ResidentProtectionFields.svelte';

	/** The boot disk policy of an instance that is about to be created: on by default, sent only with consent. */
	let { value = $bindable({ ready: false }), enabled = $bindable(true), choice = $bindable(null), diskGb, token, projectId, disabled = false }: {
		value?: ProtectionCreation;
		/** What the person set. Bound, so that it survives when a wizard step is left and opened again. */
		enabled?: boolean;
		choice?: ProtectionChoice | null;
		diskGb?: number;
		token: string;
		projectId: string;
		disabled?: boolean;
	} = $props();
	let options = $state.raw<ProtectionOptions | null>(null);
	let failed = $state(false);
	let reload = $state(0);
	let ready = $state(false);

	$effect(() => {
		void reload;
		const controller = new AbortController();
		failed = false;
		api.get<ProtectionOptions>('/api/v1/gpu-reservations/resident-protection', token, projectId, { signal: controller.signal, refresh: true })
			.then(next => {
				if (controller.signal.aborted) return;
				choice ??= { snapshotDaily: next.defaults.snapshot_daily, backupWeekly: next.defaults.backup_weekly, consent: false };
				options = next;
			})
			.catch(() => { if (!controller.signal.aborted) failed = true; });
		return () => controller.abort();
	});
	$effect(() => {
		// Without readable settings the instance can still be created; the warning says that nothing is scheduled.
		if (failed || (options && !enabled)) value = { ready: true };
		else value = options && choice && ready ? { ready, body: { ...choiceBody(choice), force: choice.consent } } : { ready: false };
	});
</script>

<fieldset class="min-w-0 space-y-3" {disabled}>
	<legend class="mb-2 font-medium text-ink-0">{t('title')}</legend>
	{#if failed}
		<Alert flat tone="warning">
			{t('create.unavailable')}
			{#snippet actions()}<Button type="button" size="sm" variant="secondary" onclick={() => { reload += 1; }}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
		</Alert>
	{:else if !options || !choice}
		<LoadingState variant="inline" />
	{:else}
		<label class="inline-flex min-h-11 items-center gap-2 text-sm text-ink-0">
			<input type="checkbox" class="accent-accent" bind:checked={enabled} {disabled} />{t('create.enable')}
		</label>
		{#if enabled}
			<ResidentProtectionFields bind:choice bind:ready newDiskGb={diskGb} window={options.window} {token} {projectId} {disabled} />
			{#if !choice.consent}<p class="text-sm text-ink-2">{t('create.consentNeeded')}</p>{/if}
		{:else}
			<p class="text-sm text-ink-2">{t('create.disabled')}</p>
		{/if}
	{/if}
</fieldset>

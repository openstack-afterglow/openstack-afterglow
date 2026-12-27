<script lang="ts">
	import { Alert, Button, StepProgress } from '$lib/components/ui';
	import type { ProgressStepItem, StepProgressStatus } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { hostKeyName } from '$lib/stores/externalServer.svelte';
	import type { ServerSetupStore } from '$lib/stores/serverSetup.svelte';
	import type { ServerSetup } from '$lib/types/gpuReservation';
	import { packageErrorText } from '$lib/utils/gpuPackages';
	import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
	import { gpuLabel } from '$lib/utils/residentGpu';
	import CommandBlock from './CommandBlock.svelte';

	/** The command that a person runs on the server, and what happens after it. */
	let { setup, available, help, first, fullCommand = null }: {
		setup: ServerSetupStore;
		/** False when servers cannot reach this Afterglow by a public HTTPS address. */
		available: boolean;
		help: string;
		/** What is still missing before a command can be made. */
		first: string;
		/** The whole commands, for a server without a way to the internet. */
		fullCommand?: string | null;
	} = $props();
	const SUMMARY = "flex min-h-11 w-fit cursor-pointer items-center gap-2 text-sm font-medium text-accent before:content-['▸'] [[open]>&]:before:content-['▾']";
	const view = $derived(setup.setup);
	const active = $derived(view?.stages.find((stage) => stage.status === 'running' || stage.status === 'failed') ?? null);
	const status = $derived<StepProgressStatus>(view?.state === 'done' ? 'done' : view?.state === 'failed' ? 'failed' : 'running');
	/** The key that Afterglow used, or all of them while it has not looked yet. */
	const keys = $derived(view?.host_keys.filter((key) => !view.host_key_fingerprint || key.fingerprint === view.host_key_fingerprint) ?? []);

	function reason(code: string | null): string {
		if (!code) return '';
		if (code === 'gpu_resident_host_key_mismatch') return t('setup.foreignKey');
		return code.startsWith('gpu_resident_packages_') ? packageErrorText(code) : reservationErrorCodeText(code) ?? t('error.other');
	}

	function describe(stage: ServerSetup['stages'][number], current: ServerSetup): string | undefined {
		if (stage.status === 'skipped') return t('setup.skipped', { reason: reason(stage.error_code) });
		if (stage.status === 'failed') return reason(stage.error_code);
		if (stage.status !== 'done') return undefined;
		if (stage.name === 'check' && current.facts) return [current.facts.os, gpuLabel({ gpu_profile: '', gpu_count: current.facts.gpu_count, gpus: current.facts.gpus })].filter(Boolean).join(' · ');
		if (stage.name === 'packages' && current.packages) return t('setup.packages', { count: current.packages.pending, security: current.packages.security });
		return undefined;
	}
	const steps = $derived<ProgressStepItem[]>(view?.stages.map((stage) => ({ id: stage.name, label: t(`setup.stage.${stage.name}`), description: describe(stage, view) })) ?? []);
</script>

<div class="min-w-0 space-y-3">
	{#if available}
		<p class="text-sm text-ink-1">{help}</p>
		<ul class="list-disc space-y-1 ps-5 text-sm text-ink-2">
			<li>{t('setup.does')}</li>
			<li>{t('setup.doesNot')}</li>
		</ul>
		{#if !setup.locked}
			{#if setup.usable}
				<CommandBlock command={setup.command} label={t('setup.command')} />
				<p class="text-sm text-ink-2">{t('setup.remaining', { minutes: Math.max(1, Math.ceil(setup.secondsLeft / 60)) })}</p>
				<details>
					<summary class={SUMMARY}>{t('setup.read')}</summary>
					<CommandBlock command={setup.downloadCommand} label={t('setup.read')} />
				</details>
			{:else if setup.expired}
				<Alert tone="warning">{t('setup.expired')}</Alert>
			{:else if !setup.canCreate && !setup.working}
				<p class="text-sm text-ink-2">{first}</p>
			{/if}
			<Button type="button" variant={view ? 'secondary' : 'primary'} disabled={!setup.canCreate} ariaBusy={setup.working} onclick={() => void setup.create()}>{view ? t('setup.renew') : t('setup.create')}</Button>
		{/if}
		{#if setup.error}<div role="status"><Alert tone="danger">{setup.error}</Alert></div>{/if}
	{:else}
		<Alert tone="info">{t('setup.noAddress')}</Alert>
	{/if}

	{#if view && view.state !== 'expired' && view.state !== 'cancelled'}
		<div class="space-y-3 border-t border-line pt-4">
			<div role="status" aria-live="polite" class="space-y-3">
				{#if view.state === 'waiting'}
					<p class="text-sm text-ink-1">{view.fetched ? t('setup.fetched') : t('setup.waiting')}</p>
				{:else if view.state === 'failed'}
					<Alert tone="danger">
						<p>{reason(view.error_code)}</p>
						{#if view.error_code === 'gpu_external_setup_port' && view.ports.length}<p class="mt-1">{t('setup.ports', { ports: view.ports.join(', ') })}</p>{/if}
						<p class="mt-1">{t('setup.retry')}</p>
					</Alert>
				{:else if view.state === 'done'}
					<Alert tone="success">{view.kind === 'linked' ? t('linked.done') : t('setup.done')}</Alert>
				{/if}
			</div>
			{#if view.kind === 'external'}
				<StepProgress {steps} current={active?.name ?? null} {status} label={t('setup.progress')} />
			{/if}
			{#if view.state === 'done' && view.facts?.warnings.length}
				<Alert tone="warning"><ul class="list-disc space-y-1 ps-5">{#each view.facts.warnings as warning (warning)}<li>{t(`warning.${warning}`)}</li>{/each}</ul></Alert>
			{/if}
			{#if keys.length}
				<dl class="min-w-0 space-y-2 rounded-lg border border-line-2 p-3">
					{#each keys as key (key.fingerprint)}
						<div>
							<dt class="text-sm text-ink-2">{t('key.found', { type: hostKeyName(key.key_type) })}</dt>
							<dd class="mt-1 font-mono text-sm text-ink-0 [overflow-wrap:anywhere]">{key.fingerprint}</dd>
						</div>
					{/each}
				</dl>
				<p class="text-sm text-ink-2">{t('setup.fingerprint')}</p>
			{/if}
		</div>
	{/if}

	{#if fullCommand && !setup.locked}
		{#if available}
			<details>
				<summary class={SUMMARY}>{t('setup.full')}</summary>
				<div class="space-y-2">
					<p class="text-sm text-ink-2">{t('setup.fullHelp')}</p>
					<CommandBlock command={fullCommand} label={t('setup.full')} />
				</div>
			</details>
		{:else}
			<CommandBlock command={fullCommand} label={t('setup.full')} collapsed />
		{/if}
	{/if}
</div>

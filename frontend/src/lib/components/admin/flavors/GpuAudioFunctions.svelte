<script lang="ts">
	import { ApiError } from '$lib/api/client';
	import type { AudioFlavor, AudioPlan, GpuAutomationProfile, flavorAutomation } from '$lib/api/flavorAutomation';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { t } from '$lib/i18n/ns/compute-pools';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { Alert, Button } from '$lib/components/ui';
	type Owner = { current: () => boolean; client: ReturnType<typeof flavorAutomation> };
	let { profiles, locked, capture, onChanged }: { profiles: GpuAutomationProfile[]; locked: boolean; capture: () => Owner; onChanged: () => void } = $props();
	let plan = $state<AudioPlan | null>(null), chosen = $state<string[]>([]), busy = $state(false), error = $state(''), retry = $state(false);
	const changes = $derived(plan ? plan.managed.filter(row => row.status === 'change').length : 0);
	const selectable = $derived(plan ? plan.manual.filter(row => row.status === 'change') : []);
	const conflicts = $derived(plan ? [...plan.managed, ...plan.manual].some(row => row.status === 'conflict') : false);
	async function run(send: (owner: Owner) => Promise<AudioPlan>, changed: boolean) {
		if (locked || busy) return;
		const owner = capture();
		busy = true; error = ''; retry = false;
		try {
			const result = await send(owner);
			if (!owner.current()) return;
			plan = result; chosen = [];
		} catch (cause) {
			if (!owner.current()) return;
			// The change may be partly done. Only a new check shows what is left.
			plan = null; error = cause instanceof ApiError ? cause.message : t('loadFailed'); retry = changed;
		} finally {
			busy = false;
			if (changed && owner.current()) onChanged();
		}
	}
	const check = (name: string, attach: boolean) => run(owner => owner.client.audioPlan(name, attach), false);
	async function apply() {
		if (!plan || locked || busy) return;
		const { profile, display_name, revision, attach } = plan;
		const flavors = Object.fromEntries(selectable.filter(row => chosen.includes(row.id)).map(row => [row.id, row.before]));
		const count = changes + Object.keys(flavors).length;
		if (!await confirmDialog(t(attach ? 'audioConfirmRestore' : 'audioConfirmRemove', { name: display_name, count }), { confirmLabel: t(attach ? 'audioRestore' : 'audioRemove'), confirmVariant: attach ? 'danger' : 'accent' })) return;
		await run(owner => owner.client.changeAudio(profile, revision, attach, flavors), true);
	}
</script>

{#snippet flavor(row: AudioFlavor)}
	<span class="min-w-0 flex-1"><span class="flex flex-wrap justify-between gap-2"><strong class="break-all font-medium">{row.name}</strong><span>{t(`audioStatus.${row.status}`)}</span></span><code class="block break-all text-xs text-ink-2">{row.before}{#if row.after !== row.before} → {row.after}{/if}</code></span>
{/snippet}

<section class="space-y-3 border-t border-line pt-4" aria-label={t('audioTitle')}>
	<h3 class="font-semibold">{t('audioTitle')}</h3>
	<p class="text-sm text-ink-2">{t('audioHelp')}</p>
	{#if error}<Alert tone="danger">{error}{#if retry}<p class="mt-1">{t('audioRetry')}</p>{/if}</Alert>{/if}
	<ul class="divide-y divide-line">
		{#each profiles as profile (profile.name)}
			<li class="space-y-3 py-3">
				<div class="flex flex-wrap items-center gap-2">
					<div class="mr-auto min-w-0"><p class="break-words text-sm font-semibold">{profile.display_name}</p><code class="block break-all text-xs text-ink-2">{profile.extra_specs['pci_passthrough:alias']}</code></div>
					<Button variant="secondary" disabled={locked || busy} onclick={() => check(profile.name, false)} ariaLabel={`${profile.display_name}: ${t('audioCheckRemove')}`}>{t('audioCheckRemove')}</Button>
					<Button variant="secondary" disabled={locked || busy} onclick={() => check(profile.name, true)} ariaLabel={`${profile.display_name}: ${t('audioCheckRestore')}`}>{t('audioCheckRestore')}</Button>
				</div>
				{#if plan?.profile === profile.name}
					<div class="space-y-3 rounded-lg border border-line p-3 text-sm" role="group" aria-label={`${profile.display_name}: ${t(plan.attach ? 'audioRestore' : 'audioRemove')}`}>
						<p>{t('audioRequest')}: <code class="break-all">{plan.request.before}{#if plan.policy_change} → {plan.request.after}{/if}</code></p>
						{#if plan.failed?.length}<Alert tone="warning">{t('audioFailed', { count: plan.failed.length })}</Alert>{/if}
						{#if conflicts}<Alert tone="warning">{t('audioConflictHelp')}</Alert>{/if}
						<details><summary class="min-h-11 cursor-pointer py-3">{t('audioManaged', { count: changes, total: plan.managed.length })}</summary><ul class="divide-y divide-line">{#each plan.managed as row (row.id)}<li class="flex py-2">{@render flavor(row)}</li>{/each}</ul></details>
						{#if plan.manual.length}
							<fieldset class="min-w-0 space-y-2" disabled={locked || busy}>
								<legend class="font-medium">{t('audioManual')}</legend><p class="text-ink-2">{t('audioManualHelp')}</p>
								{#if selectable.length > 1}<label class="flex min-h-11 items-center gap-2"><input type="checkbox" checked={chosen.length === selectable.length} onchange={event => { chosen = event.currentTarget.checked ? selectable.map(row => row.id) : []; }} />{t('audioSelectAll', { count: selectable.length })}</label>{/if}
								<ul class="divide-y divide-line">{#each plan.manual as row (row.id)}<li><label class="flex min-h-11 items-start gap-2 py-2"><input type="checkbox" class="mt-1" value={row.id} bind:group={chosen} disabled={row.status !== 'change'} aria-label={row.name} />{@render flavor(row)}</label></li>{/each}</ul>
							</fieldset>
						{/if}
						{#if plan.policy_change || changes || selectable.length}
							<Button variant={plan.attach ? 'danger' : 'accent'} disabled={locked || busy || !(plan.policy_change || changes || chosen.length)} onclick={apply}>{#if busy}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{t(plan.attach ? 'audioRestore' : 'audioRemove')}</Button>
						{:else}
							<p role="status">{t('audioNothing')}</p>
						{/if}
					</div>
				{/if}
			</li>
		{/each}
	</ul>
	{#if busy && !plan}<LoadingState variant="section" label={t('loading')} />{/if}
</section>

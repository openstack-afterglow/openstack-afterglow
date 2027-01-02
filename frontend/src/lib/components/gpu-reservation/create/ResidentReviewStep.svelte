<script lang="ts">
	import { Alert, Button, Card } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-create';
	import { t as te } from '$lib/i18n/ns/gpu-external';
	import { t as tp } from '$lib/i18n/ns/gpu-protection';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { t as tn } from '$lib/i18n/ns/gpu-reservation';
	import { t as tv } from '$lib/i18n/ns/gpu-vpn';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import type { Project } from '$lib/stores/auth';
	import { hostKeyName } from '$lib/stores/externalServer.svelte';
	import type { ResidentDraft, ResidentStep } from '$lib/stores/residentCreate.svelte';
	import { consumerFlavorLabel } from '$lib/utils/flavorDisplay';
	import { gpuLabel } from '$lib/utils/residentGpu';
	import { residentManagementLabel } from '$lib/utils/residentStatus';
	import ResidentHardwareSpec from '../ResidentHardwareSpec.svelte';
	import ResidentChecks from './ResidentChecks.svelte';

	let { draft, projects }: { draft: ResidentDraft; projects: Project[] } = $props();

	interface Row { step: ResidentStep; label: string; value: string; detail?: string }
	const rows = $derived.by((): Row[] => {
		const project = projects.find((entry) => entry.id === draft.projectId)?.name ?? draft.projectId;
		const first: Row = { step: 'method', label: tr('management.label'), value: residentManagementLabel(draft.management), detail: `${tr('column.project')}: ${project}` };
		if (draft.management === 'linked') {
			return [first, { step: 'instance', label: tr('management.instance'), value: draft.linkChoice?.instance.name ?? '—', detail: `${draft.linkChoice?.address ?? '—'} · ${tr('management.sshUser')}: ${draft.sshUser}` }];
		}
		if (draft.management === 'external') {
			const { address, port, user, facts, key, noReboot } = draft.external;
			return [
				first,
				{ step: 'server', label: tn('resident.name'), value: draft.name.trim() },
				{ step: 'server', label: t('step.network'), value: `${address.trim()} · ${te('port')} ${port}`, detail: `${tr('management.sshUser')}: ${user}` },
				{ step: 'server', label: te('hostKey'), value: key?.fingerprint ?? '—', detail: key ? hostKeyName(key.key_type) : undefined },
				{ step: 'server', label: 'GPU', value: gpuLabel({ gpu_profile: '', gpu_count: facts?.gpu_count ?? 0, gpus: facts?.gpus }), detail: facts?.os || undefined },
				{ step: 'server', label: te('reboot.title'), value: noReboot ? te('reboot.off') : te('reboot.stateOn'), detail: noReboot ? te('reboot.offHelp') : te('reboot.onHelp') },
			];
		}
		const flavor = draft.flavor;
		const aliases = flavor?.gpu_primary_aliases ?? [];
		const kept = draft.protection.body;
		return [
			first,
			{ step: 'image', label: tw('review.image'), value: draft.image?.name || draft.image?.id || '—' },
			{ step: 'flavor', label: t('step.flavor'), value: consumerFlavorLabel(flavor ?? undefined), detail: aliases.length ? tr('row.gpu', { profile: aliases[0].profile_name ?? '—', count: aliases.reduce((sum, alias) => sum + alias.count, 0) }) : undefined },
			{
				step: 'network', label: t('step.network'), value: draft.network?.name || tw('config.network.default'),
				detail: `${draft.privateOnly ? tv('create.vpnOnly') : t('review.publicAddress')} · ${tw('config.securityGroup.label')}: ${draft.securityGroups.join(', ') || tw('config.securityGroup.default')}`,
			},
			{ step: 'disk', label: tn('resident.name'), value: draft.name.trim() },
			{ step: 'disk', label: tr('create.disk'), value: `${draft.disk} GB` },
			{
				step: 'disk', label: tp('title'), value: kept ? tp('state.on') : tp('state.off'),
				detail: kept ? `${tp('form.snapshotDaily')}: ${kept.snapshot_daily} · ${tp('form.backupWeekly')}: ${kept.backup_weekly}` : undefined,
			},
		];
	});
</script>

<div class="space-y-4">
	<h2 class="text-lg font-semibold text-ink-0">{tw('review.title')}</h2>
	<ResidentChecks {draft} />
	{#if draft.management === 'external' && draft.external.facts}
		<ResidentHardwareSpec hardware={draft.external.facts} />
		{#if draft.external.facts.architecture === 'arm64'}<Alert tone="warning">{te('hardware.armWarning')}</Alert>{/if}
	{/if}
	{#if draft.error}<Alert tone="danger">{draft.error}</Alert>{/if}
	<Card>
		<dl class="divide-y divide-line">
			{#each rows as row (row.label)}
				<div class="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 py-3 first:pt-0 last:pb-0">
					<div class="min-w-0">
						<dt class="text-xs text-ink-2">{row.label}</dt>
						<dd class="break-words text-sm font-medium text-ink-0 [overflow-wrap:anywhere]">{row.value}</dd>
						{#if row.detail}<dd class="mt-1 break-words text-xs text-ink-2 [overflow-wrap:anywhere]">{row.detail}</dd>{/if}
					</div>
					<Button variant="secondary" size="sm" ariaLabel={`${tw('review.edit')}: ${row.label}`} disabled={draft.saving} onclick={() => draft.goTo(row.step)}>{tw('review.edit')}</Button>
				</div>
			{/each}
		</dl>
	</Card>
	<p class="text-sm text-ink-2">{draft.management === 'linked' ? t('review.linkedHelp') : draft.management === 'external' ? te('review.help') : t('review.managedHelp')}</p>
</div>

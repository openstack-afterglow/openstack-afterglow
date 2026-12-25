<script lang="ts">
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-create';
	import type { ResidentDraft } from '$lib/stores/residentCreate.svelte';

	let { draft }: { draft: ResidentDraft } = $props();
	const SECURITY_GROUPS = '/dashboard/network/security-groups';
	const rules = $derived(draft.blocks.some((block) => block === 'sshClosed' || block === 'instanceSshClosed'));
</script>

{#snippet recheck()}
	<Button variant="secondary" size="sm" disabled={draft.rechecking || draft.loading} ariaBusy={draft.rechecking} onclick={() => void draft.recheck()}>{t('check.again')}</Button>
{/snippet}

{#if draft.blocks.length}
	<div data-resident-blocks>
		<Alert tone="danger" title={t('check.blocked')} actions={recheck}>
			<ul class="list-disc space-y-1 pl-5">
				{#each draft.blocks as block (block)}<li>{block === 'limit' ? t('block.limit', { limit: draft.limit }) : t(`block.${block}`)}</li>{/each}
			</ul>
			{#if rules}
				<p class="mt-2"><a class="text-accent underline underline-offset-2" href={SECURITY_GROUPS} target="_blank" rel="noopener">{t('check.openRules')}</a></p>
			{/if}
		</Alert>
	</div>
{/if}
{#if draft.warnings.length}
	<Alert tone="warning" title={t('check.uncertain')} actions={draft.blocks.length ? undefined : recheck}>
		<ul class="list-disc space-y-1 pl-5">
			{#each draft.warnings as warning (warning)}<li>{t(`warning.${warning}`)}</li>{/each}
		</ul>
	</Alert>
{/if}

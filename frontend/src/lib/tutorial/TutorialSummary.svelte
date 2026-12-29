<script lang="ts">
	import { Button, Card, Modal } from '$lib/components/ui';
	import { auth } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { t } from '$lib/i18n/ns/tutorial';
	import { kindLabel } from './notes';
	import { dismissSummary, runSummary } from './run';

	const uid = $props.id();
	// Another person, project or domain never sees what this run created.
	const summary = $derived($runSummary && $runSummary.owner === sessionScopeKey($auth) ? $runSummary : null);
	const left = $derived(summary?.resources.filter((row) => !row.deleted) ?? []);
	const deleted = $derived(summary?.resources.filter((row) => row.deleted).map((row) => row.name) ?? []);
	$effect(() => { if ($runSummary && !summary) dismissSummary(); });
</script>

{#if summary}
	<Modal open onClose={dismissSummary} labelledBy={`${uid}-title`}>
		<div class="w-[min(32rem,calc(100vw-2rem))]" data-tour-ui>
			<Card surface="modal" padding="lg">
				<div class="space-y-4" data-testid="tour-summary">
					<h2 id={`${uid}-title`} class="text-lg font-semibold text-ink-0">{t('summary.title')}</h2>
					{#if summary.narrow}<p class="text-sm text-ink-1">{t('summary.narrow')}</p>{/if}
					{#if left.length > 0}
						<p class="text-sm leading-relaxed text-ink-1">{t('summary.body')}</p>
						<ul class="divide-y divide-line border-y border-line">
							{#each left as row (`${row.kind}/${row.id}`)}
								<li class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2">
									<span class="min-w-0 flex-1 basis-40">
										<span class="block text-xs text-ink-2">{kindLabel(row.kind)}{row.status ? ` · ${row.status}` : ''}</span>
										<span class="block break-words text-sm font-medium text-ink-0">{row.name}</span>
									</span>
									<Button variant="outline" size="sm" href={row.href} ariaLabel={`${t('summary.open')}: ${row.name}`} onclick={dismissSummary}>{t('summary.open')}</Button>
								</li>
							{/each}
						</ul>
					{:else}
						<p class="text-sm text-ink-1">{t('summary.none')}</p>
					{/if}
					{#if deleted.length > 0}<p class="break-words text-sm text-ink-2">{t('summary.deleted', { names: deleted.join(', ') })}</p>{/if}
					<div class="flex justify-end"><Button variant="secondary" onclick={dismissSummary}>{t('summary.close')}</Button></div>
				</div>
			</Card>
		</div>
	</Modal>
{/if}

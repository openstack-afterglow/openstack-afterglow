<script lang="ts">
	import { isSeparatedFeaturePath, separatedSpace } from '$lib/stores/separatedSpace';
	import { t } from '$lib/i18n/ns/operations';
	import { operationCardView } from '$lib/operations/view';
	import { operations, type Operation } from '$lib/stores/operations.svelte';
	import OperationCard from './OperationCard.svelte';

	let { entry, now, folded, ontoggle }: { entry: Operation; now: number; folded: boolean; ontoggle: () => void } = $props();
	const view = $derived(operationCardView(entry, now));
	const failures = $derived(entry.items.length > 1 ? entry.items.filter((item) => item.state === 'failed').slice(1) : []);
</script>

<OperationCard title={view.title} name={view.name} headline={view.headline} tone={view.tone} active={view.active} state={view.tone}
	steps={view.steps && { ...view.steps, done: entry.items.length > 1 }} positionText={view.steps && entry.items.length > 1 ? t('position', { current: view.steps.position, total: view.steps.total }) : undefined}
	percent={view.percent} elapsed={view.elapsed} message={view.message} hint={view.hint} {folded} {ontoggle}
	ondismiss={() => operations.dismiss(entry.id)} onretry={entry.finishedAt === null && entry.items.some((item) => !item.readable) ? () => operations.refresh(entry.id) : undefined}
	href={$separatedSpace && view.href && isSeparatedFeaturePath(view.href.split(/[?#]/, 1)[0]) ? null : view.href}>
	{#if failures.length}<p class="mt-1 break-words text-ink-2">{t('alsoFailed', { names: failures.slice(0, 5).map((item) => item.name).join(', ') + (failures.length > 5 ? ' …' : '') })}</p>{/if}
</OperationCard>

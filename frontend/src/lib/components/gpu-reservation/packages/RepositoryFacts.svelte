<script lang="ts">
	import { Alert, Pill } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { formatObjectSize } from '$lib/utils/format';
	import { analysisWarningText, signatureText, type RepositoryAnalysis } from '$lib/utils/gpuPackageRequests';
	import { packageOsText } from '$lib/utils/gpuPackages';
	import PackageRows from '../PackageRows.svelte';

	/** What Afterglow found at the address. Everything comes from outside and is only shown as text. */
	let { analysis }: { analysis: RepositoryAnalysis } = $props();
	const time = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const day = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium' }));
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const blocking = $derived(analysis.warnings.filter(item => item.blocking));
	const others = $derived(analysis.warnings.filter(item => !item.blocking));
	const spaced = (fingerprint: string) => fingerprint.replace(/(.{4})(?=.)/g, '$1 ');
</script>

{#snippet fact(label: string, value: string)}
	<div class="grid gap-x-3 py-1.5 sm:grid-cols-[11rem_minmax(0,1fr)]">
		<dt class="text-ink-2">{label}</dt>
		<dd class="min-w-0 break-words text-ink-0">{value}</dd>
	</div>
{/snippet}

<div class="min-w-0 space-y-3">
	<p class="text-sm text-ink-2">{t('analysis.facts')}</p>
	{#if blocking.length}
		<Alert tone="danger" title={t('analysis.unusable')}>
			<ul class="list-disc space-y-1 pl-4">{#each blocking as item, index (index)}<li class="break-words">{analysisWarningText(item)}</li>{/each}</ul>
		</Alert>
	{/if}
	{#if others.length}
		<Alert tone="warning">
			<ul class="list-disc space-y-1 pl-4">{#each others as item, index (index)}<li class="break-words">{analysisWarningText(item)}</li>{/each}</ul>
		</Alert>
	{/if}
	<dl class="divide-y divide-line text-sm">
		{@render fact(t('analysis.address'), `${analysis.uri} ${analysis.suite}${analysis.parts.length ? ` ${analysis.parts.join(' ')}` : ''}`)}
		{#if analysis.owner}{@render fact(t('analysis.owner'), analysis.title && analysis.title !== analysis.owner ? `${analysis.owner} · ${analysis.title}` : analysis.owner)}{/if}
		{@render fact(t('analysis.system'), `${packageOsText({ id: analysis.target.os, version: analysis.target.version })} (${analysis.target.codename}), ${analysis.target.architecture}`)}
		<div class="grid gap-x-3 py-1.5 sm:grid-cols-[11rem_minmax(0,1fr)]">
			<dt class="text-ink-2">{t('analysis.signature')}</dt>
			<dd class="min-w-0 space-y-1">
				<Pill tone={analysis.signature === 'valid' ? 'success' : 'danger'}>{signatureText(analysis.signature)}</Pill>
				{#each analysis.keys as key (key.fingerprint)}
					<div class="min-w-0">
						<code class="block break-words font-mono text-xs text-ink-0">{spaced(key.fingerprint)}</code>
						{#if key.user_ids.length}<span class="block break-words text-xs text-ink-2">{key.user_ids.join(', ')}</span>{/if}
						{#if analysis.expected.fingerprints.includes(key.fingerprint)}<span class="block text-xs text-state-success-text">{t('analysis.keyKnown')}</span>{/if}
					</div>
				{/each}
			</dd>
		</div>
		{#if analysis.release?.date}{@render fact(t('analysis.released'), day.format(new Date(analysis.release.date)))}{/if}
		{#if analysis.release?.architectures.length}{@render fact(t('source.arch'), analysis.release.architectures.join(', '))}{/if}
		{@render fact(t('analysis.count'), number.format(analysis.package_count))}
	</dl>
	{#if analysis.packages.length}
		<section class="min-w-0">
			<h4 class="text-sm font-medium text-ink-0">{t('analysis.wanted')}</h4>
			<ul class="mt-1 divide-y divide-line border-y border-line" role="list">
				{#each analysis.packages as item (item.name)}
					{@const newest = item.versions[0]}
					<li class="min-w-0 py-2 text-sm">
						<code class="break-all font-mono text-ink-0">{item.name}</code>
						{#if newest}
							<span class="break-all font-mono text-xs text-ink-2">{[item.installed, newest.version].filter(Boolean).join(' → ')}</span>
							{#if newest.size}<span class="text-xs text-ink-2">· {formatObjectSize(newest.size)}</span>{/if}
							{#if newest.description}<p class="break-words text-ink-1">{newest.description}</p>{/if}
							{#if newest.depends.length}<p class="break-words text-xs text-ink-2">{t('analysis.depends', { names: newest.depends.join(', ') })}</p>{/if}
						{:else}
							<span class="text-ink-2">· {t('analysis.missing')}</span>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/if}
	<PackageRows label={t('analysis.replaces')} total={analysis.replaces_total}
		rows={analysis.replaces.map(row => ({ name: row.name, old: row.installed, new: row.version }))} />
	<p class="text-xs text-ink-2">{t('analysis.fetched', { time: time.format(new Date(analysis.created_at)) })}</p>
</div>

<script lang="ts">
	import { Button, Pill } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import type { PackageSource } from '$lib/utils/gpuPackageRequests';

	let { sources, manager, disabled = false, onaction }: {
		sources: PackageSource[];
		manager: boolean;
		disabled?: boolean;
		onaction: (name: string, action: 'disable' | 'remove') => void;
	} = $props();
	const spaced = (fingerprint: string) => fingerprint.replace(/(.{4})(?=.)/g, '$1 ');
	const title = (source: PackageSource) => source.private ? t('source.private') : source.vendor ? `${source.vendor} · ${source.uri}` : source.uri || source.path || '—';
	const owned = (source: PackageSource) => typeof source.managed === 'object' ? source.managed : null;
</script>

<div class="space-y-2">
	{#if manager}<p class="text-sm text-ink-2">{t('source.foreign')}</p>{/if}
	<ul class="divide-y divide-line border-y border-line" role="list">
		{#each sources as source, index (index)}
			{@const own = owned(source)}
			<li class="min-w-0 space-y-2 py-3 text-sm">
				<div class="flex flex-wrap items-center gap-2">
					<span class="min-w-0 break-all font-medium text-ink-0">{title(source)}</span>
					{#if source.enabled === false}<Pill tone="neutral">{t('source.off')}</Pill>{/if}
					{#if source.managed}<Pill tone="info">{t('source.added')}</Pill>{/if}
					{#if own?.template_version}<Pill tone="info">{t('template.version', { version: own.template_version })}</Pill>{/if}
				</div>
				{#if source.unreadable}
					<p class="text-state-warning-text">{t('source.unreadable')}</p>
				{:else}
					<ul class="flex flex-wrap gap-x-4 gap-y-1" role="list">
						{#each source.suites as suite, position (position)}
							<li class="flex flex-wrap items-center gap-2">
								{#if suite.name}<code class="break-all font-mono text-xs text-ink-0">{suite.name}</code>{/if}
								<span class={suite.result === 'failed' ? 'text-state-danger-text' : 'text-ink-2'}>
									{suite.result === 'ok' ? t('source.ok') : suite.result === 'failed' ? t('source.failed') : t('source.notFetched')}
								</span>
								{#if suite.priority != null}<span class="text-xs text-ink-2">{t('source.priority', { value: suite.priority })}</span>{/if}
							</li>
						{/each}
					</ul>
					{#if !source.private}
						<dl class="grid gap-x-3 gap-y-1 sm:grid-cols-[9rem_minmax(0,1fr)]">
							{#if source.parts?.length}<dt class="text-ink-2">{t('source.parts')}</dt><dd class="min-w-0 break-words text-ink-1">{source.parts.join(' ')}</dd>{/if}
							{#if source.architectures?.length}<dt class="text-ink-2">{t('source.arch')}</dt><dd class="min-w-0 break-words text-ink-1">{source.architectures.join(' ')}</dd>{/if}
							<dt class="text-ink-2">{t('source.key')}</dt>
							<dd class="min-w-0 text-ink-1">
								{#if source.key_file === 'trusted'}<span class="block text-state-warning-text">{t('source.shared')}</span>{/if}
								{#each (source.keys ?? []).slice(0, source.key_file === 'trusted' ? 0 : 5) as key (key.fingerprint)}
									<code class="block break-words font-mono text-xs">{spaced(key.fingerprint)}</code>
									{#if key.user_ids.length}<span class="block break-words text-xs text-ink-2">{key.user_ids.join(', ')}</span>{/if}
								{:else}
									{#if source.key_file !== 'trusted'}{t('source.noKey')}{/if}
								{/each}
							</dd>
							{#if source.path}<dt class="text-ink-2">{t('source.file')}</dt><dd class="min-w-0 break-all font-mono text-xs text-ink-1">{source.path}</dd>{/if}
						</dl>
						{#if source.trusted}<p class="text-state-danger-text">{t('source.trusted')}</p>{/if}
						{#if source.login}<p class="text-ink-2">{t('source.login')}</p>{/if}
						{#if source.uri?.startsWith('http:')}<p class="text-ink-2">{t('source.http')}</p>{/if}
					{/if}
				{/if}
				{#if manager && own}
					{#if own.intact}
						<div class="flex flex-wrap gap-2">
							{#if source.enabled !== false && !own.template_id}<Button size="sm" variant="secondary" {disabled} ariaLabel={`${t('source.disable')}: ${own.name}`} onclick={() => onaction(own.name, 'disable')}>{t('source.disable')}</Button>{/if}
							<Button size="sm" variant="danger-outline" {disabled} ariaLabel={`${t('source.remove')}: ${own.name}`} onclick={() => onaction(own.name, 'remove')}>{t('source.remove')}</Button>
						</div>
					{:else}
						<p class="text-state-warning-text">{t('source.changed')}</p>
					{/if}
				{/if}
			</li>
		{/each}
	</ul>
</div>

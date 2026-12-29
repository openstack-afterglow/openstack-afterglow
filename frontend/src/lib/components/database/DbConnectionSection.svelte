<script lang="ts">
	import { t as tr } from '$lib/i18n/ns/database';
	import { useDbInstanceDetailController } from '$lib/stores/dbInstanceDetailController.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';

	const s = useDbInstanceDetailController();
</script>

<div class="bg-surface-base border border-line rounded-xl p-4">
	<h2 class="text-sm font-semibold text-ink-0 mb-3">{tr('connection.title')}</h2>
	<div class="space-y-2 text-sm">
		<div class="flex gap-4">
			<div class="flex-1">
				<div class="text-ink-2 text-xs mb-0.5">{tr('labels.host')}</div>
				{#if s.instance!.address_map && Object.keys(s.instance!.address_map).length > 0}
					<div class="space-y-0.5">
						{#each Object.entries(s.instance!.address_map) as [netName, addrs]}
							{#each addrs ?? [] as addr}
								<div class="text-ink-0 font-mono text-sm">
									<span class="text-ink-2 text-xs mr-1.5">{netName}:</span>{addr}
								</div>
							{/each}
						{/each}
					</div>
				{:else if (s.instance!.ips?.length ?? 0) > 0}
					<div class="space-y-0.5">
						{#each s.instance!.ips ?? [] as addr}
							<div class="text-ink-0 font-mono text-sm">{addr}</div>
						{/each}
					</div>
				{:else}
					<div class="text-ink-2 font-mono">-</div>
				{/if}
			</div>
			<div><div class="text-ink-2 text-xs mb-0.5">{tr('labels.port')}</div><div class="text-ink-0 font-mono">{s.dbPort}</div></div>
		</div>

		<!-- 공개 IP (Floating IP) -->
		<div>
			<div class="text-ink-2 text-xs mb-1">{tr('connection.publicIp')}</div>
			{#if s.instanceFips.length > 0}
				<div class="flex flex-wrap items-center gap-2">
					{#each s.instanceFips as fip}
						<span class="text-emerald-400 font-mono text-sm bg-emerald-950/40 border border-emerald-800/50 px-2 py-0.5 rounded">{fip.floating_ip_address}</span>
					{/each}
					<button onclick={() => s.detachFip(false)} disabled={s.detachingFip}
						class="text-ink-2 hover:text-ink-1 disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-line-2 hover:border-line-2 transition-colors">
						{tr('actions.detach')}
					</button>
					<button onclick={() => s.detachFip(true)} disabled={s.detachingFip}
						class="text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-red-900 hover:border-red-700 transition-colors">
						{tr('actions.delete')}
					</button>
					{#if s.detachingFip}<LoadingState variant="control" label={tr('connection.detaching')} />{/if}
				</div>
			{:else if s.instance!.status === 'BUILD' || s.instance!.status === 'BUILDING'}
				<LoadingState variant="control" label={tr('connection.creating')} />
			{:else}
				<div class="flex items-center gap-2">
					<span class="text-ink-2 text-sm">{tr('connection.unassigned')}</span>
					<button onclick={() => s.attachFip()} disabled={s.attachingFip || !s.instance!.ip || (!!s.areaState && !s.areaState.floatingIps?.settled)}
						class="inline-flex items-center gap-1.5 text-warm-text hover:text-warm-text-hover disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-action-warm hover:border-action-warm transition-colors">
						{#if s.attachingFip}<LoadingState variant="control" label="" />{/if}{s.attachingFip ? tr('state.assigning') : tr('actions.assignIp')}
					</button>
				</div>
			{/if}
			{#if s.areaState?.floatingIps?.error}<p role="alert" class="text-state-danger-text text-xs mt-1">{s.areaState.floatingIps.error}</p>
			{:else if s.areaState && !s.areaState.floatingIps?.settled}<LoadingState variant="inline" />{/if}
			{#if s.fipError}<p class="text-red-400 text-xs mt-1">{s.fipError}</p>{/if}
		</div>

		{#if s.connectCmd}
			<div>
				<div class="text-ink-2 text-xs mb-1">{tr('connection.example')}</div>
				<code class="block bg-surface-sunken rounded px-3 py-2 text-xs text-green-400 font-mono break-all">{s.connectCmd}</code>
			</div>
		{/if}

		{#if s.rootInfo}
			<div class="bg-amber-950/30 border border-action-warm rounded-lg px-3 py-2">
				<div class="text-warm-text text-xs font-medium mb-1">{tr('connection.rootEnabled')}</div>
				<div class="font-mono text-xs text-ink-0">{tr('connection.username', { name: s.rootInfo.name })}</div>
				<div class="font-mono text-xs text-ink-0">{tr('connection.password', { password: s.rootInfo.password })}</div>
			</div>
		{:else}
			<button onclick={() => s.enableRoot()} disabled={s.enablingRoot}
				class="inline-flex items-center gap-1.5 text-xs text-warm-text border border-action-warm hover:border-action-warm px-3 py-1.5 rounded transition-colors">
				{#if s.enablingRoot}<LoadingState variant="control" label="" />{/if}{s.enablingRoot ? tr('state.enablingRoot') : tr('actions.enableRoot')}
			</button>
		{/if}
	</div>
</div>

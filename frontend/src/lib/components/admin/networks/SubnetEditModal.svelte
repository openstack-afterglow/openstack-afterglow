<script lang="ts">
	import { untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { api, ApiError } from '$lib/api/client';
	import { t } from '$lib/i18n/ns/admin-network';
	import { auth } from '$lib/stores/auth';
	import type { AdminSubnetDetail } from '$lib/types/networks';
	import { Alert, Button, Field, TextInput } from '$lib/components/ui';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import TextareaInput from '$lib/components/ui/TextareaInput.svelte';

	let { subnet, onClose, onSaved }: { subnet: AdminSubnetDetail; onClose: () => void; onSaved: () => void } = $props();
	const id = $props.id();
	// The form edits the revision it was opened with, even if the page refreshes behind it.
	const base = untrack(() => $state.snapshot(subnet) as AdminSubnetDetail);
	let name = $state(base.name);
	let gateway = $state(base.gateway_ip ?? '');
	let dhcp = $state(base.dhcp_enabled);
	let pools = $state(base.allocation_pools.map((pool) => ({ start: pool.start, end: pool.end })));
	let dns = $state(base.dns_nameservers.join('\n'));
	let saving = $state(false);
	let error = $state('');

	const changes = $derived.by(() => {
		const body: Record<string, unknown> = {};
		const nextGateway = gateway.trim() || null;
		const nextPools = pools.map((pool) => ({ start: pool.start.trim(), end: pool.end.trim() })).filter((pool) => pool.start || pool.end);
		const nextDns = dns.split(/[\s,]+/).filter(Boolean);
		if (name.trim() !== base.name) body.name = name.trim();
		if (nextGateway !== base.gateway_ip) body.gateway_ip = nextGateway;
		if (dhcp !== base.dhcp_enabled) body.enable_dhcp = dhcp;
		if (JSON.stringify(nextPools) !== JSON.stringify(base.allocation_pools.map(({ start, end }) => ({ start, end })))) body.allocation_pools = nextPools;
		if (JSON.stringify(nextDns) !== JSON.stringify(base.dns_nameservers)) body.dns_nameservers = nextDns;
		return body;
	});
	const changed = $derived(Object.keys(changes).length > 0);
	const disruptive = $derived('gateway_ip' in changes || 'enable_dhcp' in changes);

	function message(reason: unknown): string {
		if (!(reason instanceof ApiError)) return t('subnetEdit.unknown');
		if (reason.code === 'subnet_revision_conflict') return t('subnetEdit.conflict');
		if (reason.code === 'vpn_reserved_cidr') return t('subnetEdit.reserved');
		if (reason.status === 422) return t('subnetEdit.invalid');
		if (reason.status === 0 || reason.status >= 500) return t('subnetEdit.unknown');
		return reason.message || t('subnetEdit.invalid');
	}

	async function save() {
		if (saving || !changed) return;
		const { token, projectId } = get(auth);
		saving = true; error = '';
		try {
			await api.patch(`/api/v1/admin/subnets/${encodeURIComponent(base.id)}`,
				{ ...changes, ...(base.revision_number === null ? {} : { expected_revision: base.revision_number }) },
				token ?? undefined, projectId ?? undefined);
			onSaved();
		} catch (reason) {
			error = message(reason);
		} finally { saving = false; }
	}
</script>

<FormModal open title={t('subnetEdit.title')} {onClose} submitting={saving}>
	<form id={`${id}-form`} class="space-y-4" onsubmit={(event) => { event.preventDefault(); void save(); }}>
		{#if error}<Alert flat tone="danger">{error}</Alert>{/if}
		<p class="text-sm text-ink-2">CIDR: <span class="font-mono">{base.cidr}</span> · {t('subnetEdit.cidrFixed')}</p>
		<Field for={`${id}-name`} label={t('subnetDetailPage.subnetName')}><TextInput id={`${id}-name`} bind:value={name} maxlength={255} disabled={saving} /></Field>
		<Field for={`${id}-gateway`} label={t('subnetDetailPage.gatewayIp')} help={t('subnetEdit.gatewayHelp')}><TextInput id={`${id}-gateway`} bind:value={gateway} disabled={saving} /></Field>
		<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={dhcp} disabled={saving} /> {t('subnetDetailPage.dhcpEnabled')}</label>
		<fieldset class="space-y-2" disabled={saving}>
			<legend class="text-sm font-medium text-ink-1">{t('subnetDetailPage.pools')}</legend>
			<p class="text-sm text-ink-2">{t('subnetEdit.poolsHelp')}</p>
			{#each pools as pool, index (pool)}
				<div class="flex items-center gap-2">
					<TextInput ariaLabel={`${t('subnetDetailPage.startIp')} ${index + 1}`} bind:value={pool.start} disabled={saving} />
					<TextInput ariaLabel={`${t('subnetDetailPage.endIp')} ${index + 1}`} bind:value={pool.end} disabled={saving} />
					<Button variant="ghost" size="sm" ariaLabel={`${t('subnetEdit.removePool')} ${index + 1}`} disabled={saving} onclick={() => { pools.splice(index, 1); }}>×</Button>
				</div>
			{/each}
			<Button variant="secondary" size="sm" disabled={saving} onclick={() => { pools.push({ start: '', end: '' }); }}>{t('subnetEdit.addPool')}</Button>
		</fieldset>
		<Field for={`${id}-dns`} label={t('subnetEdit.dns')} help={t('subnetEdit.dnsHelp')}><TextareaInput id={`${id}-dns`} rows={2} bind:value={dns} disabled={saving} /></Field>
		{#if disruptive}<Alert flat tone="warning">{t('subnetEdit.warning')}</Alert>{/if}
	</form>
	{#snippet actions()}
		<Button variant="secondary" disabled={saving} onclick={onClose}>{t('adminNetworkEditModal.cancel')}</Button>
		<Button variant="primary" disabled={saving || !changed} ariaBusy={saving} onclick={save}>{t('subnetEdit.save')}</Button>
	{/snippet}
</FormModal>

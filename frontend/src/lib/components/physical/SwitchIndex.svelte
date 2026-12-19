<script lang="ts">
	import { onMount } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/physical-ports';
	import { ApiError } from '$lib/api/client';
	import { createDeclaredLink, deleteDeclaredLink, listDeclaredLinks, listPhysicalSwitches } from '$lib/api/physicalPaths';
	import type { DeclaredLink, SwitchIndexRow } from '$lib/types/physicalPath';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import DeviceChassis from './DeviceChassis.svelte';
	import PortPill from './PortPill.svelte';
	import { switchHref } from './pathModel';

	let switches = $state<SwitchIndexRow[]>([]);
	let links = $state<DeclaredLink[]>([]);
	let loading = $state(true);
	let error = $state<string | null>(null);
	let storeError = $state<string | null>(null);
	let saving = $state(false);
	let form = $state({ host_id: '', host_interface: '', switch_id: '', switch_name: '', switch_port: '', physical_network: '', vlans: '', note: '' });
	const token = () => $auth.token ?? undefined;
	const project = () => $auth.projectId ?? undefined;

	async function load() {
		loading = true;
		try {
			const [index, declared] = await Promise.all([listPhysicalSwitches(token(), project()), listDeclaredLinks(token(), project())]);
			switches = index.switches;
			links = declared.items;
			storeError = declared.error ? t('error.declared_store_unavailable') : null;
			error = null;
		} catch {
			error = t('switches.loadFailed');
		} finally {
			loading = false;
		}
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		saving = true;
		const optional = (value: string) => value.trim() || null;
		try {
			await createDeclaredLink({
				host_id: form.host_id.trim(),
				host_interface: form.host_interface.trim(),
				switch_id: form.switch_id || null,
				switch_name: form.switch_id ? null : optional(form.switch_name),
				switch_port: form.switch_port.trim(),
				physical_network: optional(form.physical_network),
				vlans: optional(form.vlans),
				note: optional(form.note),
			}, token(), project());
			toast.success(t('declared.created'));
			form = { host_id: '', host_interface: '', switch_id: form.switch_id, switch_name: '', switch_port: '', physical_network: '', vlans: '', note: '' };
			await load();
		} catch (cause) {
			toast.error(t('declared.failed', { error: cause instanceof ApiError ? cause.message : String(cause) }));
		} finally {
			saving = false;
		}
	}

	async function remove(link: DeclaredLink) {
		if (!(await confirmDialog(t('declared.deleteConfirm', { host: link.host_id, nic: link.host_interface, port: link.switch_port }), { confirmLabel: t('declared.delete') }))) return;
		try {
			await deleteDeclaredLink(link.id, token(), project());
			toast.success(t('declared.deleted'));
			await load();
		} catch (cause) {
			toast.error(t('declared.failed', { error: cause instanceof ApiError ? cause.message : String(cause) }));
		}
	}

	onMount(load);
</script>

<PageShell>
	<PageHeader breadcrumb={t('switches.breadcrumb')} title={t('switches.title')} subtitle={t('switches.description')}>
		{#snippet actions()}<Button variant="secondary" onclick={load} disabled={loading}>{t('section.refresh')}</Button>{/snippet}
	</PageHeader>
	{#if loading && !switches.length}
		<LoadingState variant="surface" label={t('switches.loading')} />
	{:else if error}
		<Alert tone="danger">{error}</Alert>
	{:else}
		<div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
			{#each switches as item (item.id)}
				<DeviceChassis kind="switch" title={item.name} subtitle={item.chassis_id} href={switchHref(item.id)} hrefLabel={t('switch.open')} status={{ label: t(`source.${item.source}`), tone: item.source === 'declared' ? 'info' : item.state === 'fresh' ? 'success' : 'neutral' }}>
					<p class="text-xs text-ink-2">{t('switches.portsUp', { up: String(item.ports_up), total: String(item.port_count) })} · {t('switches.hosts', { count: String(item.host_count) })}</p>
				</DeviceChassis>
			{:else}
				<p class="text-sm text-ink-2">{t('switches.empty')}</p>
			{/each}
		</div>
	{/if}

	<section class="mt-8 grid gap-3" aria-labelledby="declared-title">
		<h2 id="declared-title" class="text-base font-semibold">{t('declared.title')}</h2>
		<p class="text-xs text-ink-2">{t('declared.help')}</p>
		{#if storeError}<Alert tone="warning">{storeError}</Alert>{/if}
		<form class="grid gap-3 md:grid-cols-4" onsubmit={submit}>
			<Field label={t('declared.host')} for="declared-host" help={t('declared.hostHelp')} required><TextInput id="declared-host" bind:value={form.host_id} required maxlength={260} /></Field>
			<Field label={t('declared.interface')} for="declared-nic" required><TextInput id="declared-nic" bind:value={form.host_interface} required maxlength={32} /></Field>
			<Field label={t('declared.switch')} for="declared-switch">
				<SelectInput id="declared-switch" bind:value={form.switch_id}>
					<option value="">{t('declared.switchFree')}</option>
					{#each switches.filter((item) => item.source !== 'declared' && /^switch:[a-z0-9]/.test(item.id) && !item.id.startsWith('switch:lldp:')) as item (item.id)}<option value={item.id}>{item.name}</option>{/each}
				</SelectInput>
			</Field>
			{#if !form.switch_id}<Field label={t('declared.switchName')} for="declared-switch-name" required><TextInput id="declared-switch-name" bind:value={form.switch_name} required maxlength={128} /></Field>{/if}
			<Field label={t('declared.port')} for="declared-port" required><TextInput id="declared-port" bind:value={form.switch_port} required maxlength={128} placeholder="Te1/0/4" /></Field>
			<Field label={t('declared.physnet')} for="declared-physnet"><TextInput id="declared-physnet" bind:value={form.physical_network} maxlength={64} placeholder="physnet1" /></Field>
			<Field label={t('declared.vlans')} for="declared-vlans"><TextInput id="declared-vlans" bind:value={form.vlans} maxlength={255} placeholder="100,200-210" /></Field>
			<Field label={t('declared.note')} for="declared-note"><TextInput id="declared-note" bind:value={form.note} maxlength={255} /></Field>
			<div class="md:col-span-4"><Button type="submit" disabled={saving} ariaBusy={saving}>{t('declared.submit')}</Button></div>
		</form>
		<ul class="grid gap-2" aria-label={t('declared.title')}>
			{#each links as link (link.id)}
				<li class="flex flex-wrap items-center gap-2 text-xs">
					<PortPill owner={link.host_id} label={link.host_interface} />
					<span aria-hidden="true">↔</span>
					<PortPill owner={switches.find((item) => item.id === link.switch_id)?.name ?? link.switch_name ?? link.switch_id} label={link.switch_port} />
					{#if link.physical_network}<span class="text-ink-2">{link.physical_network}</span>{/if}
					{#if link.vlans}<span class="text-ink-2">VLAN {link.vlans}</span>{/if}
					{#if link.note}<span class="text-ink-2">{link.note}</span>{/if}
					<Button variant="ghost" size="sm" onclick={() => remove(link)} ariaLabel={t('declared.deleteAria', { host: link.host_id, nic: link.host_interface })}>{t('declared.delete')}</Button>
				</li>
			{:else}
				<li class="text-xs text-ink-2">{t('declared.empty')}</li>
			{/each}
		</ul>
	</section>
</PageShell>

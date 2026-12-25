<script module lang="ts">
	export interface VpnRelevance {
		/** The panel has something for this person to do or to manage. */
		shown: boolean;
		/** Instances in the viewer's open bookings that are only reachable through the VPN. */
		required: { id: string; name: string }[];
	}
</script>

<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Field, FormModal, Pill, TextInput } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-vpn';
	import { auth, canWrite } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { VpnGateway, VpnOverview, VpnResident } from '$lib/types/gpuVpn';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { vpnErrorText } from '$lib/utils/gpuVpnErrors';

	const BASE = '/api/v1/gpu-reservations';
	const MAX_PORTS = 10;
	const BUSY_POLL_MS = 5000;
	const IDLE_POLL_MS = 30_000;
	const id = $props.id();

	let { refreshKey = '', available = $bindable(false), privateOnlyAvailable = $bindable(false), relevance = $bindable(null) }: {
		/** Changes whenever the viewer's bookings change, so new or ended access shows without waiting for the timer. */
		refreshKey?: string;
		available?: boolean;
		/** Whether a manager may register an instance that has a private IP only. */
		privateOnlyAvailable?: boolean;
		/** What the page may say about the VPN before this panel is opened; null until the first answer. */
		relevance?: VpnRelevance | null;
	} = $props();

	let view = $state.raw<VpnOverview | null>(null);
	let stale = $state(false);
	let sending = $state(false);
	let error = $state('');
	let drafts = $state<Record<string, string[]>>({});
	let editing = $state.raw<VpnResident | null>(null);
	let editOpen = $state(false);
	let editEnabled = $state(false);
	let editPorts = $state('');
	let editError = $state('');

	interface Scope { key: string; controller: AbortController; read: number; timer?: ReturnType<typeof setTimeout> }
	let active: Scope | undefined;
	const scopeKey = $derived(sessionScopeKey($auth));

	$effect(() => {
		const scope: Scope = { key: scopeKey, controller: new AbortController(), read: 0 };
		active = scope;
		// Another person or project must never see what was loaded before.
		view = null;
		available = privateOnlyAvailable = false;
		relevance = null;
		stale = sending = editOpen = false;
		error = '';
		drafts = {};
		editing = null;
		if (scope.key) untrack(() => void refresh(scope));
		return () => { scope.controller.abort(); clearTimeout(scope.timer); };
	});

	let seenKey: string | undefined;
	$effect(() => {
		const key = refreshKey;
		if (seenKey !== undefined && seenKey !== key) untrack(() => void refresh());
		seenKey = key;
	});

	const bookable = $derived(view?.residents.filter(row => row.access) ?? []);
	const direct = $derived(bookable.filter(row => !row.enabled && row.ready));
	const unprepared = $derived(bookable.filter(row => row.enabled && !row.gateway_id));
	const gateways = $derived((view?.gateways ?? []).flatMap(gateway => {
		const residents = view!.residents.filter(row => row.gateway_id === gateway.gateway_id
			&& (row.access || gateway.profile?.resident_ids.includes(row.resident_id)));
		return residents.length ? [{ gateway, residents }] : [];
	}));
	const managed = $derived((view?.gateways ?? []).filter(gateway => view?.can_manage && (gateway.unused
		|| gateway.state === 'unsupported' || gateway.state === 'failed' || gateway.last_error_code)));
	const shown = $derived(Boolean(view
		&& (direct.length || unprepared.length || gateways.length || (view.can_manage && (view.residents.length || managed.length)))));

	function busy(overview: VpnOverview | null): boolean {
		return Boolean(overview && (
			overview.gateways.some(gateway => gateway.state === 'working' || gateway.state === 'deleting' || gateway.profile?.state === 'working')
			|| overview.residents.some(row => row.access && row.required && !row.gateway_id)));
	}

	async function refresh(scope = active): Promise<void> {
		const { token, projectId } = $auth;
		if (!scope || scope.controller.signal.aborted || !token || !projectId) return;
		clearTimeout(scope.timer);
		const read = ++scope.read;
		try {
			const next = await api.get<VpnOverview>(`${BASE}/vpn`, token, projectId, { signal: scope.controller.signal, refresh: true });
			if (scope.controller.signal.aborted || read !== scope.read) return;
			show(next);
		} catch {
			if (scope.controller.signal.aborted || read !== scope.read) return;
			// Before the first answer the feature simply stays hidden: bookings work without it.
			stale = view !== null;
			relevance ??= { shown: false, required: [] };
		} finally {
			if (!scope.controller.signal.aborted && read === scope.read) {
				scope.timer = setTimeout(() => void refresh(scope), busy(view) ? BUSY_POLL_MS : IDLE_POLL_MS);
			}
		}
	}

	function show(next: VpnOverview): void {
		// Waygate is off or cannot enforce destinations: hide everything.
		view = next.available ? next : null;
		available = Boolean(next.available);
		privateOnlyAvailable = available && Boolean(next.private_only_available);
		relevance = {
			// Bookings that are reachable directly need no VPN, so they alone do not open the tab.
			shown: Boolean(view) && (unprepared.length > 0 || gateways.length > 0 || next.can_manage && (next.residents.length > 0 || managed.length > 0)),
			required: view ? bookable.filter(row => row.required).map(row => ({ id: row.resident_id, name: row.name })) : [],
		};
		stale = false;
	}

	function messageOf(caught: unknown): string {
		return caught instanceof ApiError ? vpnErrorText(caught.message) : t('error.generic');
	}

	/** Every change answers with the new overview. Requests are never replayed on their own. */
	async function change(run: (token: string, projectId: string) => Promise<VpnOverview>, fail = (text: string) => { error = text; }): Promise<boolean> {
		const scope = active;
		const { token, projectId } = $auth;
		if (!scope || sending || !token || !projectId) return false;
		sending = true;
		error = '';
		try {
			const next = await run(token, projectId);
			if (scope.controller.signal.aborted) return false;
			scope.read += 1; // An older read must not overwrite this answer.
			show(next);
			return true;
		} catch (caught) {
			if (!scope.controller.signal.aborted) fail(messageOf(caught));
			return false;
		} finally {
			if (!scope.controller.signal.aborted) {
				sending = false;
				void refresh(scope);
			}
		}
	}

	const once = { replayOnUnauthorized: false } as const;
	const path = (gateway: VpnGateway, rest = '') => `${BASE}/vpn/gateways/${encodeURIComponent(gateway.gateway_id)}${rest}`;

	async function prepare(resident: VpnResident, replace = false): Promise<void> {
		if (replace && !(await confirmDialog(t('gateway.replaceConfirm'), { confirmLabel: t('gateway.replace') }))) return;
		await change((token, projectId) => api.post(`${BASE}/vpn/gateways`, { resident_id: resident.resident_id }, token, projectId, once));
	}

	function defaults(gateway: VpnGateway, residents: VpnResident[]): string[] {
		return gateway.profile?.resident_ids ?? residents.filter(row => row.required).map(row => row.resident_id);
	}

	function chosen(gateway: VpnGateway, residents: VpnResident[]): string[] {
		return drafts[gateway.gateway_id] ?? defaults(gateway, residents);
	}

	function changed(gateway: VpnGateway, residents: VpnResident[]): boolean {
		const current = gateway.profile?.resident_ids ?? [];
		const next = chosen(gateway, residents);
		return next.length !== current.length || next.some(key => !current.includes(key));
	}

	function toggle(gateway: VpnGateway, residents: VpnResident[], residentId: string): void {
		const current = chosen(gateway, residents);
		drafts[gateway.gateway_id] = current.includes(residentId)
			? current.filter(key => key !== residentId) : [...current, residentId];
	}

	async function apply(gateway: VpnGateway, residents: VpnResident[]): Promise<void> {
		const saved = await change((token, projectId) => api.put(path(gateway, '/profile'), { resident_ids: chosen(gateway, residents) }, token, projectId, once));
		if (saved) delete drafts[gateway.gateway_id];
	}

	async function reissue(gateway: VpnGateway): Promise<void> {
		if (!(await confirmDialog(t('profile.reissueConfirm'), { confirmLabel: t('profile.reissue') }))) return;
		await change((token, projectId) => api.post(path(gateway, '/profile/reissue'), {}, token, projectId, once));
	}

	/** The key goes straight from the answer into the saved file; it is never kept in component state. */
	async function download(gateway: VpnGateway): Promise<void> {
		const scope = active;
		const { token, projectId } = $auth;
		if (!scope || sending || !token || !projectId) return;
		sending = true;
		error = '';
		try {
			// Not tied to the component's lifetime: the only copy must still be saved after leaving the page.
			const file = await api.post<{ filename: string; config: string }>(path(gateway, '/profile/configuration'), {}, token, projectId,
				{ ...once, cache: 'no-store' });
			if (sessionScopeKey($auth) !== scope.key) return;
			const url = URL.createObjectURL(new Blob([file.config], { type: 'application/octet-stream' }));
			const link = document.createElement('a');
			link.href = url;
			link.download = file.filename;
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 1000);
		} catch (caught) {
			if (!scope.controller.signal.aborted) error = messageOf(caught);
		} finally {
			if (!scope.controller.signal.aborted) {
				sending = false;
				void refresh(scope);
			}
		}
	}

	async function remove(gateway: VpnGateway): Promise<void> {
		if (!(await confirmDialog(t('manage.removeConfirm'), { confirmLabel: t('manage.remove') }))) return;
		await change((token, projectId) => api.delete(path(gateway), token, projectId, once));
	}

	function edit(resident: VpnResident): void {
		editing = resident;
		editEnabled = resident.enabled;
		editPorts = resident.ports.filter(port => port !== 22).join(', ');
		editError = '';
		editOpen = true;
	}

	const parsedPorts = $derived.by(() => {
		const parts = editPorts.split(',').map(part => part.trim()).filter(Boolean);
		if (parts.some(part => !/^[0-9]{1,5}$/.test(part))) return null;
		const ports = [...new Set(parts.map(Number))];
		return ports.length <= MAX_PORTS && ports.every(port => port >= 1 && port <= 65535) ? ports : null;
	});

	async function saveSettings(): Promise<void> {
		const resident = editing;
		const ports = parsedPorts;
		if (!resident || !ports) return;
		// A private-only instance always uses the VPN; do not turn that into a manager's choice.
		const enabled = resident.required ? resident.manager_enabled : editEnabled;
		const saved = await change(
			(token, projectId) => api.put(`${BASE}/resident-instances/${encodeURIComponent(resident.resident_id)}/vpn`, { enabled, ports }, token, projectId, once),
			text => { editError = text; },
		);
		if (saved) editOpen = false;
	}

	const gatewayText = (gateway: VpnGateway): string => ({
		working: t('gateway.working'), action: t('gateway.action'), ready: '', unsupported: t('gateway.unsupported'),
		failed: t('gateway.failed'), deleting: t('gateway.deleting'),
	})[gateway.state];
	const bookingText = (row: VpnResident) => row.access === 'active' ? t('booking.active')
		: row.access ? t('booking.scheduled') : t('booking.none');
</script>

{#if shown && view}
	<section aria-labelledby={`${id}-title`} aria-busy={sending} class="min-w-0 space-y-4 rounded-lg border border-line bg-surface-base p-4 md:p-6">
		<div>
			<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('title')}</h2>
			<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('intro')}</p>
		</div>
		{#if stale}<Alert flat tone="warning">{t('error.load')}</Alert>{/if}
		{#if error}<Alert flat tone="danger">{error}</Alert>{/if}
		{#if direct.length}<p class="break-words text-sm text-ink-1">{t('direct', { names: direct.map(row => row.name).join(', ') })}</p>{/if}

		{#if unprepared.length}
			<ul role="list" class="divide-y divide-line">
				{#each unprepared as row (row.resident_id)}
					<li class="flex min-w-0 flex-wrap items-center justify-between gap-3 py-3">
						<div class="min-w-0">
							<p class="break-words font-medium text-ink-0">{row.name}</p>
							<p class="text-sm text-ink-2">{row.network_known ? t('gateway.notPrepared') : t('gateway.networkPending')}</p>
						</div>
						{#if row.network_known && $canWrite}
							<Button size="sm" disabled={sending} ariaLabel={`${t('gateway.prepare')} ${row.name}`} onclick={() => void prepare(row)}>{t('gateway.prepare')}</Button>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}

		{#each gateways as { gateway, residents } (gateway.gateway_id)}
			{@const profile = gateway.profile}
			<div class="min-w-0 space-y-3 border-t border-line pt-4">
				<fieldset class="min-w-0" disabled={sending || !$canWrite || gateway.state === 'deleting'}>
					<legend class="font-medium text-ink-0">{t('choose')}</legend>
					<ul role="list" class="divide-y divide-line">
						{#each residents as row (row.resident_id)}
							<li class="min-w-0 py-1">
								<label class="flex min-h-11 min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-0">
									<input type="checkbox" class="accent-accent" checked={chosen(gateway, residents).includes(row.resident_id)}
										onchange={() => toggle(gateway, residents, row.resident_id)} />
									<span class="min-w-0 break-words font-medium">{row.name}</span>
									<Pill tone={row.access === 'active' ? 'success' : 'neutral'}>{bookingText(row)}</Pill>
								</label>
								{#if row.ssh_command && gateway.state === 'ready'}<code class="block select-all break-all pb-2 text-sm text-ink-1">{row.ssh_command}</code>{/if}
							</li>
						{/each}
					</ul>
				</fieldset>
				{#if $canWrite && gateway.state !== 'deleting' && changed(gateway, residents)}
					<Button size="sm" variant="secondary" disabled={sending} onclick={() => void apply(gateway, residents)}>{t('apply')}</Button>
				{/if}

				{#if gateway.state !== 'ready'}
					<p class="text-sm text-ink-2" role="status">{gatewayText(gateway)}</p>
					{#if gateway.last_error_code && vpnErrorText(gateway.last_error_code) !== gatewayText(gateway)}
						<Alert flat tone="warning">{vpnErrorText(gateway.last_error_code)}</Alert>
					{/if}
					{#if $canWrite && gateway.state === 'action'}
						<Button size="sm" disabled={sending} onclick={() => void prepare(residents[0])}>{t('gateway.continue')}</Button>
					{/if}
				{:else if profile}
					{#if profile.last_error_code}<Alert flat tone="warning">{vpnErrorText(profile.last_error_code)}</Alert>{/if}
					{#if profile.state === 'working'}
						<p class="text-sm text-ink-2" role="status">{t('profile.working')}</p>
					{:else if profile.state === 'ready'}
						{#if profile.active}<Pill tone="success">{t('profile.open')}</Pill>
						{:else if residents.some(row => row.access === 'scheduled' && profile.resident_ids.includes(row.resident_id))}
							<p class="text-sm text-ink-2">{t('profile.closed')}</p>
						{/if}
						{#if profile.file_outdated}<Alert flat tone="warning">{t('profile.outdated')}</Alert>
						{:else if profile.downloaded}<p class="text-sm text-ink-2">{t('profile.downloaded')}</p>{/if}
						{#if profile.can_download}<p class="max-w-3xl text-sm text-ink-2">{t('profile.once')}</p>{/if}
						<p class="max-w-3xl text-sm text-ink-2">{t('profile.steps')}</p>
					{/if}
					{#if $canWrite}
						<div class="flex flex-wrap gap-2">
							{#if profile.can_download}<Button size="sm" disabled={sending || changed(gateway, residents)} onclick={() => void download(gateway)}>{t('profile.download')}</Button>{/if}
							{#if profile.downloaded || profile.state === 'blocked'}<Button size="sm" variant="secondary" disabled={sending} onclick={() => void reissue(gateway)}>{t('profile.reissue')}</Button>{/if}
						</div>
					{/if}
				{:else if !changed(gateway, residents)}
					<p class="text-sm text-ink-2" role="status">{t('profile.working')}</p>
				{/if}
			</div>
		{/each}

		{#if view.can_manage && (view.residents.length || managed.length)}
			<div class="min-w-0 border-t border-line pt-4">
				<h3 class="font-medium text-ink-0">{t('manage.title')}</h3>
				<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('manage.help')}</p>
				<ul role="list" class="mt-2 divide-y divide-line">
					{#each view.residents as row (row.resident_id)}
						<li class="flex min-w-0 flex-wrap items-center gap-3 py-2">
							<span class="min-w-0 break-words text-sm font-medium text-ink-0">{row.name}</span>
							<Pill tone={row.enabled ? 'info' : 'neutral'}>{row.required ? t('manage.required') : row.enabled ? t('manage.optional') : t('manage.direct')}</Pill>
							<span class="ms-auto flex flex-wrap gap-2">
								{#if row.enabled && row.network_known && !row.gateway_id && !row.access}
									<Button size="sm" variant="secondary" disabled={sending} ariaLabel={`${t('gateway.prepare')} ${row.name}`} onclick={() => void prepare(row)}>{t('gateway.prepare')}</Button>
								{/if}
								<Button size="sm" variant="secondary" disabled={sending} ariaLabel={t('manage.settingsFor', { name: row.name })} onclick={() => edit(row)}>{t('manage.settings')}</Button>
							</span>
						</li>
					{/each}
					{#each managed as gateway (gateway.gateway_id)}
						{@const resident = view.residents.find(row => row.gateway_id === gateway.gateway_id)}
						<li class="min-w-0 space-y-2 py-3">
							<p class="break-words text-sm text-ink-1">{gateway.unused ? t('manage.unused') : view.residents.filter(row => row.gateway_id === gateway.gateway_id).map(row => row.name).join(', ')}</p>
							{#if gatewayText(gateway)}<p class="text-sm text-ink-2">{gatewayText(gateway)}</p>{/if}
							{#if gateway.last_error_code && vpnErrorText(gateway.last_error_code) !== gatewayText(gateway)}<Alert flat tone="warning">{vpnErrorText(gateway.last_error_code)}</Alert>{/if}
							{#if resident && gateway.state === 'failed'}
								<Button size="sm" variant="danger-outline" disabled={sending} onclick={() => void prepare(resident, true)}>{t('gateway.replace')}</Button>
							{:else if gateway.state === 'unsupported' || (gateway.unused && gateway.state !== 'deleting') || (gateway.state === 'deleting' && gateway.last_error_code)}
								<Button size="sm" variant="danger-outline" disabled={sending} onclick={() => void remove(gateway)}>{t('manage.remove')}</Button>
							{/if}
						</li>
					{/each}
				</ul>
			</div>
		{/if}
	</section>

	{#if editing}
		<FormModal bind:open={editOpen} title={t('manage.settingsFor', { name: editing.name })} submitting={sending}>
			<div class="space-y-3">
				<label class="flex min-h-11 items-center gap-2 text-sm text-ink-0">
					<input type="checkbox" class="accent-accent" bind:checked={editEnabled} disabled={sending || editing.required} />{t('manage.enable')}
				</label>
				{#if editing.required}<p class="text-sm text-ink-2">{t('manage.enableRequired')}</p>{/if}
				<Field label={t('manage.ports')} for={`${id}-ports`} help={t('manage.portsHelp', { max: MAX_PORTS })}>
					<TextInput id={`${id}-ports`} bind:value={editPorts} autocomplete="off" disabled={sending} />
				</Field>
				{#if editError}<Alert flat tone="danger">{editError}</Alert>{/if}
			</div>
			{#snippet actions()}
				<Button variant="secondary" disabled={sending} onclick={() => { editOpen = false; }}>{tc('actions.cancel')}</Button>
				<Button disabled={sending || !parsedPorts} onclick={() => void saveSettings()}>{t('manage.save')}</Button>
			{/snippet}
		</FormModal>
	{/if}
{/if}

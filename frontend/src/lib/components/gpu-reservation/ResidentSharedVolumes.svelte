<script lang="ts">
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, ConfirmTextField, Field, FormModal, Pill, TextInput } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { intlLocale } from '$lib/i18n/runtime.svelte';

	interface Member {
		resident_id: string;
		resident_name: string;
		here: boolean;
		step: string;
		status: 'working' | 'ready' | 'error';
		leaving: boolean;
		home_path: string | null;
		last_error_code: string | null;
	}
	interface Volume {
		id: string;
		name: string;
		size_gb: number;
		is_owner: boolean;
		formatted: boolean;
		step: string;
		status: 'working' | 'ready' | 'error';
		last_error_code: string | null;
		members: Member[];
	}
	interface View {
		enabled: boolean;
		/** Afterglow can cut a stalled server off from the storage. Without that nothing new is allowed. */
		protected: boolean;
		node: { ready: boolean; status: 'none' | 'working' | 'ready' | 'error'; step: string | null; last_error_code: string | null };
		can_prepare: boolean;
		can_write: boolean;
		max_members: number;
		volumes: Volume[];
		/** Bookings that a restart would interrupt; the server names them to domain managers only. */
		affected: { id: string; user: string | null; starts_at: string; ends_at: string }[];
	}
	let { residentId, token, projectId }: { residentId: string; token: string; projectId: string } = $props();
	const id = $props.id();
	let view = $state<View | null>(null);
	let loadError = $state(false);
	let feedback = $state('');
	let dialog = $state<{ action: 'add' | 'remove' | 'prepare'; volume?: Volume } | null>(null);
	let open = $state(false);
	let name = $state('');
	let size = $state('');
	let restart = $state(false);
	let acknowledged = $state('');
	let sending = $state(false);
	let dialogError = $state('');
	// The commands of the guide use the first volume of the list, so that they can be copied as they are.
	const folder = $derived(`~/data/${view?.volumes[0]?.name ?? 'my-volume'}`);
	const ownFile = $derived(`python train.py > ${folder}/train-$(hostname).log`);
	const lockedFile = $derived(`cd ${folder}\ntouch result.lock\nflock result.lock sh -c 'echo "$(hostname) done" >> result.txt'`);
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	const affected = $derived(view?.affected ?? []);
	const usable = $derived(Boolean(view?.enabled && view.protected));
	// The consent is for exactly these bookings and is withdrawn when the list changes.
	const affectedKey = $derived(affected.map(row => row.id).join());
	const valid = $derived(dialog?.action === 'add'
		? /^[a-z0-9][a-z0-9_-]{0,47}$/.test(name) && /^\d+$/.test(size) && Number(size) > 0 && Number(size) <= 65_536
		: dialog?.action === 'remove' ? name === dialog.volume?.name : acknowledged === affectedKey);

	interface Scope { controller: AbortController; path: string; token: string; projectId: string;
		timer?: ReturnType<typeof setTimeout>; read: number }
	let active: Scope | undefined;

	$effect(() => {
		const scope: Scope = { controller: new AbortController(), token, projectId, read: 0,
			path: `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/shared-volumes` };
		active = scope;
		view = null;
		loadError = false;
		feedback = '';
		open = false;
		dialog = null;
		sending = false;
		void refresh(scope);
		return () => { scope.controller.abort(); clearTimeout(scope.timer); };
	});

	async function refresh(scope = active) {
		if (!scope || scope.controller.signal.aborted) return;
		clearTimeout(scope.timer);
		const read = ++scope.read;
		try {
			const data = await api.get<View>(scope.path, scope.token, scope.projectId, { signal: scope.controller.signal, refresh: true });
			if (scope.controller.signal.aborted || read !== scope.read) return;
			view = data;
			loadError = false;
		} catch {
			if (scope.controller.signal.aborted || read !== scope.read) return;
			loadError = true;
		} finally {
			if (!scope.controller.signal.aborted && read === scope.read) {
				const busy = view?.node.status === 'working' || view?.volumes.some(row => row.status === 'working'
					|| row.members.some(member => member.status === 'working' || member.leaving));
				scope.timer = setTimeout(() => { void refresh(scope); }, busy ? 4000 : 30000);
			}
		}
	}

	function errorText(code: string | null) {
		switch (code?.replace(/^gpu_(shared|resident)_volume_/, '')) {
			case 'gpu_resident_resize_in_progress': return t('resize.inProgress');
			case 'gpu_resident_external_unsupported': return t('shared.external');
			case 'disabled': return t('shared.errorDisabled');
			case 'fence_missing': return t('shared.errorProtection');
			case 'fencing': return t('shared.fencing');
			case 'fenced': return t('shared.fenced');
			case 'fence_unavailable': case 'fence_unknown_client': return t('shared.fenceUnproven');
			case 'peer_stalled': return t('shared.peerStalled');
			case 'server_off': return t('shared.serverOff');
			case 'guard_missing': return t('shared.guardMissing');
			case 'guard_failed': return t('shared.guardFailed');
			case 'client_unknown': return t('shared.clientUnknown');
			case 'peer_unguarded': return t('shared.peerUnguarded');
			case 'active_booking_required': return t('shared.booking');
			case 'not_prepared': return t('shared.errorNotPrepared');
			case 'kernel_needed': return t('shared.errorKernel');
			case 'unsupported_system': case 'no_kernel': return t('shared.errorSystem');
			case 'driver_mismatch': return t('shared.errorDriver');
			case 'restart_failed': return t('shared.errorRestart');
			case 'booking_confirmation': case 'booking_started': return t('shared.errorBookings');
			case 'outside_attachment': return t('shared.errorOutside');
			case 'not_empty': case 'not_ours': return t('shared.errorNotEmpty');
			case 'type': return t('shared.errorType');
			case 'peer_unreachable': case 'unknown_member': return t('shared.errorPeer');
			case 'no_connection': return t('shared.errorConnection');
			case 'other_network': return t('shared.errorNetwork');
			case 'address_unknown': return t('shared.errorAddressUnknown');
			case 'address_in_use': return t('shared.errorAddressInUse');
			case 'address_missing': return t('shared.errorAddressMissing');
			case 'address_pending': return t('shared.errorAddressPending');
			case 'peer_address_pending': return t('shared.errorPeerPending');
			case 'address_table': return t('shared.errorAddressTable');
			case 'in_use': return t('shared.errorInUse');
			case 'detached_outside': return t('shared.errorDetached');
			case 'member_limit': return t('shared.errorMemberLimit', { count: number.format(view?.max_members ?? 0) });
			case 'not_formatted': return t('shared.errorNotFormatted');
			case 'busy': return t('shared.errorBusy');
			case 'home_blocked': return t('volumes.homeBlocked');
			case 'quota': return t('volumes.quota');
			case 'quota_unavailable': return t('volumes.quotaUnavailable');
			case 'limit': return t('volumes.limit');
			case 'count_limit': return t('volumes.countLimit');
			case 'name_taken': return t('volumes.nameTaken');
			default: return t('volumes.failed');
		}
	}

	function stepText(volume: Volume, member?: Member) {
		const step = member && member.step !== 'wait' ? member.step : volume.step;
		switch (step.replace(/_pending$/, '')) {
			case 'create': return t('volumes.stepCreate');
			case 'delete': return t('volumes.stepDelete');
			case 'attach': return t('volumes.stepAttach');
			case 'identify': return t('shared.stepIdentify');
			case 'fence': case 'fenced': return t('shared.stepFence');
			case 'off': return t('shared.serverOff');
			case 'format': return t('shared.stepFormat');
			case 'mount': return t('shared.stepMount');
			case 'mounted': case 'unmount': return t('volumes.stepUnmount');
			case 'detach': return t('volumes.stepDetach');
			default: return '';
		}
	}

	function show(action: 'add' | 'remove' | 'prepare', volume?: Volume) {
		dialog = { action, volume };
		name = '';
		size = '';
		restart = false;
		acknowledged = '';
		dialogError = '';
		open = true;
		void refresh();
	}

	async function send(row?: Volume, action?: 'join' | 'leave') {
		const scope = active;
		if (!scope || sending || (!row && (!dialog || !valid))) return;
		sending = true;
		feedback = '';
		dialogError = '';
		const opts = { signal: scope.controller.signal, replayOnUnauthorized: false };
		const volumePath = (volume: Volume) => `${scope.path}/${encodeURIComponent(volume.id)}`;
		try {
			if (row) await api.post(`${volumePath(row)}/${action}`, {}, scope.token, scope.projectId, opts);
			else if (dialog?.action === 'add') await api.post(scope.path, { name, size_gb: Number(size) }, scope.token, scope.projectId, opts);
			else if (dialog?.action === 'prepare') await api.post(`${scope.path}/node`,
				{ allow_restart: restart, affected_ids: affected.map(item => item.id) }, scope.token, scope.projectId, opts);
			else if (dialog?.volume) await api.delete(volumePath(dialog.volume), scope.token, scope.projectId,
				{ ...opts, jsonBody: { confirmation: name } });
			if (scope.controller.signal.aborted) return;
			open = false;
			dialog = null;
			await refresh(scope);
		} catch (error) {
			if (scope.controller.signal.aborted) return;
			const text = errorText(error instanceof ApiError ? error.message : null);
			if (row) feedback = text;
			else dialogError = text;
			void refresh(scope);
		} finally {
			if (!scope.controller.signal.aborted) sending = false;
		}
	}

	const title = (action: 'add' | 'remove' | 'prepare') =>
		action === 'add' ? t('shared.add') : action === 'remove' ? t('shared.remove') : t('shared.prepare');
</script>

<!-- Switched off by default: say nothing about it unless a volume is left from before. -->
{#if view && (view.enabled || view.volumes.length)}
	{@const node = view.node}
	<!-- The person who has the volume mounted ends this state, so it is not only for managers. -->
	{@const pending = node.last_error_code === 'gpu_shared_volume_address_pending'}
	<section aria-labelledby={`${id}-title`}>
		<Card surface="base">
			<div class="flex flex-wrap items-start justify-between gap-3">
				<div class="min-w-0">
					<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('shared.title')}</h2>
					<p class="mt-1 text-sm text-ink-2">{t('shared.about')}</p>
				</div>
				<Button size="sm" disabled={!usable || !view.can_write || !node.ready || sending} onclick={() => show('add')}>{t('shared.add')}</Button>
			</div>
			<ul class="mt-2 list-disc space-y-1 ps-5 text-sm text-ink-1">
				<li>{t('shared.files')}</li>
				<li>{t('shared.risk')}</li>
			</ul>
			<p class="mt-2 text-sm"><a class="inline-flex min-h-11 items-center text-accent underline" href="/services/shared-storage/overview">{t('shared.learn')}</a></p>
			{#if view.enabled && !view.protected}<Alert tone="warning">{t('shared.errorProtection')}</Alert>{/if}
			<details class="mt-3 text-sm">
				<summary class="flex min-h-11 cursor-pointer items-center font-medium text-ink-0">{t('shared.guideTitle')}</summary>
				<ol class="list-decimal space-y-2 ps-5 text-ink-1">
					<li>{t('shared.guidePrepare', { prepare: t('shared.prepare') })}</li>
					<li>{t('shared.guideCreate', { add: t('shared.add') })}</li>
					<li>{t('shared.guideJoin', { join: t('shared.join') })}</li>
					<li>{t('shared.guideUse')}
						<pre class="mt-1 whitespace-pre-wrap [overflow-wrap:anywhere] bg-surface-sunken p-3 font-mono text-sm"><code>{ownFile}</code></pre></li>
					<li>{t('shared.guideLock')}
						<pre class="mt-1 whitespace-pre-wrap [overflow-wrap:anywhere] bg-surface-sunken p-3 font-mono text-sm"><code>{lockedFile}</code></pre></li>
					<li>{t('shared.guideFinish', { leave: t('shared.leave'), join: t('shared.join') })}</li>
					<li>{t('shared.guideRemove', { remove: t('shared.remove') })}</li>
				</ol>
			</details>
			<div class="mt-3 flex flex-wrap items-center gap-2 text-sm" role="status">
				<Pill tone={node.ready ? 'success' : node.status === 'error' && !pending ? 'danger' : 'neutral'}>
					{node.ready ? t('volumes.ready') : node.status === 'working' ? t('volumes.working') : node.status === 'error' && !pending ? t('volumes.error') : t('shared.notReady')}
				</Pill>
				{#if !pending}<span class="min-w-0">
					{node.ready ? t('shared.nodeReady')
						: node.status === 'working' ? (node.step?.startsWith('restart') ? t('shared.nodeRestarting') : t('shared.nodeWorking'))
						: view.can_prepare ? t('shared.nodeNone') : t('shared.askManager')}
				</span>{/if}
				{#if view.can_prepare && usable && !pending && !node.ready && node.status !== 'working'}
					<Button size="sm" variant="secondary" disabled={sending} onclick={() => show('prepare')}>{t('shared.prepare')}</Button>
				{/if}
			</div>
			{#if node.last_error_code && (view.can_prepare || pending)}<Alert tone={pending ? 'warning' : 'danger'}>{errorText(node.last_error_code)}</Alert>{/if}
			{#if view.enabled && node.ready && !view.can_write}<p class="mt-2 text-sm text-ink-2">{t('shared.booking')}</p>{/if}
			{#if loadError}<Alert tone="warning">{t('volumes.loadFailed')}</Alert>{/if}
			{#if feedback}<Alert tone="danger">{feedback}</Alert>{/if}
			{#if !view.volumes.length}
				<p class="mt-4 text-sm text-ink-2">{t('shared.empty')}</p>
			{:else}
				<ul class="mt-3 divide-y divide-line" role="list">
					{#each view.volumes as row (row.id)}
						{@const here = row.members.find(member => member.here)}
						{@const mounted = here?.step === 'mounted' && !here.leaving}
						{@const failed = row.status === 'error' || here?.step === 'left'}
						{@const working = !failed && !mounted && (row.status === 'working' || Boolean(here))}
						{@const code = row.last_error_code ?? here?.last_error_code ?? null}
						{@const others = row.members.filter(member => member.step !== 'left').map(member => member.resident_name)}
						<li class="min-w-0 space-y-2 py-3">
							<div class="flex flex-wrap items-center gap-2">
								<strong class="min-w-0 break-all">{row.name}</strong>
								<span class="text-sm text-ink-2">{t('row.disk', { value: number.format(row.size_gb) })}</span>
								{#if mounted || failed || working}
									<Pill tone={mounted ? 'success' : failed ? 'danger' : 'neutral'}>
										{mounted ? t('volumes.ready') : failed ? t('volumes.error') : t('volumes.working')}
									</Pill>
								{/if}
							</div>
							<p class="break-words text-sm text-ink-2">
								{others.length ? t('shared.members', { names: new Intl.ListFormat(intlLocale()).format(others) }) : t('shared.noMembers')}
							</p>
							{#if working}<p class="text-sm text-ink-2" role="status">{stepText(row, here)}</p>{/if}
							{#if code}<Alert tone={failed ? 'danger' : 'warning'}>{errorText(code)}</Alert>{/if}
							{#if mounted && here?.home_path}<code class="block min-w-0 break-all text-sm">{here.home_path}</code>{/if}
							<div class="flex flex-wrap gap-2">
								{#if usable && row.is_owner && row.status === 'ready' && view.can_write && node.ready && (!here || here.step === 'left')}
									<Button size="sm" variant="secondary" disabled={sending} onclick={() => send(row, 'join')}>{t('shared.join')}</Button>
								{/if}
								{#if here && here.step !== 'left' && !here.leaving}
									<Button size="sm" variant="secondary" disabled={sending} onclick={() => send(row, 'leave')}>{t('shared.leave')}</Button>
								{/if}
								{#if !others.length && row.status !== 'working'}
									<Button size="sm" variant="danger-outline" disabled={sending} onclick={() => show('remove', row)}>{t('shared.remove')}</Button>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
			{/if}
		</Card>
	</section>
{/if}

{#if dialog}
	{@const action = dialog.action}
	<FormModal bind:open title={title(action)} submitting={sending}>
		<div class="space-y-3">
			{#if action === 'prepare'}
				<p class="text-sm text-ink-1">{t('shared.prepareAbout')}</p>
				<label class="flex min-h-11 items-start gap-2 text-sm">
					<input type="checkbox" class="mt-1 shrink-0" bind:checked={restart} disabled={sending} />
					{t('shared.allowRestart')}
				</label>
				{#if affected.length}
					<Alert tone="danger" title={t('resize.affected', { count: affected.length })}>
						<ul class="space-y-2" role="list">
							{#each affected as row (row.id)}
								<li class="min-w-0">
									<span class="break-words font-medium">{row.user ?? '—'}</span>
									<span class="block text-sm"><time datetime={row.starts_at}>{date.format(new Date(row.starts_at))}</time> – <time datetime={row.ends_at}>{date.format(new Date(row.ends_at))}</time></span>
								</li>
							{/each}
						</ul>
						<label class="mt-3 flex min-h-11 items-start gap-2 text-sm">
							<input type="checkbox" class="mt-1 shrink-0" checked={acknowledged === affectedKey} disabled={sending}
								onchange={(event) => { acknowledged = event.currentTarget.checked ? affectedKey : ''; }} />
							{t('resize.acknowledge')}
						</label>
					</Alert>
				{:else}
					<p class="text-sm text-ink-2">{t('resize.noAffected')}</p>
				{/if}
			{:else if action === 'remove'}
				<Alert tone="danger">{t('volumes.removeWarning', { name: dialog.volume?.name ?? '' })}</Alert>
				<ConfirmTextField id={`${id}-name`} expected={dialog.volume?.name ?? ''} bind:value={name} label={t('volumes.confirmation')} disabled={sending} />
			{:else}
				<Field label={t('volumes.name')} for={`${id}-name`} help={t('volumes.nameRules')}>
					<TextInput id={`${id}-name`} bind:value={name} maxlength={48} disabled={sending} />
				</Field>
				<Field label={t('volumes.size')} for={`${id}-size`}>
					<TextInput id={`${id}-size`} bind:value={size} inputmode="numeric" disabled={sending} />
				</Field>
			{/if}
			{#if dialogError}<Alert tone="danger">{dialogError}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { open = false; }}>{tc('actions.cancel')}</Button>
			<Button variant={action === 'remove' || (action === 'prepare' && restart) ? 'danger' : 'primary'} disabled={!valid || sending} onclick={() => send()}>{title(action)}</Button>
		{/snippet}
	</FormModal>
{/if}

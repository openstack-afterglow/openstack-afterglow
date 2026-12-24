<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, Field, FormModal, Pill, SelectInput, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import StepProgress from '$lib/components/ui/StepProgress.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { reservationStatusLabel, residentResizeErrorText } from '$lib/utils/residentStatus';

	interface Size { name: string; vcpus: number; ram_mb: number }
	interface Flavor extends Size { id: string; selectable: boolean }
	interface Affected { id: string; user: string | null; status: string; starts_at: string; ends_at: string }
	interface Operation {
		id: string;
		step: string;
		status: 'working' | 'succeeded' | 'restored' | 'failed' | 'attention';
		error_code: string | null;
		restoring: boolean;
		target: Size;
		previous: Size;
		started_at: string;
	}
	interface View { operation: Operation | null; can_start: boolean; confirmation_name: string; affected: Affected[] }

	let { residentId, token, projectId, onchanged }: {
		residentId: string;
		token: string;
		projectId: string;
		/** The instance stopped, came back or has another server or size now. */
		onchanged?: () => void;
	} = $props();
	const id = $props.id();
	let view = $state.raw<View | null>(null);
	let options = $state.raw<{ current: Size; flavors: Flavor[] } | null>(null);
	let loadError = $state(false);
	let optionsError = $state('');
	let open = $state(false);
	let flavorId = $state('');
	let name = $state('');
	let acknowledged = $state('');
	let sending = $state(false);
	let error = $state('');

	const number = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 3 }));
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	const operation = $derived(view?.operation ?? null);
	const affected = $derived(view?.affected ?? []);
	// The confirmation is for exactly these bookings: it is withdrawn when the list changes while the dialog is open.
	const affectedKey = $derived(affected.map(row => row.id).join());
	const valid = $derived(Boolean(view?.can_start && options?.flavors.some(row => row.id === flavorId && row.selectable)
		&& name === view.confirmation_name && acknowledged === affectedKey));
	const steps = $derived([
		{ id: 'check', label: t('resize.stepCheck') },
		{ id: 'stop', label: t('resize.stepStop') },
		{ id: 'remove', label: t('resize.stepRemove') },
		{ id: 'create', label: t('resize.stepCreate') },
		{ id: 'verify', label: t('resize.stepVerify') },
	]);

	interface Scope { controller: AbortController; path: string; token: string; projectId: string;
		timer?: ReturnType<typeof setTimeout>; read: number }
	let active: Scope | undefined;

	$effect(() => {
		const scope: Scope = { controller: new AbortController(), token, projectId, read: 0,
			path: `/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(residentId)}/resize` };
		active = scope;
		view = null;
		options = null;
		loadError = false;
		open = false;
		sending = false;
		error = '';
		void refresh(scope);
		return () => { scope.controller.abort(); clearTimeout(scope.timer); };
	});

	function publish(next: View): void {
		const before = untrack(() => view);
		view = next;
		// The page shows the status, server and size of the resident, which change with the operation.
		if (before && (before.operation?.id !== next.operation?.id || before.operation?.status !== next.operation?.status)) onchanged?.();
	}

	async function refresh(scope = active): Promise<void> {
		if (!scope || scope.controller.signal.aborted) return;
		clearTimeout(scope.timer);
		const read = ++scope.read;
		const stale = () => scope.controller.signal.aborted || read !== scope.read;
		try {
			const next = await api.get<View>(scope.path, scope.token, scope.projectId, { signal: scope.controller.signal, refresh: true });
			if (stale()) return;
			loadError = false;
			publish(next);
		} catch {
			if (!stale()) loadError = true;
		} finally {
			if (!stale()) scope.timer = setTimeout(() => { void refresh(scope); }, view?.operation?.status === 'working' ? 4000 : 30000);
		}
	}

	async function show(): Promise<void> {
		const scope = active;
		if (!scope) return;
		flavorId = '';
		name = '';
		acknowledged = '';
		error = '';
		optionsError = '';
		options = null;
		open = true;
		void refresh(scope);
		try {
			const next = await api.get<{ current: Size; flavors: Flavor[] }>(`${scope.path}/flavors`, scope.token, scope.projectId,
				{ signal: scope.controller.signal, refresh: true });
			if (!scope.controller.signal.aborted) options = next;
		} catch (caught) {
			if (!scope.controller.signal.aborted) optionsError = residentResizeErrorText(caught instanceof ApiError ? caught.message : null);
		}
	}

	async function send(path: string, body: object): Promise<void> {
		const scope = active;
		if (!scope || !view || sending) return;
		sending = true;
		error = '';
		try {
			const next = await api.post<Operation>(`${scope.path}${path}`, body, scope.token, scope.projectId,
				{ signal: scope.controller.signal, replayOnUnauthorized: false });
			if (scope.controller.signal.aborted) return;
			open = false;
			publish({ ...view, operation: next, can_start: false });
		} catch (caught) {
			if (!scope.controller.signal.aborted) error = residentResizeErrorText(caught instanceof ApiError ? caught.message : null);
		} finally {
			if (!scope.controller.signal.aborted) sending = false;
		}
		// After a lost reply this shows whether the change was accepted.
		await refresh(scope);
	}

	function start(): void {
		if (valid) void send('', { flavor_id: flavorId, confirmation: name, affected_ids: affected.map(row => row.id) });
	}

	function sizeText(size: Size): string {
		return `${t('row.cpu', { value: number.format(size.vcpus) })} · ${t('row.ram', { value: number.format(size.ram_mb / 1024) })}`;
	}

	function stage(step: string): string {
		switch (step) {
			case 'preflight': case 'prepare': return 'check';
			case 'stop': return 'stop';
			case 'release': case 'delete': case 'deleting': return 'remove';
			case 'verify': return 'verify';
			default: return 'create';
		}
	}

	const working = $derived(operation?.status === 'working');
	$effect(() => { if (working) open = false; });
</script>

<section aria-labelledby={`${id}-title`}>
	<Card surface="base">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="min-w-0">
				<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('resize.title')}</h2>
				<p class="mt-1 text-sm text-ink-2">{t('resize.description')}</p>
			</div>
			<Button size="sm" disabled={!view?.can_start || sending} onclick={() => void show()}>{t('resize.action')}</Button>
		</div>
		{#if loadError}
			<Alert tone="warning" class="mt-3">
				{t('resize.loadFailed')}
				{#snippet actions()}<Button variant="secondary" onclick={() => refresh()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#if !view && !loadError}
			<LoadingState variant="section" />
		{:else if operation}
			{@const sizes = { previous: sizeText(operation.previous), target: sizeText(operation.target) }}
			<div class="mt-4 min-w-0 space-y-3">
				{#if working}
					<p class="text-sm text-ink-1">{t('resize.working', sizes)}</p>
					{#if operation.step === 'resume'}
						<Alert tone="warning">{t('resize.resuming')}</Alert>
					{:else}
						{#if operation.restoring}<Alert tone="warning">{t('resize.restoring')}</Alert>{/if}
						<StepProgress {steps} current={stage(operation.step)} label={t('resize.progress')} />
					{/if}
				{:else if operation.status === 'attention'}
					<Alert tone="danger">
						<p>{t('resize.attention')}</p>
						{#if operation.error_code}<p class="mt-1">{residentResizeErrorText(operation.error_code)}</p>{/if}
						{#snippet actions()}<Button variant="secondary" disabled={sending} onclick={() => void send('/retry', {})}>{t('resize.retry')}</Button>{/snippet}
					</Alert>
					{#if error && !open}<Alert tone="danger">{error}</Alert>{/if}
				{:else if operation.status === 'succeeded'}
					<p class="text-sm text-ink-2">{t('resize.succeeded', sizes)} <time datetime={operation.started_at}>{date.format(new Date(operation.started_at))}</time></p>
				{:else}
					<Alert tone="warning">
						<p>{operation.status === 'restored' ? t('resize.restored', sizes) : t('resize.failed', sizes)} <time datetime={operation.started_at}>{date.format(new Date(operation.started_at))}</time></p>
						{#if operation.error_code}<p class="mt-1">{residentResizeErrorText(operation.error_code)}</p>{/if}
					</Alert>
				{/if}
			</div>
		{/if}
		{#if view && !view.can_start && !working && operation?.status !== 'attention'}
			<p class="mt-3 text-sm text-ink-2">{t('resize.unavailable')}</p>
		{/if}
	</Card>
</section>

{#if view}
	<FormModal bind:open title={t('resize.action')} submitting={sending}>
		<div class="space-y-4">
			{#if affected.length}
				<Alert tone="danger" title={t('resize.affected', { count: affected.length })}>
					<ul class="space-y-2" role="list">
						{#each affected as row (row.id)}
							<li class="min-w-0">
								<span class="break-words font-medium">{row.user ?? '—'}</span>
								<Pill tone={row.status === 'active' ? 'success' : 'neutral'}>{reservationStatusLabel(row.status)}</Pill>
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
			<p class="text-sm text-ink-1">{t('resize.keeps')}</p>
			{#if optionsError}
				<Alert tone="danger">{optionsError}</Alert>
			{:else if !options}
				<LoadingState variant="section" />
			{:else}
				<p class="text-sm text-ink-2">{t('resize.current', { size: sizeText(options.current) })}</p>
				{#if options.flavors.length}
					<Field label={t('resize.size')} for={`${id}-size`} required>
						<SelectInput id={`${id}-size`} bind:value={flavorId} required disabled={sending}>
							<option value="" disabled>{t('resize.selectSize')}</option>
							{#each options.flavors as row (row.id)}
								<option value={row.id} disabled={!row.selectable}>{row.selectable ? sizeText(row) : t('resize.blockedSize', { size: sizeText(row) })}</option>
							{/each}
						</SelectInput>
					</Field>
					<Field label={t('resize.confirmation', { name: view.confirmation_name })} for={`${id}-name`} required>
						<TextInput id={`${id}-name`} bind:value={name} maxlength={255} autocomplete="off" disabled={sending} />
					</Field>
				{:else}
					<Alert tone="warning">{t('resize.noSizes')}</Alert>
				{/if}
			{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { open = false; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={!valid || sending} onclick={start}>{t('resize.start')}</Button>
		{/snippet}
	</FormModal>
{/if}

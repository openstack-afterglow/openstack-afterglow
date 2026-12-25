<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, ConfirmTextField, FormModal, Pill } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import StepProgress from '$lib/components/ui/StepProgress.svelte';
	import ComputeQuantities from '$lib/components/wizard/ComputeQuantities.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { checkResidentSize, type ComputeSize, type ResidentSizeOptions, type SizeProblem } from '$lib/utils/residentSize';
	import { reservationStatusLabel, residentResizeErrorText } from '$lib/utils/residentStatus';

	interface Affected { id: string; user: string | null; status: string; starts_at: string; ends_at: string }
	interface Operation {
		id: string;
		step: string;
		status: 'working' | 'succeeded' | 'restored' | 'failed' | 'attention';
		error_code: string | null;
		restoring: boolean;
		target: ComputeSize;
		previous: ComputeSize;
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
	const PREPARING = 'gpu_resident_resize_preparing';
	// The server waits for a new size itself, so a few requests cover several minutes.
	const PREPARE_ATTEMPTS = 5;
	let view = $state.raw<View | null>(null);
	let options = $state.raw<ResidentSizeOptions | null>(null);
	let loadError = $state(false);
	let optionsError = $state('');
	let open = $state(false);
	let size = $state.raw<ComputeSize>({ vcpus: 0, ram_mb: 0 });
	let pending = $state({ vcpus: false, ram_mb: false });
	let opened = $state(0);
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
	const check = $derived(options && checkResidentSize(options, size));
	const unchecked = $derived(options?.status === 'unavailable');
	const gpuName = $derived(options?.gpu_profiles.find(row => row.id === options?.current.gpu_profile_id)?.name ?? options?.current.gpu_profile_id ?? '');
	const valid = $derived(Boolean(view?.can_start && check?.changed && check.available && !pending.vcpus && !pending.ram_mb
		&& name === view.confirmation_name && acknowledged === affectedKey));
	const steps = $derived([
		{ id: 'check', label: t('resize.stepCheck') },
		{ id: 'stop', label: t('resize.stepStop') },
		{ id: 'remove', label: t('resize.stepRemove') },
		{ id: 'create', label: t('resize.stepCreate') },
		{ id: 'verify', label: t('resize.stepVerify') },
	]);

	interface Scope { controller: AbortController; path: string; token: string; projectId: string;
		timer?: ReturnType<typeof setTimeout>; read: number; optionsRead: number }
	let active: Scope | undefined;

	$effect(() => {
		const scope: Scope = { controller: new AbortController(), token, projectId, read: 0, optionsRead: 0,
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
		name = '';
		acknowledged = '';
		error = '';
		optionsError = '';
		options = null;
		pending = { vcpus: false, ram_mb: false };
		opened += 1;
		open = true;
		void refresh(scope);
		await loadOptions(scope);
	}

	async function loadOptions(scope: Scope): Promise<void> {
		const read = ++scope.optionsRead;
		const stale = () => scope.controller.signal.aborted || read !== scope.optionsRead;
		try {
			const next = await api.get<ResidentSizeOptions>(`${scope.path}/composer-options`, scope.token, scope.projectId,
				{ signal: scope.controller.signal, cache: 'no-store', timeoutMs: 60_000 });
			if (stale()) return;
			// The present size is where the choice starts. A choice that was already made is kept.
			if (!options) size = { vcpus: next.current.vcpus, ram_mb: next.current.ram_mb };
			options = next;
			optionsError = '';
		} catch (caught) {
			// A failed reload keeps what is shown; the server checks the size again anyway.
			if (!stale() && !options) optionsError = residentResizeErrorText(caught instanceof ApiError ? caught.message : null);
		}
	}

	/** Posts again while the server is still preparing the size. Nothing has happened to the instance until it accepts. */
	async function post(scope: Scope, path: string, body: object): Promise<Operation> {
		for (let attempt = 1; ; attempt += 1) {
			try {
				return await api.post<Operation>(`${scope.path}${path}`, body, scope.token, scope.projectId,
					{ signal: scope.controller.signal, replayOnUnauthorized: false, timeoutMs: 120_000 });
			} catch (caught) {
				if (!(caught instanceof ApiError) || caught.message !== PREPARING || attempt === PREPARE_ATTEMPTS) throw caught;
			}
			await new Promise(resolve => setTimeout(resolve, 3000));
			scope.controller.signal.throwIfAborted();
		}
	}

	async function send(path: string, body: object): Promise<void> {
		const scope = active;
		if (!scope || !view || sending) return;
		sending = true;
		error = '';
		try {
			const next = await post(scope, path, body);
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
		// The quota or the hosts may have changed, which is why it was refused.
		if (open && !scope.controller.signal.aborted) await loadOptions(scope);
	}

	function start(): void {
		if (valid) void send('', { vcpus: size.vcpus, ram_mb: size.ram_mb, confirmation: name, affected_ids: affected.map(row => row.id) });
	}

	const cpuText = (value: number) => t('row.cpu', { value: number.format(value) });
	const memoryText = (value: number) => `${number.format(value / 1024)} GiB`;

	function sizeText(value: ComputeSize): string {
		return `${cpuText(value.vcpus)} · ${t('row.ram', { value: number.format(value.ram_mb / 1024) })}`;
	}

	function reason(axis: keyof ComputeSize): string | undefined {
		const problem: SizeProblem | undefined = check?.problems[axis];
		const text = axis === 'vcpus' ? cpuText : memoryText;
		switch (problem?.kind) {
			case 'keep': return t('resize.reasonKeep', { value: text(options!.current[axis]) });
			case 'step': return t('resize.reasonStep');
			case 'quota': return t('resize.reasonQuota', { max: text(problem.max) });
			case 'host': return t('resize.reasonHost', { min: text(problem.min), max: text(problem.max) });
			case 'together': return problem.max === null ? t('resize.errorCapacity') : t('resize.reasonTogether', { max: text(problem.max) });
			case 'none': return t('resize.noSizes');
		}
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
				<table class="sizes">
					<thead>
						<tr><th scope="col"><span class="sr-only">{t('resize.resource')}</span></th><th scope="col">{t('resize.now')}</th><th scope="col">{t('resize.next')}</th></tr>
					</thead>
					<tbody>
						<tr>
							<th scope="row">vCPU</th>
							<td>{number.format(options.current.vcpus)}</td>
							<td class:changed={size.vcpus !== options.current.vcpus}>{pending.vcpus ? '—' : number.format(size.vcpus)}</td>
						</tr>
						<tr>
							<th scope="row">{t('resize.memory')}</th>
							<td>{memoryText(options.current.ram_mb)}</td>
							<td class:changed={size.ram_mb !== options.current.ram_mb}>{pending.ram_mb ? '—' : memoryText(size.ram_mb)}</td>
						</tr>
						<tr>
							<th scope="row">{t('resize.gpuFixed')}</th>
							<td colspan="2" class="break-words">{t('row.gpu', { profile: gpuName, count: options.current.gpu_count })}</td>
						</tr>
					</tbody>
				</table>
				{#if unchecked}
					<Alert tone="warning">
						{t('resize.errorUnchecked')}
						{#snippet actions()}<Button variant="secondary" disabled={sending} onclick={() => { if (active) void loadOptions(active); }}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
					</Alert>
				{:else}
					<div class="space-y-4">
						<ComputeQuantities {id} vcpus={size.vcpus} ramMb={size.ram_mb} choices={check?.choices ?? null} current={options.current} disabled={sending}
							cpuInvalid={Boolean(check?.problems.vcpus)} ramInvalid={Boolean(check?.problems.ram_mb)} cpuReason={reason('vcpus')} ramReason={reason('ram_mb')}
							stepReason={t('resize.reasonStep')} resetKey={opened} bind:cpuPending={pending.vcpus} bind:ramPending={pending.ram_mb}
							onvcpus={value => { if (!Number.isNaN(value)) size = { ...size, vcpus: value }; }}
							onram={value => { if (!Number.isNaN(value)) size = { ...size, ram_mb: value }; }} />
					</div>
					{#if options.quota && (options.quota.vcpus !== null || options.quota.ram_mb !== null)}
						<p class="text-sm text-ink-2">{t('resize.quotaLimit', {
							vcpus: options.quota.vcpus === null ? `vCPU ${t('resize.unlimited')}` : cpuText(options.quota.vcpus),
							ram: options.quota.ram_mb === null ? t('resize.unlimited') : memoryText(options.quota.ram_mb),
						})}</p>
					{/if}
					{#if !check?.changed && options.status !== 'available'}
						<Alert tone="warning">{t('resize.noSizes')}</Alert>
					{/if}
					<ConfirmTextField id={`${id}-name`} expected={view.confirmation_name} bind:value={name} disabled={sending} />
				{/if}
			{/if}
			{#if sending}<p class="text-sm text-ink-1" role="status">{t('resize.preparing')}</p>{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</div>
		{#snippet actions()}
			<Button variant="secondary" disabled={sending} onclick={() => { open = false; }}>{tc('actions.cancel')}</Button>
			<Button variant="danger" disabled={!valid || sending} onclick={start}>{t('resize.start')}</Button>
		{/snippet}
	</FormModal>
{/if}

<style>
	.sizes { width: 100%; border-collapse: collapse; font-size: var(--type-body); }
	.sizes th, .sizes td { padding: 0.375rem 0.5rem; border-bottom: 1px solid var(--color-line); text-align: start; font-variant-numeric: tabular-nums; }
	.sizes th { color: var(--color-ink-2); font-weight: 500; }
	.sizes td { color: var(--color-ink-1); }
	.sizes .changed { color: var(--color-ink-0); font-weight: 600; }
</style>

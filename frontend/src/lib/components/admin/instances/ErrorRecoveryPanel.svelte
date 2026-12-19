<script lang="ts">
	import { untrack } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import { instanceRecoveryApi } from '$lib/api/instanceRecovery';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import { t } from '$lib/i18n/ns/admin-compute';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth } from '$lib/stores/auth';
	import type { ErrorRecoveryItem, RecoveryAttempt } from '$lib/types/adminInstance';
	import { checkLabel, scenarioLabel } from './recoveryLabels';

	interface Props {
		/** Opens the single-instance analysis and confirmation dialog. */
		onInspect: (item: { id: string; name: string }) => void;
		/** Called after a batch run so the inventory reflects new Nova states. */
		onChanged?: () => void;
		/** Increment to re-diagnose after an external recovery (for example the dialog closing). */
		reloadKey?: number;
	}

	let { onInspect, onChanged, reloadKey = 0 }: Props = $props();
	const uid = $props.id();
	const token = $derived($auth.token);
	const projectId = $derived($auth.projectId ?? undefined);

	type Progress = 'pending' | 'running' | 'recovered' | 'observed' | 'failed' | 'skipped';
	let expanded = $state(false);
	let loading = $state(false);
	let loadFailed = $state(false);
	let items = $state.raw<ErrorRecoveryItem[]>([]);
	let truncated = $state(false);
	let historyAvailable = $state(true);
	let history = $state.raw<Record<string, RecoveryAttempt[] | 'loading' | 'failed'>>({});
	let progress = $state.raw<Record<string, Progress>>({});
	let running = $state(false);
	let acknowledged = $state(false);
	let controller: AbortController | null = null;

	const executable = $derived(items.filter(item => item.auto_executable && item.plan_fingerprint));
	const processed = $derived(Object.values(progress).filter(state => state !== 'pending' && state !== 'running').length);
	const dateFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'short', timeStyle: 'medium' }));
	const progressLabels = $derived<Record<Progress, string>>({
		pending: t('instances.errorRecovery.progress.pending'),
		running: t('instances.errorRecovery.progress.running'),
		recovered: t('instances.errorRecovery.progress.recovered'),
		observed: t('instances.errorRecovery.progress.observed'),
		failed: t('instances.errorRecovery.progress.failed'),
		skipped: t('instances.errorRecovery.progress.skipped'),
	});
	const progressTones: Record<Progress, 'neutral' | 'info' | 'success' | 'warning' | 'danger'> = {
		pending: 'neutral', running: 'info', recovered: 'success', observed: 'warning', failed: 'danger', skipped: 'neutral',
	};

	function attemptLabel(attempt: RecoveryAttempt): string {
		if (attempt.status === 'success') return t('instances.errorRecovery.attempt.success');
		if (attempt.status === 'failed') return t('instances.errorRecovery.attempt.failed');
		return t('instances.errorRecovery.attempt.observed');
	}

	function attemptTone(attempt: RecoveryAttempt) {
		return attempt.status === 'success' ? 'success' : attempt.status === 'failed' ? 'danger' : 'warning';
	}

	function when(value: string): string {
		const parsed = Date.parse(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`);
		return Number.isFinite(parsed) ? dateFormat.format(parsed) : value;
	}

	async function load() {
		const requestToken = untrack(() => token);
		if (!requestToken || running) return;
		controller?.abort();
		const active = new AbortController();
		controller = active;
		loading = true;
		loadFailed = false;
		try {
			const result = await instanceRecoveryApi.listErrors({ token: requestToken, projectId, signal: active.signal });
			if (active.signal.aborted) return;
			items = result.items;
			truncated = result.truncated;
			historyAvailable = result.history_available;
			history = {};
			progress = {};
		} catch {
			if (!active.signal.aborted) loadFailed = true;
		} finally {
			if (controller === active) loading = false;
		}
	}

	async function toggleHistory(id: string) {
		if (history[id] && history[id] !== 'failed') {
			const { [id]: _removed, ...rest } = history;
			history = rest;
			return;
		}
		if (!token) return;
		history = { ...history, [id]: 'loading' };
		try {
			const result = await instanceRecoveryApi.history(id, { token, projectId, signal: AbortSignal.timeout(15_000) });
			history = { ...history, [id]: result.items };
		} catch {
			history = { ...history, [id]: 'failed' };
		}
	}

	async function runAll() {
		const targets = executable;
		if (!acknowledged || running || !token || targets.length === 0) return;
		running = true;
		const active = new AbortController();
		controller = active;
		progress = Object.fromEntries(targets.map(item => [item.id, 'pending' as Progress]));
		// Sequential on purpose: each request is re-analyzed, locked and audited server-side.
		for (const item of targets) {
			if (active.signal.aborted) break;
			progress = { ...progress, [item.id]: 'running' };
			let outcome: Progress;
			try {
				const result = await instanceRecoveryApi.execute(item.id, { plan_fingerprint: item.plan_fingerprint! }, {
					token, projectId, signal: active.signal,
				});
				outcome = result.recovered ? 'recovered'
					: !result.executed && !result.unconfirmed_action ? 'failed'
					: result.observation_terminal && result.observed_status === 'ERROR' ? 'failed' : 'observed';
			} catch (error) {
				if (active.signal.aborted) {
					progress = { ...progress, [item.id]: 'pending' };
					break;
				}
				// A changed plan or concurrent recovery sends nothing; it is skipped, not failed.
				outcome = error instanceof ApiError && error.status === 409 ? 'skipped' : 'failed';
			}
			progress = { ...progress, [item.id]: outcome };
		}
		running = false;
		acknowledged = false;
		onChanged?.();
	}

	function stop() {
		controller?.abort();
	}

	function toggle(event: Event) {
		expanded = (event.currentTarget as HTMLDetailsElement).open;
		if (expanded && items.length === 0 && !loading) void load();
	}

	$effect(() => {
		reloadKey;
		if (untrack(() => expanded)) void untrack(load);
	});

	$effect(() => () => controller?.abort());
</script>

<details class="rounded-lg border border-line bg-surface-base" ontoggle={toggle} data-testid="error-recovery-panel">
	<summary class="min-h-11 cursor-pointer px-4 py-3 text-sm font-medium text-ink-1">
		{t('instances.errorRecovery.title')}
	</summary>
	<div class="space-y-3 px-4 pb-4">
		<p class="text-xs text-ink-2">{t('instances.errorRecovery.help')}</p>

		{#if loading}
			<LoadingState label={t('instances.errorRecovery.loading')} />
		{:else if loadFailed}
			<Alert tone="danger">{t('instances.errorRecovery.loadFailed')}</Alert>
		{:else if expanded && items.length === 0}
			<p class="text-sm text-ink-2">{t('instances.errorRecovery.empty')}</p>
		{/if}

		{#if items.length > 0 && !loading}
			<div class="flex flex-wrap items-center gap-2">
				<p class="text-sm tabular-nums" aria-live="polite">
					{t('instances.errorRecovery.summary', { total: items.length, auto: executable.length, manual: items.length - executable.length })}
				</p>
				<Button variant="ghost" size="sm" onclick={() => void load()} disabled={running}>{t('instances.errorRecovery.refresh')}</Button>
			</div>
			{#if truncated}<Alert tone="warning">{t('instances.errorRecovery.truncated', { count: items.length })}</Alert>{/if}
			{#if !historyAvailable}<p class="text-xs text-ink-2">{t('instances.errorRecovery.historyUnavailable')}</p>{/if}

			{#if executable.length > 0}
				<div class="space-y-2 rounded-md border border-line p-3">
					<label class="flex items-start gap-2 text-sm" for={`${uid}-ack`}>
						<input id={`${uid}-ack`} type="checkbox" bind:checked={acknowledged} disabled={running} class="mt-1" />
						<span>{t('instances.errorRecovery.runConfirm')}</span>
					</label>
					<div class="flex flex-wrap items-center gap-2">
						<Button variant="danger" size="sm" onclick={() => void runAll()} disabled={!acknowledged || running}>
							{t('instances.errorRecovery.runAll', { count: executable.length })}
						</Button>
						{#if running}
							<span class="text-sm tabular-nums" aria-live="polite">{t('instances.errorRecovery.running', { done: processed, total: Object.keys(progress).length })}</span>
							<Button variant="ghost" size="sm" onclick={stop}>{t('instances.errorRecovery.stop')}</Button>
						{/if}
					</div>
				</div>
			{/if}

			<ul class="divide-y divide-line rounded-md border border-line">
				{#each items as item (item.id)}
					{@const state = progress[item.id]}
					{@const entries = history[item.id]}
					<li class="space-y-2 p-3" data-testid="error-recovery-item">
						<div class="flex flex-wrap items-start justify-between gap-2">
							<div class="min-w-0">
								<p class="break-all text-sm font-medium"><bdi>{item.name || item.id.slice(0, 8)}</bdi></p>
								<p class="break-all font-mono text-xs text-ink-2">{item.id}</p>
								<p class="text-xs text-ink-2">
									{t('instances.errorRecovery.hostProject', { host: item.compute_host ?? '—', project: item.project_id ?? '—' })}
								</p>
							</div>
							<div class="flex flex-wrap items-center gap-1">
								<Pill tone={item.auto_executable ? 'success' : 'warning'} size="xs">
									{item.auto_executable ? t('instances.errorRecovery.auto') : t('instances.errorRecovery.manual')}
								</Pill>
								{#if state}<Pill tone={progressTones[state]} size="xs">{progressLabels[state]}</Pill>{/if}
							</div>
						</div>
						<p class="text-sm"><span class="font-medium">{scenarioLabel(item.scenario)}</span> — {item.scenario_description}</p>
						{#if item.fault?.message}<p class="break-words text-xs text-ink-2">{item.fault.message}</p>{/if}
						{#if item.failed_checks.length > 0}
							<ul class="list-disc space-y-0.5 pl-5 text-xs text-ink-2">
								{#each item.failed_checks as check (check.key)}
									<li><span class="text-ink-1">{checkLabel(check.key, check.label)}</span>: {check.detail}</li>
								{/each}
							</ul>
						{/if}
						<div class="flex flex-wrap items-center gap-2 text-xs">
							{#if item.last_attempt}
								<Pill tone={attemptTone(item.last_attempt)} size="xs">{attemptLabel(item.last_attempt)}</Pill>
								<span class="text-ink-2">{item.last_attempt.username} · {when(item.last_attempt.created_at)}</span>
							{:else if historyAvailable}
								<span class="text-ink-2">{t('instances.errorRecovery.noAttempt')}</span>
							{/if}
							<Button variant="ghost" size="sm" onclick={() => onInspect({ id: item.id, name: item.name })} disabled={running}>
								{t('instances.errorRecovery.inspect')}
							</Button>
							<Button variant="ghost" size="sm" onclick={() => void toggleHistory(item.id)}>
								{entries && entries !== 'failed' ? t('instances.errorRecovery.hideHistory') : t('instances.errorRecovery.history')}
							</Button>
						</div>
						{#if entries === 'loading'}
							<LoadingState variant="inline" label={t('instances.errorRecovery.historyLoading')} />
						{:else if entries === 'failed'}
							<p class="text-xs text-danger">{t('instances.errorRecovery.historyUnavailable')}</p>
						{:else if entries}
							{#if entries.length === 0}
								<p class="text-xs text-ink-2">{t('instances.errorRecovery.historyEmpty')}</p>
							{:else}
								<ol class="space-y-1 text-xs">
									{#each entries as attempt, index (index)}
										<li class="flex flex-wrap items-center gap-2">
											<Pill tone={attemptTone(attempt)} size="xs">{attemptLabel(attempt)}</Pill>
											<span>{when(attempt.created_at)} · {attempt.username}</span>
											{#if attempt.scenario}<span class="text-ink-2">{scenarioLabel(attempt.scenario)}</span>{/if}
											{#if attempt.observed_status}<span class="text-ink-2">{t('instances.recovery.observedStatus', { status: attempt.observed_status })}</span>{/if}
										</li>
									{/each}
								</ol>
							{/if}
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</details>

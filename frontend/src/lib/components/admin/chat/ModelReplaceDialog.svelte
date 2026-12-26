<script lang="ts" generics="T extends RegistryModel">
	import { onDestroy, onMount, untrack } from 'svelte';
	import { beforeNavigate } from '$app/navigation';
	import { t } from '$lib/i18n/ns/admin-chat';
	import { api, ApiError } from '$lib/api/client';
	import { providerEndOfLife, type ModelRole, type ModelTier, type ModelTiersConfig } from '$lib/api/modelTiers';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import {
		accountLimits, limitsAllowModel, outcomeOfError, planReplacement, stepsFor, runReplacement,
		type ModelSettings, type RegistryModel, type ReplacementBlocker, type ReplacementChange, type ReplacementRequest, type ReplacementStep, type StepState
	} from './modelReplacement';
	import type { ProviderAccount } from './providerAccounts';

	interface Props {
		model: T;
		providers: readonly { id: number; name: string; is_active: boolean }[];
		token: string | undefined;
		projectId: string | undefined;
		title: (model: T) => string;
		kindLabel: (kind: string) => string;
		/** Unsaved tier changes on the page would be based on settings this dialog replaces. */
		unsavedTiers?: boolean;
		onclose: () => void;
		/** Called after anything may have been written. */
		onapplied: () => void;
	}
	let { model, providers, token, projectId, title, kindLabel, unsavedTiers = false, onclose, onapplied }: Props = $props();

	const titleId = $props.id();
	const old = untrack(() => model);
	let settings = $state.raw<ModelSettings | null>(null);
	let loading = $state(true);
	let loadError = $state(false);
	let successorValue = $state('');
	let deactivate = $state(false);
	let running = $state(false);
	/** The confirmed request. It stays fixed so that continuing sends the same targets. */
	let request = $state.raw<ReplacementRequest | null>(null);
	let states = $state<Partial<Record<ReplacementStep, StepState>>>({});
	let result = $state<'done' | 'stopped' | null>(null);
	let stoppedMessage = $state('');
	let changedMeanwhile = $state(false);
	/** Accounts per provider: undefined while loading, null when they could not be read. */
	let accounts = $state.raw<Record<number, ProviderAccount[] | null>>({});
	let destroyed = false;

	const names = $derived(new Map(((settings?.models ?? []) as T[]).map((row) => [row.id, row])));
	const name = (id: number): string => {
		const row = names.get(id);
		return row ? title(row) : t('configuration.modelTierUnavailable', { model: `#${id}` });
	};
	const kindOf = (row: RegistryModel): string => row.model_kind ?? 'text';
	const newId = $derived(successorValue === '' ? null : Number(successorValue));
	const plan = $derived(settings ? planReplacement(settings, old.id, newId) : null);
	const groups = $derived(providers.map((provider) => ({
		provider,
		rows: [...names.values()].filter((row) => row.provider_id === provider.id && row.id !== old.id && kindOf(row) === kindOf(old))
	})).filter((group) => group.rows.length));
	const hasChoice = $derived(groups.some((group) => group.provider.is_active && group.rows.some((row) => row.is_active !== false)));
	const successorProvider = $derived(newId === null ? undefined : names.get(newId)?.provider_id);
	const limits = $derived(accountLimits(accounts[old.provider_id] ?? [], old.id));
	const successorLocked = $derived(newId !== null && successorProvider !== undefined && !limitsAllowModel(accounts[successorProvider] ?? [], newId));
	const limitsUnread = $derived([old.provider_id, successorProvider].some((id) => id !== undefined && accounts[id] === null));
	const limitsPending = $derived(successorProvider !== undefined && accounts[successorProvider] === undefined);
	const changeCount = $derived(plan?.changes.filter((change) => change.outcome !== 'keep').length ?? 0);
	const canApply = $derived(Boolean(
		plan && newId !== null && !loading && !running && !result && !unsavedTiers && !limitsPending && !successorLocked && !plan.blockers.length
		&& (changeCount > 0 || (deactivate && plan.canDeactivate))
	));
	const shownPlan = $derived(request ? planReplacement(request.confirmed, request.oldId, request.newId) : plan);
	const locked = $derived(running || request !== null);

	const scopeKey = (): string => JSON.stringify([token, projectId]);
	const alive = (scope: string): boolean => !destroyed && scope === scopeKey();
	/** A closed or re-scoped dialog must not send another request. */
	function guarded<R>(scope: string, call: (authToken: string | undefined, project: string | undefined) => Promise<R>): Promise<R> {
		return alive(scope) ? call(token, projectId) : Promise.reject(new DOMException('closed', 'AbortError'));
	}

	function read(scope: string): Promise<ModelSettings> {
		return guarded(scope, async (authToken, project) => {
			const [rows, config] = await Promise.all([
				api.get<T[]>('/api/v1/chat/admin/models', authToken, project),
				api.get<ModelTiersConfig>('/api/v1/chat/admin/model-tiers', authToken, project)
			]);
			return { models: rows, config };
		});
	}

	async function loadAccounts(providerId: number) {
		if (accounts[providerId]) return;
		let rows: ProviderAccount[] | null = null;
		try {
			const loaded = await api.get<ProviderAccount[]>(`/api/v1/chat/admin/providers/${providerId}/accounts`, token, projectId);
			if (Array.isArray(loaded)) rows = loaded;
		} catch { /* Shown as "could not be checked". */ }
		if (!destroyed) accounts = { ...accounts, [providerId]: rows };
	}

	async function preview() {
		const scope = scopeKey();
		loading = true;
		loadError = false;
		try {
			const loaded = await read(scope);
			if (alive(scope)) settings = loaded;
		} catch {
			if (alive(scope)) loadError = true;
		} finally {
			if (alive(scope)) loading = false;
		}
	}

	onMount(() => {
		void preview();
		void loadAccounts(old.provider_id);
	});
	onDestroy(() => { destroyed = true; });
	$effect(() => {
		const id = successorProvider;
		if (id !== undefined && id !== old.provider_id) untrack(() => void loadAccounts(id));
	});
	// Leaving now would hide what was done; the steps take a moment.
	beforeNavigate((navigation) => { if (running) navigation.cancel(); });

	async function apply() {
		if (running || (!request && !canApply)) return;
		if (!request && settings && newId !== null) {
			request = { confirmed: settings, oldId: old.id, newId, deactivate: deactivate && Boolean(plan?.canDeactivate) };
			states = {};
		}
		if (!request) return;
		const scope = scopeKey();
		running = true;
		result = null;
		stoppedMessage = '';
		changedMeanwhile = false;
		const send = (method: 'put' | 'patch', path: string, body: unknown) =>
			guarded(scope, (authToken, project) => api[method](`/api/v1/chat/admin/${path}`, body, authToken, project));
		const outcome = await runReplacement({
			read: () => read(scope),
			saveTiers: (config) => send('put', 'model-tiers', config),
			saveTitleModel: (id) => send('put', 'title-model', { model_id: id }),
			saveMemoryModel: (id) => send('put', 'memory-model', { model_id: id }),
			deactivate: (id) => send('patch', `models/${id}`, { is_active: false })
		}, request, (step, state) => { if (!destroyed) states = { ...states, [step]: state }; });
		if (!alive(scope)) return;
		running = false;
		const touched = Object.values(states).some((state) => state !== 'pending');
		if (outcome.status === 'changed') {
			settings = outcome.settings;
			request = null;
			states = {};
			changedMeanwhile = true;
			if (newId !== null && names.get(newId)?.is_active !== true) successorValue = '';
		} else {
			result = outcome.status;
			if (outcome.status === 'stopped') stoppedMessage = errorText(outcome.step, outcome.error);
		}
		if (touched) onapplied();
	}

	function errorText(step: ReplacementStep | 'read', error: unknown): string {
		const reason = error instanceof ApiError ? error.message : t('configuration.replaceNoAnswer');
		if (step === 'read' || states[step] === 'pending') return t('configuration.replaceReadFailed', { reason });
		return t(outcomeOfError(error) === 'failed' ? 'configuration.replaceStepRefused' : 'configuration.replaceStepUnknown', { step: stepLabel(step), reason });
	}

	const tierLabel = (tier: ModelTier): string => t(`configuration.modelTier.${tier}`);
	const roleLabel = (role: ModelRole): string => t(`configuration.modelRole.${role}`);
	function placeLabel(change: ReplacementChange): string {
		if (change.place === 'tier') return `${tierLabel(change.tier)} · ${change.index === 0 ? t('configuration.modelTierPrimary') : t('configuration.modelTierFallbackN', { n: change.index })}`;
		if (change.place === 'role') return roleLabel(change.role);
		return t(change.place === 'title' ? 'configuration.titleGeneration' : 'configuration.memoryModel');
	}
	function outcomeLabel(change: ReplacementChange, successor: string): string {
		if (change.outcome === 'drop') return t('configuration.replaceDrop', { model: successor });
		if (change.outcome === 'keep') return t('configuration.replaceKeepSearch', { model: successor });
		return t('configuration.replaceTo', { from: title(old), to: successor });
	}
	function blockerLabel(blocker: ReplacementBlocker): string {
		if (blocker.code !== 'invalid_entry') return t(`configuration.replaceBlocked.${blocker.code}`);
		const place = blocker.place in (settings?.config.tiers ?? {}) ? tierLabel(blocker.place as ModelTier) : roleLabel(blocker.place as ModelRole);
		return t('configuration.replaceBlocked.invalid_entry', { place, model: name(blocker.modelId) });
	}
	const stepLabel = (step: ReplacementStep): string => t(`configuration.replaceStep.${step}`);
	const stepTone = { pending: 'neutral', running: 'info', done: 'success', failed: 'danger', unknown: 'warning' } as const;
	function optionLabel(row: T, providerActive: boolean): string {
		if (row.is_active === false || !providerActive) return t('configuration.modelOptionInactive', { model: title(row) });
		return providerEndOfLife(row) ? t('configuration.modelOptionEnding', { model: title(row) }) : title(row);
	}
</script>

<Modal open onClose={onclose} dismissible={!running} labelledBy={titleId}>
	<Card surface="modal" padding="none" class="flex max-h-[calc(100dvh-2rem)] w-[min(44rem,calc(100vw-2rem))] max-w-full flex-col">
		<header class="shrink-0 border-b border-line p-5">
			<h2 id={titleId} class="text-base font-semibold text-ink-0">{t('configuration.replaceEverywhere')}</h2>
			<p class="mt-1 break-words text-sm text-ink-2">{title(old)} · {kindLabel(kindOf(old))}</p>
		</header>
		<div class="min-h-0 flex-1 space-y-4 overflow-y-auto p-5" aria-busy={loading || running}>
			{#if loading}
				<LoadingState variant="section" label={t('configuration.replaceLoading')} />
			{:else if loadError || !shownPlan}
				<Alert tone="danger">
					{t('configuration.replaceLoadFailed')}
					{#snippet actions()}<Button variant="outline" size="sm" onclick={() => void preview()}>{t('configuration.replaceReload')}</Button>{/snippet}
				</Alert>
			{:else}
				{#if unsavedTiers && !request}<Alert tone="warning">{t('configuration.replaceUnsavedTiers')}</Alert>{/if}
				{#if changedMeanwhile}<Alert tone="warning">{t('configuration.replaceChanged')}</Alert>{/if}
				<Field label={t('configuration.replaceSuccessor')} for="model-replace-successor" help={t('configuration.replaceSuccessorHelp')}>
					<SelectInput id="model-replace-successor" bind:value={successorValue} disabled={locked || !hasChoice}>
						<option value="">{t(hasChoice ? 'configuration.replaceChoose' : 'configuration.replaceNoSuccessor')}</option>
						{#each groups as { provider, rows } (provider.id)}
							<optgroup label={provider.name}>
								{#each rows as row (row.id)}
									<option value={String(row.id)} disabled={row.is_active === false || !provider.is_active}>{optionLabel(row, provider.is_active)}</option>
								{/each}
							</optgroup>
						{/each}
					</SelectInput>
				</Field>

				<section aria-labelledby="{titleId}-places">
					<h3 id="{titleId}-places" class="mb-2 text-sm font-semibold text-ink-1">{t(newId === null ? 'configuration.replaceUses' : 'configuration.replaceChanges')}</h3>
					{#if shownPlan.changes.length === 0}
						<p class="text-sm text-ink-2">{t('configuration.replaceNoUses')}</p>
					{:else}
						<ul class="divide-y divide-line border-y border-line" data-testid="model-replace-changes">
							{#each shownPlan.changes as change (change.place === 'tier' ? change.tier : change.place === 'role' ? change.role : change.place)}
								<li class="grid gap-x-3 gap-y-0.5 py-2 text-sm sm:grid-cols-[13rem_minmax(0,1fr)]">
									<span class="text-ink-2">{placeLabel(change)}</span>
									<div class="min-w-0 break-words text-ink-1">
										{#if newId === null}
											{title(old)}
										{:else}
											{#if change.outcome !== 'replace'}<Pill tone="warning" size="xs" class="mr-1">{t(change.outcome === 'drop' ? 'configuration.replaceDropTag' : 'configuration.replaceKeepTag')}</Pill>{/if}{outcomeLabel(change, name(newId))}
											{#if change.place === 'tier' && change.before.length > 1}<p class="mt-0.5 text-xs text-ink-2">{t('configuration.replaceOrder', { models: change.after.map((id, index) => `${index + 1}. ${name(id)}`).join(', ') })}</p>{/if}
										{/if}
									</div>
								</li>
							{/each}
						</ul>
					{/if}
					<p class="mt-2 text-xs text-ink-2">{t('configuration.replaceNotCovered')}</p>
				</section>

				{#if !request && plan?.blockers.length}
					<Alert tone="danger" title={t('configuration.replaceBlockedTitle')}>
						<ul class="space-y-1">{#each plan.blockers as blocker (JSON.stringify(blocker))}<li>{blockerLabel(blocker)}</li>{/each}</ul>
					</Alert>
				{/if}
				{#if successorLocked && !request}<Alert tone="danger">{t('configuration.replaceLimitBlocks')}</Alert>{/if}
				{#if limits.length}
					<Alert tone="info" title={t('configuration.replaceLimitsTitle')}>
						<ul class="space-y-1">{#each limits as limit, index (index)}<li>{limit.key === null ? t('configuration.replaceLimitAccount', { account: limit.account }) : t('configuration.replaceLimitKey', { account: limit.account, key: limit.key })}</li>{/each}</ul>
					</Alert>
				{/if}
				{#if limitsUnread}<p class="text-xs text-ink-2">{t('configuration.replaceLimitsUnread')}</p>{/if}

				{#if old.is_active !== false}
					<div>
						<label class="flex min-h-9 items-start gap-2 text-sm text-ink-1">
							<input type="checkbox" class="mt-1" bind:checked={deactivate} disabled={locked || !shownPlan.canDeactivate} aria-describedby="{titleId}-deactivate" />
							<span>{t('configuration.replaceDeactivate')}</span>
						</label>
						<p id="{titleId}-deactivate" class="ml-6 text-xs text-ink-2">{t(shownPlan.canDeactivate ? 'configuration.replaceDeactivateHelp' : 'configuration.replaceDeactivateKept')}</p>
					</div>
				{/if}

				{#if request}
					<section aria-labelledby="{titleId}-steps">
						<h3 id="{titleId}-steps" class="mb-2 text-sm font-semibold text-ink-1">{t('configuration.replaceProgress')}</h3>
						<ol class="space-y-1" data-testid="model-replace-steps" aria-live="polite">
							{#each stepsFor(request) as step (step)}
								{@const state = states[step] ?? 'pending'}
								<li class="flex items-start gap-2 text-sm text-ink-1" data-step={step} data-state={state}>
									<Pill tone={stepTone[state]} size="xs" class="shrink-0">{t(`configuration.replaceState.${state}`)}</Pill>
									<span class="min-w-0 break-words">{stepLabel(step)}{#if step === 'tiers'}: {shownPlan.changes.filter((change) => (change.place === 'tier' || change.place === 'role') && change.outcome !== 'keep').map(placeLabel).join(', ')}{/if}</span>
								</li>
							{/each}
						</ol>
					</section>
				{/if}
				{#if result === 'done'}<Alert tone="success">{t('configuration.replaceDone', { from: title(old), to: name(request?.newId ?? 0) })}</Alert>{/if}
				{#if result === 'stopped'}<Alert tone="danger" title={t('configuration.replaceStopped')}>{stoppedMessage} {t('configuration.replaceStoppedHelp')}</Alert>{/if}
			{/if}
		</div>
		<footer class="flex shrink-0 flex-wrap justify-end gap-2 border-t border-line p-5">
			<Button variant="secondary" disabled={running} onclick={onclose}>{t(result ? 'configuration.replaceClose' : 'configuration.cancel')}</Button>
			{#if result !== 'done'}
				<Button disabled={running || (!request && !canApply)} ariaBusy={running} onclick={() => void apply()}>
					{#if running}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
					{running ? t('configuration.replaceRunning') : result === 'stopped' ? t('configuration.replaceContinue') : t('configuration.replaceApply', { count: changeCount })}
				</Button>
			{/if}
		</footer>
	</Card>
</Modal>

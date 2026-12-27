<script lang="ts" generics="T extends TierCandidate">
	import ReorderHandle from '$lib/components/ui/ReorderHandle.svelte';
	import { moveItem, reorderable } from '$lib/utils/reorder';
	import { tick, untrack } from 'svelte';
	import { beforeNavigate, goto } from '$app/navigation';
	import { t } from '$lib/i18n/ns/admin-chat';
	import { auth } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { toast } from '$lib/stores/toast';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import { cloneConfig, invalidEntries, replaceInChain } from './modelReplacement';
	import {
		MODEL_ROLES,
		MODEL_TIERS,
		moveInChain,
		normalizeTiersConfig,
		providerEndOfLife,
		roleCandidates,
		tierCandidates,
		type ModelRole,
		type ModelTier,
		type ModelTiersConfig,
		type TierCandidate
	} from '$lib/api/modelTiers';

	interface Props {
		models: readonly T[];
		token: string | undefined;
		projectId: string | undefined;
		title: (model: T) => string;
		disabled?: boolean;
		/** Called after a successful save so the catalog can reload tier memberships. */
		onSaved?: () => void;
		/** Opens the dialog that replaces a model in every place. */
		onReplaceEverywhere?: (model: T) => void;
		/** True while tiers or roles differ from the saved settings. */
		dirty?: boolean;
	}
	let { models, token, projectId, title, disabled = false, onSaved, onReplaceEverywhere, dirty = $bindable(false) }: Props = $props();

	let config = $state<ModelTiersConfig>(normalizeTiersConfig(null));
	/** The settings as the server last reported or accepted them; the draft above is compared with these. */
	let saved = $state<ModelTiersConfig>(normalizeTiersConfig(null));
	/** The saved settings moved on while there were unsaved changes. */
	let savedElsewhere = $state(false);
	let loading = $state(true);
	let loadFailed = $state(false);
	let saving = $state(false);
	let adding = $state<Record<ModelTier, string>>({ exp: '', slow: '', default: '', smol: '' });
	/** The add menu lists every eligible model, so it only renders while the administrator is adding one. */
	let addOpen = $state<Record<ModelTier, boolean>>({ exp: false, slow: false, default: false, smol: false });
	/** One tier entry at a time shows the model list in its place. */
	let changing = $state<{ tier: ModelTier; index: number } | null>(null);
	/** Role selects list every model of their kind, so they render only while one is being changed. */
	let roleEditing = $state<Record<ModelRole, boolean>>(Object.fromEntries(MODEL_ROLES.map((role) => [role, false])) as Record<ModelRole, boolean>);
	let generation = 0;
	let form = $state<HTMLFormElement | null>(null);
	/** The list is empty while it reloads after a token renewal; keep showing the names known until then. */
	let lastModels: readonly T[] = [];
	const known = $derived.by(() => (models.length ? (lastModels = models) : lastModels));

	const byId = $derived(new Map(known.map((model) => [model.id, model])));
	const textModels = $derived(tierCandidates(known));
	const refused = $derived(known.length ? invalidEntries(config, known) : []);
	const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);
	const unsaved = $derived(!same(config, saved));
	$effect(() => { dirty = unsaved; });

	// A renewed token of the same login keeps the draft; another person, project or domain starts over.
	const owner = $derived(JSON.stringify([projectId, $auth.userId, $auth.sessionId, $auth.identityDomainId, $auth.domainId, $auth.isSystemAdmin]));
	let loadedOwner: string | null = null;

	async function load(): Promise<void> {
		const current = ++generation;
		const authToken = token, project = projectId, requestedOwner = owner;
		if (loadedOwner !== requestedOwner) {
			loadedOwner = null;
			config = normalizeTiersConfig(null);
			saved = normalizeTiersConfig(null);
			savedElsewhere = false;
			resetPickers();
			loading = true;
		}
		loadFailed = false;
		try {
			const loaded = normalizeTiersConfig(await api.get<ModelTiersConfig>('/api/v1/chat/admin/model-tiers', authToken, project));
			if (current !== generation) return;
			if (loadedOwner !== null && unsaved) {
				if (!same(loaded, saved)) savedElsewhere = true;
			} else {
				config = cloneConfig(loaded);
				savedElsewhere = false;
			}
			saved = loaded;
			loadedOwner = requestedOwner;
		} catch {
			// A failed refresh keeps the settings that are already shown.
			if (current === generation) loadFailed = loadedOwner === null;
		} finally {
			if (current === generation) loading = false;
		}
	}

	/** Reads the saved settings again after the model list changed. Unsaved changes stay. */
	export function refresh(): void {
		if (loadedOwner !== null && !saving) void load();
	}

	$effect(() => {
		void token;
		void owner;
		untrack(() => void load());
	});

	function resetPickers() {
		changing = null;
		for (const tier of MODEL_TIERS) { adding[tier] = ''; addOpen[tier] = false; }
		for (const role of MODEL_ROLES) roleEditing[role] = false;
	}

	function undo() {
		config = cloneConfig($state.snapshot(saved) as ModelTiersConfig);
		savedElsewhere = false;
		resetPickers();
	}

	const busy = $derived(disabled || loading || saving);
	const hasUnsaved = (): boolean => Boolean(token) && (unsaved || saving);
	let leaving = false;
	let asking = false;
	beforeNavigate((navigation) => {
		if (leaving || !hasUnsaved()) return;
		if (!navigation.willUnload && navigation.to?.url.pathname === navigation.from?.url.pathname) return;
		navigation.cancel();
		// A closing tab shows the browser's own question.
		if (navigation.willUnload || asking) return;
		const target = navigation.to?.url;
		asking = true;
		void confirmDialog(t('configuration.modelTiersLeave'), { confirmLabel: t('configuration.modelTiersLeaveAction') }).then((agreed) => {
			asking = false;
			if (!agreed) return;
			leaving = true;
			if (navigation.type === 'popstate') history.go(navigation.delta);
			else if (target) void goto(target);
		});
	});

	function modelTitle(id: number): string {
		const model = byId.get(id);
		return model ? title(model) : t('configuration.modelTierUnavailable', { model: `#${id}` });
	}

	function remaining(tier: ModelTier): T[] {
		const taken = new Set(config.tiers[tier]);
		return textModels.filter((model) => !taken.has(model.id));
	}

	function addToTier(tier: ModelTier, value: string) {
		const id = Number(value);
		adding[tier] = '';
		addOpen[tier] = false;
		if (!Number.isSafeInteger(id) || config.tiers[tier].includes(id) || config.tiers[tier].length >= 16) return;
		config.tiers[tier] = [...config.tiers[tier], id];
	}

	function removeFromTier(tier: ModelTier, id: number) {
		changing = null;
		config.tiers[tier] = config.tiers[tier].filter((entry) => entry !== id);
	}

	const isChanging = (tier: ModelTier, index: number): boolean => changing?.tier === tier && changing.index === index;

	async function focusEntry(tier: ModelTier, index: number) {
		await tick();
		form?.querySelector<HTMLElement>(`[data-tier-entry="${tier}-${index}"] [data-change]`)?.focus();
	}

	async function openChange(tier: ModelTier, index: number) {
		changing = { tier, index };
		await tick();
		form?.querySelector<HTMLElement>(`#model-tier-change-${tier}-${index}`)?.focus();
	}

	function closeChange(tier: ModelTier, index: number) {
		changing = null;
		void focusEntry(tier, index);
	}

	function changeEntry(tier: ModelTier, index: number, value: string) {
		const id = Number(value);
		if (Number.isSafeInteger(id)) config.tiers[tier] = replaceInChain(config.tiers[tier], index, id);
		closeChange(tier, index);
	}

	function moveEntry(tier: ModelTier, index: number, delta: -1 | 1) {
		changing = null;
		config.tiers[tier] = moveInChain(config.tiers[tier], index, delta);
	}

	function dragEntry(tier: ModelTier, from: number, to: number) {
		changing = null;
		config.tiers[tier] = moveItem(config.tiers[tier], from, to);
	}

	/** Option text: the model list also says which models are about to disappear. */
	function optionTitle(model: T): string {
		return providerEndOfLife(model) ? t('configuration.modelOptionEnding', { model: title(model) }) : title(model);
	}

	/** Why an entry should be replaced, or null when it is fine. */
	function entryNote(place: ModelTier | ModelRole, id: number): string | null {
		if (refused.some((entry) => entry.place === place && entry.modelId === id)) return t('configuration.modelEntryRefused');
		const end = providerEndOfLife(byId.get(id));
		return end ? t(end === 'retired' ? 'configuration.modelEntryRetired' : 'configuration.modelEntryDeprecated') : null;
	}

	function setRole(role: ModelRole, value: string) {
		config.role_defaults[role] = value === '' ? null : Number(value);
		roleEditing[role] = false;
	}

	async function save() {
		if (saving) return;
		saving = true;
		// A read that is still on its way would report the settings from before this save.
		const current = ++generation;
		const sent = $state.snapshot(config) as ModelTiersConfig;
		try {
			await api.put('/api/v1/chat/admin/model-tiers', sent, token, projectId);
			if (current !== generation) return;
			saved = cloneConfig(sent);
			savedElsewhere = false;
			resetPickers();
			toast.success(t('configuration.modelTiersSaved'));
			onSaved?.();
		} catch (caught) {
			toast.error(caught instanceof ApiError ? caught.message : t('configuration.modelTiersSaveFailed'));
		} finally {
			saving = false;
			if (current === generation) loading = false;
		}
	}

	function submit(event: SubmitEvent) {
		event.preventDefault();
		void save();
	}

	function tierLabel(tier: ModelTier): string {
		return t(`configuration.modelTier.${tier}`);
	}
</script>

{#snippet note(place: ModelTier | ModelRole, id: number)}
	{@const text = entryNote(place, id)}
	{@const model = byId.get(id)}
	{#if text}
		<div class="mt-1 flex w-full flex-wrap items-center gap-x-2 gap-y-1 rounded border border-[var(--color-state-warning)]/40 bg-[var(--color-state-warning)]/10 px-2 py-1 text-xs text-[var(--color-state-warning-text)]" data-testid="model-entry-note">
			<span class="min-w-0 flex-1 basis-40">{text}</span>
			{#if model && onReplaceEverywhere}
				<button type="button" class="min-h-8 font-medium underline underline-offset-2 disabled:opacity-40" disabled={busy} aria-label={t('configuration.replaceEverywhereLabel', { model: modelTitle(id) })} onclick={() => onReplaceEverywhere?.(model)}>{t('configuration.replaceEverywhere')}</button>
			{/if}
		</div>
	{/if}
{/snippet}

<form
	bind:this={form}
	id="model-tiers-form"
	class="mb-5 border-y border-[var(--color-line)] py-3"
	aria-labelledby="model-tiers-title"
	aria-busy={loading || saving}
	onsubmit={submit}
>
	<div class="mb-3 flex flex-wrap items-start justify-between gap-3">
		<div>
			<h3 id="model-tiers-title" class="text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.modelTiersTitle')}</h3>
			<p class="mt-1 text-xs text-[var(--color-ink-2)]">{t('configuration.modelTiersHelp')}</p>
		</div>
		<div class="flex flex-wrap items-center gap-2">
			<span role="status" class="text-xs">{#if unsaved}<Pill tone="warning" dot>{t('configuration.modelTiersUnsaved')}</Pill>{/if}</span>
			{#if unsaved}<Button variant="outline" disabled={busy} onclick={undo}>{t('configuration.modelTiersUndo')}</Button>{/if}
			<Button type="submit" disabled={busy || loadFailed} ariaBusy={saving}>
				{#if saving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
				{saving ? t('configuration.saving') : t('configuration.saveModelTiers')}
			</Button>
		</div>
	</div>
	{#if savedElsewhere && unsaved}<Alert tone="warning" class="mb-3">{t('configuration.modelTiersSavedElsewhere')}</Alert>{/if}

	{#if loadFailed}
		<p role="alert" class="py-3 text-sm text-[var(--color-ink-1)]">{t('configuration.modelTiersLoadFailed')}</p>
	{:else}
		<div class="grid gap-4 md:grid-cols-2">
			{#each MODEL_TIERS as tier (tier)}
				<fieldset class="min-w-0 border border-[var(--color-line)] p-3" disabled={busy}>
					<legend class="px-1 text-sm font-semibold text-[var(--color-ink-1)]">{tierLabel(tier)}{#if !same(config.tiers[tier], saved.tiers[tier])}<Pill tone="warning" size="xs" class="ml-2">{t('configuration.modelTierChanged')}</Pill>{/if}</legend>
					<p class="mb-2 text-xs text-[var(--color-ink-2)]">{t(`configuration.modelTierHelp.${tier}`)}</p>
					{#if config.tiers[tier].length === 0}
						<p class="mb-2 text-xs text-[var(--color-ink-2)]">{t('configuration.modelTierEmpty')}</p>
					{:else}
						<ol class="mb-2" use:reorderable={{ disabled: busy, onReorder: (from, to) => dragEntry(tier, from, to) }}>
							{#each config.tiers[tier] as id, index (id)}
								<li class="border-b border-[var(--color-line)] py-1.5 text-sm text-[var(--color-ink-1)] last:border-b-0" data-tier-entry="{tier}-{index}" data-reorder-item data-reorder-name={modelTitle(id)}>
									<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
										{#if config.tiers[tier].length > 1}<ReorderHandle name={modelTitle(id)} disabled={busy} />{/if}
										<span class="w-16 shrink-0 text-xs text-[var(--color-ink-2)]">
											{index === 0 ? t('configuration.modelTierPrimary') : t('configuration.modelTierFallbackN', { n: index })}
										</span>
										{#if isChanging(tier, index)}
											<!-- svelte-ignore a11y_no_static_element_interactions -->
											<div class="min-w-0 flex-1 basis-48" onkeydown={(event) => { if (event.key === 'Escape') { event.preventDefault(); closeChange(tier, index); } }}>
												<SelectInput
													id="model-tier-change-{tier}-{index}"
													ariaLabel={t('configuration.modelTierChange', { model: modelTitle(id), tier: tierLabel(tier) })}
													value={String(id)}
													disabled={busy}
													onchange={(event) => changeEntry(tier, index, (event.currentTarget as HTMLSelectElement).value)}
												>
													<option value={String(id)}>{modelTitle(id)}</option>
													{#each remaining(tier) as model (model.id)}
														<option value={String(model.id)}>{optionTitle(model)}</option>
													{/each}
												</SelectInput>
											</div>
											<Button variant="outline" size="sm" disabled={busy} onclick={() => closeChange(tier, index)}>{t('configuration.cancel')}</Button>
										{:else}
											<span class="min-w-0 flex-1 basis-32 break-words">{modelTitle(id)}</span>
											<div class="ml-auto flex shrink-0 items-center gap-1">
												<button
													type="button"
													class="min-h-8 rounded border border-[var(--color-line)] px-2 text-xs disabled:opacity-40"
													data-change
													aria-label={t('configuration.modelTierChange', { model: modelTitle(id), tier: tierLabel(tier) })}
													disabled={remaining(tier).length === 0}
													onclick={() => void openChange(tier, index)}
												>{t('configuration.modelRoleChange')}</button>
												<button
													type="button"
													class="min-h-8 min-w-8 rounded border border-[var(--color-line)] px-2 disabled:opacity-40"
													aria-label={t('configuration.modelTierMoveUp', { model: modelTitle(id), tier: tierLabel(tier) })}
													disabled={index === 0}
													onclick={() => moveEntry(tier, index, -1)}
												>↑</button>
												<button
													type="button"
													class="min-h-8 min-w-8 rounded border border-[var(--color-line)] px-2 disabled:opacity-40"
													aria-label={t('configuration.modelTierMoveDown', { model: modelTitle(id), tier: tierLabel(tier) })}
													disabled={index === config.tiers[tier].length - 1}
													onclick={() => moveEntry(tier, index, 1)}
												>↓</button>
												<button
													type="button"
													class="min-h-8 min-w-8 rounded border border-[var(--color-line)] px-2"
													aria-label={t('configuration.modelTierRemove', { model: modelTitle(id), tier: tierLabel(tier) })}
													onclick={() => removeFromTier(tier, id)}
												>×</button>
											</div>
										{/if}
									</div>
									{@render note(tier, id)}
								</li>
							{/each}
						</ol>
					{/if}
					{#if addOpen[tier]}
						<SelectInput
							id="model-tier-add-{tier}"
							ariaLabel={t('configuration.modelTierAddLabel', { tier: tierLabel(tier) })}
							bind:value={adding[tier]}
							onchange={() => addToTier(tier, adding[tier])}
						>
							<option value="">{t('configuration.modelTierAdd')}</option>
							{#each remaining(tier) as model (model.id)}
								<option value={String(model.id)}>{optionTitle(model)}</option>
							{/each}
						</SelectInput>
					{:else}
						<button
							type="button"
							class="min-h-9 rounded border border-[var(--color-line)] px-3 text-sm disabled:opacity-40"
							aria-label={t('configuration.modelTierAddLabel', { tier: tierLabel(tier) })}
							disabled={config.tiers[tier].length >= 16 || remaining(tier).length === 0}
							onclick={() => (addOpen[tier] = true)}
						>{t('configuration.modelTierAdd')}</button>
					{/if}
				</fieldset>
			{/each}
		</div>

		<div class="mt-5">
			<h3 class="text-sm font-semibold text-[var(--color-ink-1)]">{t('configuration.roleDefaultsTitle')}</h3>
			<p class="mt-1 mb-3 text-xs text-[var(--color-ink-2)]">{t('configuration.roleDefaultsHelp')}</p>
			<div class="grid gap-3 md:grid-cols-2">
				{#each MODEL_ROLES as role (role)}
					{@const candidates = roleCandidates(known, role)}
					{@const current = config.role_defaults[role]}
					<div class="min-w-0">
						<span id="model-role-{role}-label" class="mb-1 block text-xs text-[var(--color-ink-2)]">{t(`configuration.modelRole.${role}`)}{#if config.role_defaults[role] !== saved.role_defaults[role]}<Pill tone="warning" size="xs" class="ml-2">{t('configuration.modelTierChanged')}</Pill>{/if}</span>
						{#if roleEditing[role]}
							<SelectInput
								id="model-role-{role}"
								ariaLabel={t(`configuration.modelRole.${role}`)}
								value={current === null ? '' : String(current)}
								disabled={busy}
								onchange={(event) => setRole(role, (event.currentTarget as HTMLSelectElement).value)}
							>
								<option value="">{t('configuration.modelRoleNone')}</option>
								{#if current !== null && !candidates.some((model) => model.id === current)}
									<option value={String(current)}>{modelTitle(current)}</option>
								{/if}
								{#each candidates as model (model.id)}
									<option value={String(model.id)}>{optionTitle(model)}</option>
								{/each}
							</SelectInput>
						{:else}
							<div class="flex items-center gap-2">
								<span class="min-w-0 flex-1 break-words text-sm text-[var(--color-ink-1)]">{current === null ? t('configuration.modelRoleNone') : modelTitle(current)}</span>
								<button
									type="button"
									class="min-h-9 rounded border border-[var(--color-line)] px-3 text-sm disabled:opacity-40"
									aria-label={t('configuration.modelRoleChangeLabel', { role: t(`configuration.modelRole.${role}`) })}
									aria-describedby="model-role-{role}-label"
									disabled={busy}
									onclick={() => (roleEditing[role] = true)}
								>{t('configuration.modelRoleChange')}</button>
							</div>
						{/if}
						{#if current !== null}{@render note(role, current)}{/if}
					</div>
				{/each}
			</div>
		</div>
	{/if}
</form>

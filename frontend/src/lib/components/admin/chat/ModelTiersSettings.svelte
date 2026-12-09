<script lang="ts" generics="T extends TierCandidate">
	import { t } from '$lib/i18n/ns/admin-chat';
	import { api, ApiError } from '$lib/api/client';
	import { toast } from '$lib/stores/toast';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import {
		MODEL_ROLES,
		MODEL_TIERS,
		moveInChain,
		normalizeTiersConfig,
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
	}
	let { models, token, projectId, title, disabled = false, onSaved }: Props = $props();

	let config = $state<ModelTiersConfig>(normalizeTiersConfig(null));
	let loading = $state(true);
	let loadFailed = $state(false);
	let saving = $state(false);
	let adding = $state<Record<ModelTier, string>>({ exp: '', slow: '', default: '', smol: '' });
	/** The add menu lists every eligible model, so it only renders while the administrator is adding one. */
	let addOpen = $state<Record<ModelTier, boolean>>({ exp: false, slow: false, default: false, smol: false });
	/** Role selects list every model of their kind, so they render only while one is being changed. */
	let roleEditing = $state<Record<ModelRole, boolean>>(Object.fromEntries(MODEL_ROLES.map((role) => [role, false])) as Record<ModelRole, boolean>);
	let generation = 0;

	const byId = $derived(new Map(models.map((model) => [model.id, model])));
	const textModels = $derived(tierCandidates(models));

	$effect(() => {
		const requestToken = token;
		const requestProject = projectId;
		const current = ++generation;
		loading = true;
		loadFailed = false;
		void api
			.get<ModelTiersConfig>('/api/v1/chat/admin/model-tiers', requestToken, requestProject)
			.then((loaded) => {
				if (current !== generation) return;
				config = normalizeTiersConfig(loaded);
			})
			.catch(() => {
				if (current !== generation) return;
				config = normalizeTiersConfig(null);
				loadFailed = true;
			})
			.finally(() => {
				if (current === generation) loading = false;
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
		config.tiers[tier] = config.tiers[tier].filter((entry) => entry !== id);
	}

	function setRole(role: ModelRole, value: string) {
		config.role_defaults[role] = value === '' ? null : Number(value);
		roleEditing[role] = false;
	}

	async function save() {
		saving = true;
		try {
			await api.put('/api/v1/chat/admin/model-tiers', $state.snapshot(config), token, projectId);
			toast.success(t('configuration.modelTiersSaved'));
			onSaved?.();
		} catch (caught) {
			toast.error(caught instanceof ApiError ? caught.message : t('configuration.modelTiersSaveFailed'));
		} finally {
			saving = false;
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

<form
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
		<Button type="submit" disabled={disabled || loading || loadFailed || saving} ariaBusy={saving}>
			{#if saving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
			{saving ? t('configuration.saving') : t('configuration.saveModelTiers')}
		</Button>
	</div>

	{#if loadFailed}
		<p role="alert" class="py-3 text-sm text-[var(--color-ink-1)]">{t('configuration.modelTiersLoadFailed')}</p>
	{:else}
		<div class="grid gap-4 md:grid-cols-2">
			{#each MODEL_TIERS as tier (tier)}
				<fieldset class="min-w-0 border border-[var(--color-line)] p-3" disabled={disabled || loading || saving}>
					<legend class="px-1 text-sm font-semibold text-[var(--color-ink-1)]">{tierLabel(tier)}</legend>
					<p class="mb-2 text-xs text-[var(--color-ink-2)]">{t(`configuration.modelTierHelp.${tier}`)}</p>
					{#if config.tiers[tier].length === 0}
						<p class="mb-2 text-xs text-[var(--color-ink-2)]">{t('configuration.modelTierEmpty')}</p>
					{:else}
						<ol class="mb-2 space-y-1">
							{#each config.tiers[tier] as id, index (id)}
								<li class="flex items-center gap-2 text-sm text-[var(--color-ink-1)]">
									<span class="w-20 shrink-0 text-xs text-[var(--color-ink-2)]">
										{index === 0 ? t('configuration.modelTierPrimary') : t('configuration.modelTierFallbackN', { n: index })}
									</span>
									<span class="min-w-0 flex-1 break-words">{modelTitle(id)}</span>
									<button
										type="button"
										class="min-h-8 min-w-8 rounded border border-[var(--color-line)] px-2 disabled:opacity-40"
										aria-label={t('configuration.modelTierMoveUp', { model: modelTitle(id), tier: tierLabel(tier) })}
										disabled={index === 0}
										onclick={() => (config.tiers[tier] = moveInChain(config.tiers[tier], index, -1))}
									>↑</button>
									<button
										type="button"
										class="min-h-8 min-w-8 rounded border border-[var(--color-line)] px-2 disabled:opacity-40"
										aria-label={t('configuration.modelTierMoveDown', { model: modelTitle(id), tier: tierLabel(tier) })}
										disabled={index === config.tiers[tier].length - 1}
										onclick={() => (config.tiers[tier] = moveInChain(config.tiers[tier], index, 1))}
									>↓</button>
									<button
										type="button"
										class="min-h-8 min-w-8 rounded border border-[var(--color-line)] px-2"
										aria-label={t('configuration.modelTierRemove', { model: modelTitle(id), tier: tierLabel(tier) })}
										onclick={() => removeFromTier(tier, id)}
									>×</button>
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
								<option value={String(model.id)}>{title(model)}</option>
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
					{@const candidates = roleCandidates(models, role)}
					{@const current = config.role_defaults[role]}
					<div class="min-w-0">
						<span id="model-role-{role}-label" class="mb-1 block text-xs text-[var(--color-ink-2)]">{t(`configuration.modelRole.${role}`)}</span>
						{#if roleEditing[role]}
							<SelectInput
								id="model-role-{role}"
								ariaLabel={t(`configuration.modelRole.${role}`)}
								value={current === null ? '' : String(current)}
								disabled={disabled || loading || saving}
								onchange={(event) => setRole(role, (event.currentTarget as HTMLSelectElement).value)}
							>
								<option value="">{t('configuration.modelRoleNone')}</option>
								{#if current !== null && !candidates.some((model) => model.id === current)}
									<option value={String(current)}>{modelTitle(current)}</option>
								{/if}
								{#each candidates as model (model.id)}
									<option value={String(model.id)}>{title(model)}</option>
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
									disabled={disabled || loading || saving}
									onclick={() => (roleEditing[role] = true)}
								>{t('configuration.modelRoleChange')}</button>
							</div>
						{/if}
					</div>
				{/each}
			</div>
		</div>
	{/if}
</form>

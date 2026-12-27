<script lang="ts">
	import { untrack } from 'svelte';
	import { t } from '$lib/i18n/ns/drover-pages';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import type { K3sClusterTemplate, K3sFlavor } from '$lib/types/k3s';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';

	import Alert from '$lib/components/ui/Alert.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';

	let {
		template = null,
		onClose,
		onSaved,
	}: {
		template?: K3sClusterTemplate | null;
		onClose: () => void;
		onSaved: () => void;
	} = $props();

	const isEdit = $derived(template !== null);

	let form = $state({
		name: '',
		description: '',
		k3s_version: '',
		default_node_count: 1,
		default_agent_flavor_id: '',
		default_image_id: '',
		os_type: 'ubuntu',
		public_visible: true,
	});

	$effect(() => {
		if (template) {
			form.name = template.name;
			form.description = template.description ?? '';
			form.k3s_version = template.k3s_version ?? '';
			form.default_node_count = template.default_node_count;
			form.default_agent_flavor_id = template.default_agent_flavor_id ?? '';
			form.default_image_id = template.default_image_id ?? '';
			form.os_type = template.os_type ?? 'ubuntu';
			form.public_visible = template.public_visible ?? true;
		}
	});

	let saving = $state(false);
	let error = $state('');

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	let flavors = $state<K3sFlavor[]>([]);
	let flavorState = $state<'loading' | 'ready' | 'error'>('loading');
	let flavorAttempt = $state(0);
	const canSave = $derived(!saving && !!form.name.trim() && flavorState === 'ready');
	$effect(() => {
		const project = projectId;
		const refresh = flavorAttempt > 0;
		let current = true;
		flavorState = 'loading';
		flavors = [];
		void api.get<K3sFlavor[]>('/api/v1/flavors', untrack(() => token), project, { refresh })
			.then(items => { if (current) { flavors = items; flavorState = 'ready'; } })
			.catch(() => { if (current) flavorState = 'error'; });
		return () => { current = false; };
	});

	async function save() {
		if (!canSave) return;
		saving = true;
		error = '';
		try {
			const body = {
				...form,
				default_node_count: Number(form.default_node_count),
				k3s_version: form.k3s_version || null,
				default_agent_flavor_id: form.default_agent_flavor_id || null,
				default_image_id: form.default_image_id || null,
				description: form.description || null,
			};
			if (isEdit && template) {
				await api.patch(`/api/v1/k3s/cluster-templates/${template.id}`, body, token, projectId);
			} else {
				await api.post('/api/v1/k3s/cluster-templates', body, token, projectId);
			}
			onSaved();
		} catch (e) {
			error = e instanceof ApiError ? e.message : t('templateModal.saveFailed');
		} finally {
			saving = false;
		}
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	use:dialogFocus={{ enabled: true, onEscape: () => onClose() }}
	class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
	onclick={(event) => { if (event.target === event.currentTarget) (onClose)(); }}
	role="dialog" aria-modal="true"
	tabindex="-1"
>
	<div
		class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-lg max-h-[calc(100dvh-2rem)] overflow-y-auto mx-4 shadow-[var(--shadow-restraint)]"
	>
		<h2 class="text-lg font-semibold text-ink-0 mb-5">{isEdit ? t('templateModal.editTitle') : t('templateModal.createTitle')}</h2>

		<div class="space-y-4">
			<label class="block text-xs text-ink-2 uppercase tracking-wide">
				{t('form.name')}
				<input
					bind:value={form.name}
					disabled={isEdit}
					type="text"
					placeholder="my-template"
					class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5 disabled:opacity-50"
				/>
			</label>

			<label class="block text-xs text-ink-2 uppercase tracking-wide">
				{t('templateModal.description')}
				<input
					bind:value={form.description}
					type="text"
					placeholder={t('templateModal.descriptionPlaceholder')}
					class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5"
				/>
			</label>

			<label class="block text-xs text-ink-2 uppercase tracking-wide">
				{t('templateModal.version')}
				<input
					bind:value={form.k3s_version}
					type="text"
					placeholder="v1.32.0+k3s1"
					class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm font-mono focus:outline-none focus:border-action-warm mt-1.5"
				/>
			</label>

			<label class="block text-xs text-ink-2 uppercase tracking-wide">
				{t('templateModal.agents')}
				<input
					bind:value={form.default_node_count}
					type="number"
					min="0"
					max="20"
					class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5"
				/>
			</label>

			<Field label={t('templateModal.flavor')} for="drover-preset-flavor">
				<SelectInput id="drover-preset-flavor" bind:value={form.default_agent_flavor_id} disabled={saving || flavorState !== 'ready'}>
					<option value="">{t('create.defaultFlavor')}</option>
					{#if template?.default_agent_flavor_id && !flavors.some(f => f.id === template?.default_agent_flavor_id)}
						<option value={template.default_agent_flavor_id} disabled={form.default_agent_flavor_id !== template.default_agent_flavor_id}>
							{t('templateModal.missingFlavor', { id: template.default_agent_flavor_id })}
						</option>
					{/if}
					{#each flavors as f (f.id)}
						<option value={f.id}>{t('create.flavorOption', { name: `${f.display_name || f.name} · ${f.id}`, cpus: f.vcpus, ram: f.ram / 1024 })}</option>
					{/each}
				</SelectInput>
			</Field>
			{#if flavorState === 'loading'}
				<p role="status" class="text-sm text-ink-2">{t('apps.flavorsLoading')}</p>
			{:else if flavorState === 'error'}
				<Alert tone="danger">
					{t('apps.flavorsError')}
					{#snippet actions()}<button type="button" class="text-sm underline" onclick={() => flavorAttempt++}>{t('apps.retry')}</button>{/snippet}
				</Alert>
			{:else if !flavors.length}
				<p role="status" class="text-sm text-ink-2">{t('templateModal.emptyFlavors')}</p>
			{/if}

			<div>
				<span class="block text-xs text-ink-2 uppercase tracking-wide mb-1.5">{t('form.osType')}</span>
				<div class="flex gap-2">
					<button
						type="button"
						onclick={() => (form.os_type = 'ubuntu')}
						class="flex-1 px-3 py-2 rounded-lg border text-sm transition-colors {form.os_type === 'ubuntu' ? 'border-action-warm bg-surface-selected/30 text-ink-0' : 'border-line-2 bg-surface-sunken text-ink-2 hover:border-line-2'}"
					>Ubuntu</button>
					<button
						type="button"
						onclick={() => (form.os_type = 'fcos')}
						class="flex-1 px-3 py-2 rounded-lg border text-sm transition-colors {form.os_type === 'fcos' ? 'border-orange-500 bg-orange-900/30 text-ink-0' : 'border-line-2 bg-surface-sunken text-ink-2 hover:border-line-2'}"
					>CoreOS</button>
				</div>
			</div>

			<label class="flex items-center gap-2 cursor-pointer text-sm text-ink-2">
				<input type="checkbox" bind:checked={form.public_visible} class="accent-blue-500" />
				{t('templateModal.public')}
			</label>
		</div>

		{#if error}
			<div class="mt-4 text-red-400 text-xs bg-red-900/20 border border-red-800 rounded px-3 py-2">{error}</div>
		{/if}

		<div class="flex justify-end gap-3 mt-6">
			<button onclick={onClose} disabled={saving} class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0">{t('actions.cancel')}</button>
			<button
				onclick={save}
				disabled={!canSave}
				class="px-5 py-2 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm text-sm font-medium rounded-lg"
			>
				{#if saving}<LoadingState variant="control" label="" aria-hidden="true" class="mr-1.5" />{/if}{saving ? t('state.saving') : isEdit ? t('actions.edit') : t('actions.create')}
			</button>
		</div>
	</div>
</div>

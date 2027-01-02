<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import type { DirectoryDomain } from '$lib/types/adminDirectory';
	import TargetDomainField from '$lib/components/admin/domains/TargetDomainField.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { projectNames } from '$lib/stores/projectNames';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { t as tc } from '$lib/i18n/ns/common';

	let {
		open = $bindable(false),
		domains,
		initialDomainId = '',
		onCreated,
	}: {
		open: boolean;
		domains: DirectoryDomain[];
		/** Preselected when the table is already filtered to one domain. */
		initialDomainId?: string;
		onCreated: (project: { id: string | null; name: string; domain_id: string }) => void;
	} = $props();

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);

	// The server refuses the identity-only and the personal domain, so they are not offered.
	const targets = $derived(domains.filter((domain) => domain.enabled && domain.kind !== 'account' && domain.kind !== 'personal'));
	let domainId = $state('');
	let form = $state({ name: '', description: '', enabled: true });
	let creating = $state(false);
	let createError = $state('');
	let generation = 0;
	onDestroy(() => { generation += 1; });

	$effect(() => {
		void token; void projectId;
		generation += 1;
		creating = false;
		if (open) {
			form = { name: '', description: '', enabled: true };
			createError = '';
			untrack(() => { domainId = targets.some((domain) => domain.id === initialDomainId) ? initialDomainId : ''; });
		}
	});

	async function createProject() {
		if (!domainId || creating) return;
		const request = generation;
		const requestDomain = domainId;
		const requestToken = token;
		const requestProject = projectId;
		const requestName = form.name;
		const owns = () => request === generation && open && domainId === requestDomain && token === requestToken && projectId === requestProject;
		creating = true;
		createError = '';
		const namesScope = projectNames.scope(token, projectId);
		projectNames.invalidate(namesScope);
		try {
			const created = await api.post<{ id?: unknown } | null>(
				`/api/v1/admin/projects?domain_id=${encodeURIComponent(requestDomain)}`,
				{ name: requestName, description: form.description || null, enabled: form.enabled, domain_id: requestDomain },
				requestToken,
				requestProject,
			);
			projectNames.invalidate(namesScope);
			if (!owns()) return;
			open = false;
			onCreated({ id: typeof created?.id === 'string' ? created.id : null, name: requestName, domain_id: requestDomain });
		} catch (e) {
			if (owns()) createError = e instanceof ApiError ? e.message : t('projectCreate.failed');
		} finally {
			if (owns()) creating = false;
		}
	}
</script>

{#if open}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }}
		class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
		onclick={() => { open = false; createError = ''; }}
		role="dialog" aria-modal="true" tabindex="-1"
	>
		<div
			class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]"
			data-tour="admin-projects-create-form"
			onclick={(e) => e.stopPropagation()}
			role="none"
		>
			<h2 class="text-lg font-semibold text-ink-0 mb-5">{t('projectCreate.title')}</h2>
			{#if createError}
				<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{createError}</div>
			{/if}
			<div class="space-y-4">
				<TargetDomainField id="admin-project-create-domain" bind:value={domainId} domains={targets} help={t('directory.projectTargetHelp')} disabled={creating} />
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-adminprojectcreatemodal-72">{t('form.name')}</label>
					<input id="field-adminprojectcreatemodal-72" bind:value={form.name} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm" />
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-adminprojectcreatemodal-76">{t('form.description')}</label>
					<input id="field-adminprojectcreatemodal-76" bind:value={form.description} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm" />
				</div>
				<div class="flex items-center gap-3">
					<button
						type="button"
						role="switch"
						aria-label={t('projectCreate.enabledLabel')}
						aria-checked={form.enabled}
						onclick={() => (form.enabled = !form.enabled)}
						class="relative w-11 h-6 rounded-full transition-colors {form.enabled ? 'bg-action-warm' : 'bg-surface-selected'}"
					><span class="absolute top-0.5 left-0.5 w-5 h-5 bg-surface-base rounded-full transition-transform {form.enabled ? 'translate-x-5' : ''}"></span></button>
					<span class="text-sm text-ink-2">{form.enabled ? t('state.enabled') : t('state.disabled')}</span>
				</div>
			</div>
			<div class="flex justify-end gap-3 mt-6">
				<button onclick={() => { open = false; createError = ''; }} class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg">{tc('actions.cancel')}</button>
				<button aria-busy={creating} onclick={createProject} disabled={creating || !domainId || !form.name} data-tour="admin-projects-create-submit" class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg disabled:opacity-30">{#if creating}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" />{t('state.creating')}</span>{:else}{t('actions.create')}{/if}</button>
			</div>
		</div>
	</div>
{/if}

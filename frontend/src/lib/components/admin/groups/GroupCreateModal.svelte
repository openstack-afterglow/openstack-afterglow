<script lang="ts">
	import { untrack } from 'svelte';
	import type { DirectoryDomain } from '$lib/types/adminDirectory';
	import TargetDomainField from '$lib/components/admin/domains/TargetDomainField.svelte';
		import LoadingState from '$lib/components/ui/LoadingState.svelte';
		import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { t as tc } from '$lib/i18n/ns/common';

	interface Props {
		open: boolean;
		creating: boolean;
		error: string;
		domains: DirectoryDomain[];
		/** Chosen beforehand when the table is already filtered to one domain. */
		initialDomainId?: string;
		onCreate: (name: string, description: string, domainId: string) => Promise<boolean>;
	}

	let { open = $bindable(), creating, error, domains, initialDomainId = '', onCreate }: Props = $props();

	// The identity-only and the personal domain have no groups to manage, so they are not offered.
	const targets = $derived(domains.filter((domain) => domain.enabled && domain.kind !== 'account' && domain.kind !== 'personal'));
	let domainId = $state('');
	let form = $state({ name: '', description: '' });
	$effect(() => {
		if (open) untrack(() => { domainId = targets.some((domain) => domain.id === initialDomainId) ? initialDomainId : ''; });
	});

	async function handleCreate() {
		const ok = await onCreate(form.name, form.description, domainId);
		if (ok) {
			form = { name: '', description: '' };
			open = false;
		}
	}
</script>

{#if open}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }}
		class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
		onclick={(event) => { if (event.target === event.currentTarget) (() => { open = false; })(); }}
		role="dialog" aria-modal="true"
		tabindex="-1"
	>
		<div
			class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]"
		>
			<h2 class="text-lg font-semibold text-ink-0 mb-5">{t('groupCreate.title')}</h2>
			{#if error}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>{/if}
			<div class="space-y-4" data-tour="admin-groups-create-fields">
				<TargetDomainField id="field-groupcreatemodal-domain" bind:value={domainId} domains={targets} help={t('groupCreate.domainHelp')} disabled={creating} />
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-groupcreatemodal-38">{t('form.name')}</label>
					<input id="field-groupcreatemodal-38" bind:value={form.name} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm" />
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-groupcreatemodal-42">{t('form.description')}</label>
					<input id="field-groupcreatemodal-42" bind:value={form.description} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm" />
				</div>
			</div>
			<div class="flex justify-end gap-3 mt-6">
				<button onclick={() => { open = false; }} class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg">{tc('actions.cancel')}</button>
				<button aria-busy={creating} onclick={handleCreate} disabled={creating || !form.name || !domainId} data-tour="admin-groups-create-submit" class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg disabled:opacity-30">{#if creating}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" />{t('state.creating')}</span>{:else}{t('actions.create')}{/if}</button>
			</div>
		</div>
	</div>
{/if}

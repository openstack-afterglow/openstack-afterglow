<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import type { Group } from '$lib/types/adminGroup';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { t as tc } from '$lib/i18n/ns/common';

	interface Props {
		target: Group | null;
		updating: boolean;
		error: string;
		/** The name of the group's domain. Keystone cannot move a group, so it is only shown. */
		domainName: string;
		onSave: (form: { name: string; description: string }) => Promise<boolean>;
	}

	let { target = $bindable(), updating, error, domainName, onSave }: Props = $props();

	let editName = $state('');
	let editDesc = $state('');

	$effect(() => {
		if (target) {
			editName = target.name;
			editDesc = target.description;
		}
	});

	async function handleSave() {
		const ok = await onSave({ name: editName, description: editDesc });
		if (ok) {
			target = null;
		}
	}
</script>

{#if target}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		use:dialogFocus={{ enabled: true, onEscape: () => (target = null) }}
		class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
		onclick={(event) => { if (event.target === event.currentTarget) (() => { target = null; })(); }}
		role="dialog" aria-modal="true"
		tabindex="-1"
	>
		<div
			class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]"
		>
			<h2 class="text-lg font-semibold text-ink-0 mb-5">{t('groupEdit.title')}</h2>
			{#if error}<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>{/if}
			<div class="space-y-4">
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-groupeditmodal-47">{t('form.name')}</label>
					<input id="field-groupeditmodal-47" bind:value={editName} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm" />
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide" for="field-groupeditmodal-51">{t('form.description')}</label>
					<input id="field-groupeditmodal-51" bind:value={editDesc} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm" />
				</div>
				<dl class="space-y-1 text-xs text-ink-2 [overflow-wrap:anywhere]">
					<div><dt class="inline">{t('directory.domain')}:</dt> <dd class="inline">{domainName}</dd></div>
					<div><dt class="inline">ID:</dt> <dd class="inline font-mono">{target.id}</dd></div>
				</dl>
			</div>
			<div class="flex justify-end gap-3 mt-6">
				<button onclick={() => { target = null; }} class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg">{tc('actions.cancel')}</button>
				<button aria-busy={updating} onclick={handleSave} disabled={updating} class="px-4 py-2 bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm font-medium rounded-lg disabled:opacity-30">{#if updating}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" />{t('state.updating')}</span>{:else}{t('groupEdit.submit')}{/if}</button>
			</div>
		</div>
	</div>
{/if}

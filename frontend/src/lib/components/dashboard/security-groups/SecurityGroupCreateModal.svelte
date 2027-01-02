<script lang="ts">
	import { t } from '$lib/i18n/ns/network-resources';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';

	let {
		open = $bindable(),
		onCreate,
	}: {
		open: boolean;
		onCreate: (form: { name: string; description: string }) => Promise<string | true>;
	} = $props();

	let form = $state({ name: '', description: '' });
	let submitting = $state(false);
	let error = $state('');

	$effect(() => {
		if (!open) {
			form = { name: '', description: '' };
			error = '';
		}
	});

	async function handleCreate() {
		if (!form.name.trim()) return;
		submitting = true;
		error = '';
		const result = await onCreate({ ...form });
		if (result === true) {
			open = false;
		} else {
			error = result;
		}
		submitting = false;
	}
</script>

{#if open}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }}
		class="motion-fade fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
		onclick={() => { open = false; }}
		role="dialog"
		aria-modal="true"
		tabindex="-1"
	>
		<div
			class="motion-pop bg-surface-sunken border border-line-2 rounded-xl p-6 w-full max-w-sm mx-4"
			onclick={(e) => e.stopPropagation()}
			role="none"
		>
			<h3 class="text-lg font-semibold text-ink-0 mb-4">{t('securityGroup.create.title')}</h3>
			<div class="space-y-3 mb-4">
				<div>
					<label class="block text-xs text-ink-2 mb-1">{t('securityGroup.create.name')}
						<input
							data-tour-name
							bind:value={form.name}
							placeholder={t('securityGroup.create.namePlaceholder')}
							class="w-full bg-surface-selected border border-line-2 rounded px-3 py-2 text-sm text-ink-1 placeholder-ink-3 focus:border-action-warm focus:outline-none mt-1"
						/>
					</label>
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1">{t('securityGroup.create.description')}
						<input
							bind:value={form.description}
							placeholder={t('securityGroup.create.descriptionPlaceholder')}
							class="w-full bg-surface-selected border border-line-2 rounded px-3 py-2 text-sm text-ink-1 placeholder-ink-3 focus:border-action-warm focus:outline-none mt-1"
						/>
					</label>
				</div>
			</div>
			{#if error}
				<p class="text-xs text-red-400 mb-3">{error}</p>
			{/if}
			<div class="flex gap-2">
				<button
					onclick={handleCreate}
					disabled={submitting || !form.name.trim()}
					aria-busy={submitting}
					class="flex-1 inline-flex items-center justify-center gap-1.5 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm text-sm py-2 rounded transition-colors"
				>
					{#if submitting}<LoadingState variant="control" label="" />{/if}{submitting ? t('securityGroup.create.creating') : t('securityGroup.create.submit')}
				</button>
				<button
					onclick={() => { open = false; }}
					class="flex-1 bg-surface-selected hover:bg-surface-selected text-ink-2 text-sm py-2 rounded transition-colors"
				>{t('securityGroup.actions.cancel')}</button>
			</div>
		</div>
	</div>
{/if}

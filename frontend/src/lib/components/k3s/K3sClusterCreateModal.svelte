<script lang="ts">
	import { t } from '$lib/i18n/ns/drover';
	import type { ClusterTemplate, CreateClusterForm } from '$lib/types/cluster';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { Alert, Button } from '$lib/components/ui';
	import { canWrite } from '$lib/stores/auth';

	let {
		open = $bindable(),
		templates,
		onCreate,
	}: {
		open: boolean;
		templates: ClusterTemplate[];
		onCreate: (form: CreateClusterForm) => Promise<string | true>;
	} = $props();

	let form = $state<CreateClusterForm>({
		name: '',
		cluster_template_id: '',
		node_count: 1,
		master_count: 1,
		keypair: '',
	});
	let creating = $state(false);
	let error = $state('');

	$effect(() => {
		if (!open) {
			form = { name: '', cluster_template_id: templates[0]?.id ?? '', node_count: 1, master_count: 1, keypair: '' };
			error = '';
			creating = false;
		}
	});

	$effect(() => {
		if (open && templates.length > 0 && !form.cluster_template_id) {
			form.cluster_template_id = templates[0].id;
		}
	});

	async function submit() {
		if (!$canWrite) return;
		if (!form.name.trim() || !form.cluster_template_id) return;
		creating = true;
		error = '';
		const result = await onCreate({ ...form });
		if (result === true) {
			open = false;
		} else {
			error = result;
		}
		creating = false;
	}
</script>

{#if open && $canWrite}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }}
		class="motion-fade fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
		onclick={() => { open = false; error = ''; }}
		role="dialog"
		aria-modal="true"
		tabindex="-1"
	>
		<div data-tour="containers-clusters-create-form" class="motion-pop bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]" onclick={(e) => e.stopPropagation()} role="none">
			<h2 class="text-lg font-semibold text-ink-0 mb-5">{t('clusterCreate.title')}</h2>
			<div class="space-y-4">
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('clusterCreate.name')}
						<input data-tour-name bind:value={form.name} type="text" placeholder={t('clusterCreate.namePlaceholder')} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
					</label>
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('clusterCreate.template')}
						<select data-tour={templates.length > 0 ? 'containers-clusters-create-template' : undefined} bind:value={form.cluster_template_id} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5">
							{#each templates as template}
								<option value={template.id}>{t('clusterCreate.templateOption', { name: template.name, coe: template.coe })}</option>
							{/each}
						</select>
					</label>
				</div>
				<div class="grid grid-cols-2 gap-3">
					<div>
						<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('clusterCreate.masterCount')}
							<input bind:value={form.master_count} type="number" min="1" max="5" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
						</label>
					</div>
					<div>
						<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('clusterCreate.workerCount')}
							<input bind:value={form.node_count} type="number" min="1" max="50" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
						</label>
					</div>
				</div>
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('clusterCreate.keypair')}
						<input bind:value={form.keypair} type="text" placeholder={t('clusterCreate.keypairPlaceholder')} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
					</label>
				</div>
			</div>
			{#if error}<Alert tone="danger" class="mt-3">{error}</Alert>{/if}
			{#if creating}<LoadingState variant="inline" label={t('clusterCreate.creating')} class="mt-4" />{/if}
			<div class="flex justify-end gap-3 mt-6">
				<button onclick={() => { open = false; error = ''; }} class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0 transition-colors">{t('clusterCreate.cancel')}</button>
				<Button onclick={submit} disabled={!$canWrite || creating || !form.name || !form.cluster_template_id} ariaBusy={creating} dataTour="containers-clusters-create-submit">
					{#if creating}<LoadingState variant="control" label="" />{t('clusterCreate.creating')}{:else}{t('clusterCreate.create')}{/if}
				</Button>
			</div>
		</div>
	</div>
{/if}

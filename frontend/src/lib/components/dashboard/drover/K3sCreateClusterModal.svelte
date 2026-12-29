<script lang="ts">
	import { applicationText, applicationTitle, t } from '$lib/i18n/ns/drover-pages';
	import { tick, untrack } from 'svelte';
	import ApplicationInputs from './ApplicationInputs.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { applicationTemplates, tooSmall, type ApplicationTemplate, type ApplicationRequest } from '$lib/api/k3sApplications';
	import RichText from '$lib/i18n/RichText.svelte';
	import { api } from '$lib/api/client';
	import { k3sPermissions } from '$lib/stores/k3sPermissions';
	import type { K3sFlavor, K3sNetwork, K3sKeypair, K3sClusterTemplate } from '$lib/types/k3s';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import Field from '$lib/components/ui/Field.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';

	let {
		open = $bindable(false),
		token,
		projectId,
		createError = '',
		creating = false,
		onCreate,
	}: {
		open?: boolean;
		token?: string;
		projectId?: string;
		createError?: string;
		creating?: boolean;
		onCreate: (form: {
			name: string;
			agent_count: number;
			agent_flavor_id: string;
			network_id: string;
			key_name: string;
			os_type: string;
			template_id?: string;
			master_count: number;
			stampede_enabled: boolean;
			application_template?: ApplicationRequest;
		}) => void;
	} = $props();

	let form = $state({ name: '', agent_count: 1, agent_flavor_id: '', network_id: '', key_name: '', os_type: 'ubuntu', template_id: '', master_count: 1, stampede_enabled: true });
	let flavors = $state<K3sFlavor[]>([]);
	let networks = $state<K3sNetwork[]>([]);
	let keypairs = $state<K3sKeypair[]>([]);
	let templates = $state<K3sClusterTemplate[]>([]);

	let catalogue = $state<'loading' | 'ready' | 'error'>('loading');
	let catalogueAttempt = $state(0);
	let applications = $state<ApplicationTemplate[]>([]);
	let step = $state<'choose' | 'configure'>('choose');
	let flavorState = $state<'loading' | 'ready' | 'error'>('loading');
	let flavorAttempt = $state(0);
	let stepHeading = $state<HTMLHeadingElement>();
	const maxAgents = 10;
	let applicationId = $state('');
	let applicationForm = $state<{ take: () => ApplicationRequest["inputs"] }>();
	let applicationValid = $state(false);
	const application = $derived(applications.find(item => item.id === applicationId));
	function fitsAgent(item: ApplicationTemplate, flavor: K3sFlavor) {
		return flavor.eligibility?.selectable !== false && flavor.vcpus >= item.minimum.agent_cpu && flavor.ram >= item.minimum.agent_memory_mib;
	}
	function bestFlavor(item: ApplicationTemplate) {
		return flavors.filter(f => fitsAgent(item, f)).sort((a, b) => a.vcpus - b.vcpus || a.ram - b.ram || a.disk - b.disk)[0];
	}
	function isBlocked(item: ApplicationTemplate) {
		if (item.minimum.servers > 3 || item.minimum.agents > maxAgents) return 'apps.nodeLimit';
		if (!item.minimum.agents) return undefined;
		if (flavorState === 'loading') return 'apps.flavorsLoading';
		if (flavorState === 'error') return 'apps.flavorsError';
		return bestFlavor(item) ? undefined : 'apps.noMatchingFlavor';
	}
	function choose(item?: ApplicationTemplate) {
		if (item && isBlocked(item)) return;
		if (item?.id !== applicationId || !item) {
			form.template_id = '';
			form.master_count = item && item.minimum.servers > 1 ? 3 : 1;
			form.agent_count = item ? item.minimum.agents : 1;
			form.agent_flavor_id = item?.minimum.agents ? bestFlavor(item)?.id ?? '' : '';
		}
		applicationId = item?.id ?? '';
		goTo('configure');
	}
	async function goTo(next: typeof step) {
		applicationValid = false;
		step = next;
		await tick();
		stepHeading?.focus();
	}
	const undersized = $derived(application && (
		tooSmall(application, form.master_count, form.agent_count) ||
		(form.agent_count > 0 && !flavors.some(f => f.id === form.agent_flavor_id && fitsAgent(application, f)))
	));
	const submitDisabled = $derived(step !== 'configure' || !$k3sPermissions.editClusters || creating || !form.name.trim() ||
		!Number.isInteger(form.agent_count) || form.agent_count < 0 || form.agent_count > maxAgents ||
		!!application && (!applicationValid || !!undersized));
	$effect(() => {
		const scopedProject = projectId;
		catalogueAttempt;
		catalogue = 'loading';
		applications = [];
		if (!open || !$k3sPermissions.editClusters) return;
		const controller = new AbortController();
		void applicationTemplates({ token: untrack(() => token), projectId: scopedProject, signal: controller.signal })
			.then(items => {
				if (controller.signal.aborted) return;
				if (!Array.isArray(items)) throw new Error('Invalid application catalogue');
				applications = items;
				catalogue = 'ready';
			})
			.catch(() => { if (!controller.signal.aborted) catalogue = 'error'; });
		return () => controller.abort();
	});

	function submit() {
		if (submitDisabled || (application && !applicationForm)) return;
		const inputs = application && applicationForm ? applicationForm.take() : undefined;
		open = false;
		onCreate({ ...form, key_name: $k3sPermissions.adminCredentials ? form.key_name : '', template_id: form.template_id || undefined,
			...(application && inputs ? { application_template: { id: application.id, inputs } } : {}) });
	}

	// Reset drafts on a real scope/open boundary, not on routine token renewal.
	$effect(() => {
		const scopedProject = projectId;
		if (!open || !$k3sPermissions.editClusters) return;
		let current = true;
		form = { name: '', agent_count: 1, agent_flavor_id: '', network_id: '', key_name: '', os_type: 'ubuntu', template_id: '', master_count: 1, stampede_enabled: true };
		step = 'choose';
		applicationId = '';
		applicationValid = false;
		networks = []; keypairs = []; templates = [];
		const scopedToken = untrack(() => token);
		void api.get<K3sNetwork[]>('/api/v1/networks', scopedToken, scopedProject)
			.then(items => { if (current) networks = items; }).catch(() => {});
		void api.get<K3sClusterTemplate[]>('/api/v1/k3s/cluster-templates', scopedToken, scopedProject)
			.then(items => { if (current) templates = items; }).catch(() => {});
		if (untrack(() => $k3sPermissions.adminCredentials)) {
			void api.get<K3sKeypair[]>('/api/v1/keypairs', scopedToken, scopedProject)
				.then(items => { if (current) keypairs = items; }).catch(() => {});
		}
		return () => { current = false; };
	});

	$effect(() => {
		const scopedProject = projectId;
		flavorAttempt;
		if (!open || !$k3sPermissions.editClusters) return;
		flavors = [];
		flavorState = 'loading';
		let current = true;
		void api.get<K3sFlavor[]>('/api/v1/flavors', untrack(() => token), scopedProject)
			.then(items => { if (current) { flavors = items; flavorState = 'ready'; } })
			.catch(() => { if (current) flavorState = 'error'; });
		return () => { current = false; };
	});

	function applyTemplate(templateId: string) {
		form.template_id = templateId;
		const tmpl = templates.find(template => template.id === templateId);
		if (!tmpl) return;
		if (tmpl.default_node_count !== undefined) form.agent_count = tmpl.default_node_count;
		if (tmpl.default_agent_flavor_id) form.agent_flavor_id = tmpl.default_agent_flavor_id;
		if (tmpl.os_type) form.os_type = tmpl.os_type;
	}

</script>

{#if open && $k3sPermissions.editClusters}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }} class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
		onclick={() => { open = false; }}
		role="dialog" aria-modal="true" aria-labelledby="drover-create-title" tabindex="-1"
>
		<div data-tour="drover-create-form" class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-2xl max-h-[calc(100dvh-2rem)] overflow-y-auto mx-4 shadow-[var(--shadow-restraint)]"
			onclick={(e) => e.stopPropagation()} role="none">
			<h2 id="drover-create-title" class="text-lg font-semibold text-ink-0 mb-5">{t('cluster.createTitle')}</h2>
			<div class="space-y-4">
				{#if step === 'choose'}
					<h3 bind:this={stepHeading} tabindex="-1" class="font-semibold text-ink-0">{t('apps.workloadChoice')}</h3>
					<button type="button" onclick={() => choose()} class="w-full rounded-lg border border-line-2 p-3 text-start text-sm font-semibold text-ink-0 hover:border-action-warm">{t('apps.plainCluster')}</button>
				{#if catalogue === 'loading'}
					<p role="status" class="text-sm text-ink-2">{t('apps.catalogueLoading')}</p>
				{:else if catalogue === 'error'}
					<Alert tone="danger">
						{t('apps.catalogueError')}
						{#snippet actions()}<button type="button" class="text-sm underline" onclick={() => catalogueAttempt++}>{t('apps.retry')}</button>{/snippet}
					</Alert>
				{:else if !applications.length}
					<p role="status" class="text-sm text-ink-2">{t('apps.catalogueEmpty')}</p>
				{:else}
					{#if flavorState === 'error' && applications.some(item => item.minimum.agents > 0)}
						<Alert tone="danger">
							{t('apps.flavorsError')}
							{#snippet actions()}<button type="button" class="text-sm underline" onclick={() => flavorAttempt++}>{t('apps.retry')}</button>{/snippet}
						</Alert>
					{/if}
					<div class="grid gap-2 sm:grid-cols-2">
						{#each applications as item (item.id)}
							{@const blocked = isBlocked(item)}
							<button type="button" aria-label={applicationTitle(item)} disabled={!!blocked} onclick={() => choose(item)} class="rounded-lg border border-line-2 p-3 text-start text-sm hover:border-action-warm disabled:cursor-not-allowed">
								<span class="block break-words font-semibold text-ink-0">{applicationTitle(item)}</span>
								<span class="mt-1 block text-ink-2">{applicationText(item, 'description') ?? t('apps.genericTemplate')}</span>
								<span class="mt-1 block text-ink-2">{t('apps.minimum', { servers: item.minimum.servers, agents: item.minimum.agents, serverCpu: item.minimum.server_cpu, serverMemory: item.minimum.server_memory_mib, agentCpu: item.minimum.agent_cpu, agentMemory: item.minimum.agent_memory_mib })}</span>
								{#if blocked}<span class="mt-1 block font-medium text-ink-0">{t(blocked)}</span>{/if}
							</button>
						{/each}
					</div>
				{/if}
				{:else}
				<h3 bind:this={stepHeading} tabindex="-1" class="font-semibold text-ink-0">{application ? applicationTitle(application) : t('apps.plainCluster')}</h3>
				{#if application}<p class="text-sm text-ink-2">{t('apps.serverFlavorNote')}</p>{/if}
				{#if !application && templates.length > 0}
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('create.template')}
						<select
							value={form.template_id}
							onchange={(e) => applyTemplate((e.target as HTMLSelectElement).value)}
							class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5"
						>
							<option value="">{t('create.noTemplate')}</option>
							{#each templates as template}
								<option value={template.id}>{template.name}{template.description ? ` — ${template.description}` : ''}</option>
							{/each}
						</select>
					</label>
				</div>
				{/if}
				<div data-tour="drover-name">
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('create.name')}
						<input data-tour-name bind:value={form.name} type="text" placeholder={t('create.namePlaceholder')}
							class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
					</label>
				</div>
				<div data-tour="drover-os">
					<span class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('form.osType')}</span>
					<div class="flex gap-2 mt-1.5">
						<button type="button"
							onclick={() => form.os_type = 'ubuntu'}
							class="flex-1 flex items-center gap-2 px-3 py-2.5 rounded-lg border text-sm transition-colors {form.os_type === 'ubuntu' ? 'border-action-warm bg-surface-selected/30 text-ink-0' : 'border-line-2 bg-surface-sunken text-ink-2 hover:border-line-2'}">
							<span class="text-base">🐧</span>
							<div class="text-left">
								<div class="font-medium leading-none">Ubuntu</div>
								<div class="text-xs text-ink-2 mt-0.5">cloud-init</div>
							</div>
						</button>
						<button type="button"
							onclick={() => form.os_type = 'fcos'}
							class="flex-1 flex items-center gap-2 px-3 py-2.5 rounded-lg border text-sm transition-colors {form.os_type === 'fcos' ? 'border-orange-500 bg-orange-900/30 text-ink-0' : 'border-line-2 bg-surface-sunken text-ink-2 hover:border-line-2'}">
							<span class="text-base">🔴</span>
							<div class="text-left">
								<div class="font-medium leading-none">CoreOS</div>
								<div class="text-xs text-ink-2 mt-0.5">Ignition</div>
							</div>
						</button>
					</div>
					{#if form.os_type === 'fcos'}
						<div class="mt-2 text-xs text-orange-400/80 bg-orange-900/10 border border-orange-800/40 rounded px-2.5 py-1.5">
							<RichText segments={t.rich('create.fcosHelp')} classes={{ code: 'font-mono' }} />
						</div>
					{/if}
				</div>
				<div data-tour="drover-masters">
						<span class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('create.masters')}</span>
						<div class="flex gap-2 mt-1.5">
							<button type="button"
								disabled={!!application && application.minimum.servers > 1}
								onclick={() => form.master_count = 1}
								class="flex-1 px-3 py-2 rounded-lg border text-sm transition-colors {form.master_count === 1 ? 'border-action-warm bg-surface-selected/30 text-ink-0' : 'border-line-2 bg-surface-sunken text-ink-2 hover:border-line-2'}">
								{t('create.singleMaster')}
							</button>
							<button type="button"
								onclick={() => form.master_count = 3}
								class="flex-1 px-3 py-2 rounded-lg border text-sm transition-colors {form.master_count === 3 ? 'border-purple-500 bg-purple-900/30 text-ink-0' : 'border-line-2 bg-surface-sunken text-ink-2 hover:border-line-2'}">
								3 (HA)
							</button>
						</div>
						{#if form.master_count === 3}
							<p class="mt-1.5 text-xs text-purple-400/80">
								{t('create.haHelp')}
							</p>
						{/if}
					</div>
				<div data-tour="drover-agents">
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('create.agents')}
						<input bind:value={form.agent_count} type="number" min={application?.minimum.agents ?? 0} max={maxAgents}
							class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
					</label>
				</div>
				<div data-tour="drover-flavor">
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('create.flavor')}
						<select bind:value={form.agent_flavor_id}
							class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5">
							<option value="">{t('create.defaultFlavor')}</option>
							{#each flavors as f}
								<option value={f.id} disabled={application ? !fitsAgent(application, f) : f.eligibility?.selectable === false}>
									{t(f.eligibility && !f.eligibility.selectable ? 'create.flavorExceeded' : 'create.flavorOption', { name: f.display_name ? `${f.display_name} (${f.name} · ${f.id})` : f.name, cpus: f.vcpus, ram: f.ram / 1024 })}
								</option>
							{/each}
						</select>
					</label>
				</div>
				<div>
					<Field label={t('create.providerNetwork')} for="drover-provider-network"
						help={t('create.providerHelp')}>
						<SelectInput id="drover-provider-network" bind:value={form.network_id}>
							<option value="">{t('create.defaultNetwork')}</option>
							{#each networks.filter(n => n.is_external) as n}
								<option value={n.id}>{n.name || n.id.slice(0,12)}</option>
							{/each}
						</SelectInput>
					</Field>
				</div>
                {#if $k3sPermissions.adminCredentials}
				<div>
					<label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('create.keypair')}
						<select bind:value={form.key_name}
							class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5">
							<option value="">{t('state.none')}</option>
							{#each keypairs as kp}
								<option value={kp.name}>{kp.name}</option>
							{/each}
						</select>
					</label>
				</div>
                {/if}

				<!-- Stampede 오토스케일 모드 -->
				<div class="border border-line-2 rounded-lg p-3 bg-surface-sunken/50">
					<div class="flex items-center justify-between">
						<div class="flex items-center gap-2">
							<span class="text-sm font-medium text-ink-1">{t('create.stampedeMode')}</span>
							<span class="text-xs bg-yellow-900/60 text-yellow-400 border border-yellow-700/50 rounded px-1.5 py-0.5 leading-none">{t('state.development')}</span>
						</div>
						<button
							type="button"
							role="switch"
							aria-checked={form.stampede_enabled}
							aria-label={t('create.stampedeMode')}
							onclick={() => form.stampede_enabled = !form.stampede_enabled}
							class="relative inline-flex h-5 w-9 flex-shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 focus:outline-none focus-visible:shadow-[var(--focus-ring)] {form.stampede_enabled ? 'bg-action-warm' : 'bg-surface-selected'}"
						>
							<span
								class="pointer-events-none inline-block h-4 w-4 transform rounded-full bg-surface-base shadow ring-0 transition duration-200 ease-in-out {form.stampede_enabled ? 'translate-x-4' : 'translate-x-0'}"
							></span>
						</button>
					</div>
					<p class="mt-1.5 text-xs text-ink-2">
						{t('create.stampedeHelp')}
					</p>
					{#if form.stampede_enabled}
						<div class="mt-2 text-xs text-yellow-400/90 bg-yellow-900/10 border border-yellow-800/40 rounded px-2.5 py-1.5">
							<RichText segments={t.rich('create.stampedeWarning')} classes={{ code: 'font-mono' }} />
						</div>
					{/if}
				</div>
				{#if application}
					{#key application.id}
						<ApplicationInputs template={application} bind:this={applicationForm} bind:valid={applicationValid} />
					{/key}
					{#if undersized}<Alert tone="warning">{t('apps.tooSmall')}</Alert>{/if}
				{/if}
				{/if}
			</div>
			{#if createError}
				<div class="mt-4 text-red-400 text-xs bg-red-900/20 border border-red-800 rounded px-3 py-2">{createError}</div>
			{/if}
			<div class="flex flex-wrap justify-end gap-3 mt-6">
				<button onclick={() => open = false}
					class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0 transition-colors">{t('actions.cancel')}</button>
				{#if step === 'configure'}
				<button type="button" onclick={() => goTo('choose')} class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0">{t('apps.changeWorkload')}</button>
                <button data-tour="drover-create-submit" onclick={submit} disabled={submitDisabled}
					class="px-5 py-2 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm text-sm font-medium rounded-lg transition-colors">
					{t('actions.create')}
				</button>
				{/if}
			</div>
		</div>
	</div>
{/if}

<script lang="ts">
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Field, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-protection';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { ProtectionChoice, ProtectionOptions, ProtectionPlan, QuotaRow } from '$lib/types/residentProtection';
	import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
	import { choiceBody, validChoice } from '$lib/utils/residentProtection';

	/** What to keep, what it needs of the quota, and the consent. Used for one, several and new instances. */
	let { choice = $bindable(), ready = $bindable(false), residentIds = [], newDiskGb, window, token, projectId, projects = [], disabled = false }: {
		choice: ProtectionChoice;
		/** The choice is complete, agreed to, and fits the quota. */
		ready?: boolean;
		residentIds?: readonly string[];
		newDiskGb?: number;
		window: ProtectionOptions['window'];
		token: string;
		projectId: string;
		projects?: readonly { id: string; name: string }[];
		disabled?: boolean;
	} = $props();
	const id = $props.id();
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const valid = $derived(validChoice(choice));
	// A plan is only shown for exactly the choice it was made for.
	const request = $derived(valid && (residentIds.length || newDiskGb) ? JSON.stringify({
		...choiceBody(choice), resident_ids: residentIds, ...(newDiskGb ? { new_disk_gb: newDiskGb } : {}),
	}) : '');
	let answer = $state.raw<{ request: string; plan: ProtectionPlan | null; problem?: string } | null>(null);
	let retry = $state(0);
	const current = $derived(answer?.request === request ? answer : null);
	const plan = $derived(current?.plan);

	$effect(() => { ready = Boolean(valid && choice.consent && plan?.fits); });
	$effect(() => {
		void retry;
		const body = request;
		if (!body) return;
		const controller = new AbortController();
		const timer = setTimeout(async () => {
			let next: ProtectionPlan | null = null;
			let problem: string | undefined;
			try {
				next = await api.post<ProtectionPlan>('/api/v1/gpu-reservations/resident-protection/plan', JSON.parse(body),
					token, projectId, { signal: controller.signal });
			} catch (caught) {
				// Nothing can be turned on without the plan.
				if (caught instanceof ApiError) problem = reservationErrorCodeText(caught.message);
			}
			if (!controller.signal.aborted) answer = { request: body, plan: next, problem };
		}, 400);
		return () => { clearTimeout(timer); controller.abort(); };
	});

	function resourceLabel(row: QuotaRow): string {
		switch (row.resource) {
			case 'snapshots': return t('plan.snapshots');
			case 'gigabytes': return t('plan.gigabytes');
			case 'backups': return t('plan.backups');
			case 'backup_gigabytes': return t('plan.backupGigabytes');
		}
	}
	function total(row: QuotaRow): string {
		const sum = number.format(row.used + row.other_policies + row.needed + row.spare);
		return row.limit === null ? t('plan.unlimited', { resource: resourceLabel(row), total: sum })
			: t('plan.total', { resource: resourceLabel(row), total: sum, limit: number.format(row.limit) });
	}
	function set(field: 'snapshotDaily' | 'backupWeekly', event: Event): void {
		if (event.currentTarget instanceof HTMLInputElement) choice = { ...choice, [field]: event.currentTarget.valueAsNumber };
	}
	const text = (value: number) => Number.isNaN(value) ? '' : String(value);
</script>

<div class="space-y-4">
	<div class="grid gap-4 sm:grid-cols-2">
		<Field label={t('form.snapshotDaily')} for={`${id}-snapshots`} help={t('form.zeroHelp')} required>
			<TextInput id={`${id}-snapshots`} type="number" inputmode="numeric" min={0} max={30} step={1} required {disabled}
				value={text(choice.snapshotDaily)} oninput={(event) => set('snapshotDaily', event)} />
		</Field>
		<Field label={t('form.backupWeekly')} for={`${id}-backups`} help={t('form.fullBackups')} required>
			<TextInput id={`${id}-backups`} type="number" inputmode="numeric" min={0} max={30} step={1} required {disabled}
				value={text(choice.backupWeekly)} oninput={(event) => set('backupWeekly', event)} />
		</Field>
	</div>
	<p class="text-sm text-ink-2">{t('form.times', { start: window.start, end: window.end, timezone: window.timezone })}</p>

	{#if !valid}
		<p class="text-sm text-ink-2">{t('form.invalid')}</p>
	{:else if request}
		<div class="space-y-2" aria-live="polite">
			<p class="text-sm font-medium text-ink-0">{t('plan.title')}</p>
			{#if !current}
				<LoadingState variant="inline" />
			{:else if !plan}
				<Alert flat tone="danger">
					{current.problem ?? t('error.quotaUnavailable')}
					{#snippet actions()}<Button size="sm" variant="secondary" onclick={() => { answer = null; retry += 1; }}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
				</Alert>
			{:else}
				{#each plan.projects as project (project.project_id)}
					{#if plan.projects.length > 1}
						<p class="break-words text-sm text-ink-1">{projects.find(row => row.id === project.project_id)?.name ?? project.project_id}</p>
					{/if}
					<ul class="space-y-1 text-sm" role="list">
						{#each project.rows as row (row.resource)}
							<li>
								<span class={row.fits ? 'font-medium text-ink-1' : 'font-medium text-state-danger-text'}>{total(row)}</span>
								<span class="block text-xs text-ink-2">{t('plan.parts', {
									used: number.format(row.used), needed: number.format(row.needed),
									other: number.format(row.other_policies), spare: number.format(row.spare),
								})}</span>
							</li>
						{/each}
					</ul>
				{/each}
				{#each plan.refused as row (row.resident_id)}
					<Alert flat tone="danger">{row.name}: {reservationErrorCodeText(row.error_code) ?? t('error.diskUnproven')}</Alert>
				{/each}
				{#if plan.projects.some(project => !project.fits)}
					<Alert flat tone="danger">{t('error.quota')}</Alert>
				{:else if plan.fits}
					<p class="text-sm text-ink-2">{t('plan.fits')}</p>
				{/if}
			{/if}
		</div>
	{/if}

	<p class="text-sm text-ink-2">{t('form.crashConsistent')}</p>
	<label class="flex min-h-11 items-start gap-2 text-sm text-ink-0">
		<input type="checkbox" class="mt-1 shrink-0 accent-accent" checked={choice.consent} {disabled}
			onchange={(event) => { choice = { ...choice, consent: event.currentTarget.checked }; }} />
		{t('form.consent')}
	</label>
</div>

<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { tourTargetId } from '$lib/tutorial/target.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import { t as tr } from '$lib/i18n/ns/database';
	import { useDbInstanceDetailController } from '$lib/stores/dbInstanceDetailController.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import DbRestoreModal from '$lib/components/database/DbRestoreModal.svelte';
	import type { DbBackup } from '$lib/types/database';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { page } from '$app/state';
	import { isMockAuthActive } from '$lib/stores/auth';

	const s = useDbInstanceDetailController();

	let showRestoreModal = $state(false);
	let selectedBackup = $state<DbBackup | null>(null);

	const STUCK_MS = 6 * 3600 * 1000;
	function isStuck(b: DbBackup): boolean {
		return b.status === 'BUILDING' && (Date.now() - new Date(b.created_at).getTime()) > STUCK_MS;
	}

	let showBackupForm = $state(false);
	let newBackup = $state({ name: '', description: '' });
	// Tutorial anchors: only the backup this panel created; Trove deletes it only once it settles.
	const tourTarget = $derived(tourTargetId('databaseBackup', s.lastCreatedBackupId));
	const tourCreatedId = $derived(s.backups.find((b) => b.id === tourTarget)?.id ?? null);
	const tourDeleteId = $derived(s.backups.find((b) => b.id === tourCreatedId && (b.status === 'COMPLETED' || b.status === 'FAILED' || b.status === 'ERROR'))?.id ?? null);

	// 자동 백업 설정 폼 상태 (frequency + count 단순화)
	type Frequency = 'daily' | 'weekly' | 'monthly';
	let autoForm = $state<{ frequency: Frequency; count: number }>({ frequency: 'daily', count: 7 });
	let showAutoForm = $state(false);

	const FREQ_LABEL: Record<Frequency, string> = {
		get daily() { return tr('auto.daily'); },
		get weekly() { return tr('auto.weekly'); },
		get monthly() { return tr('auto.monthly'); },
	};

	// 자동 백업 활성화 여부
	const autoEnabled = $derived(s.autoBackupConfig !== null);

	// 현재 설정에서 주기·개수 역매핑
	function configToForm(): { frequency: Frequency; count: number } {
		const cfg = s.autoBackupConfig;
		if (!cfg) return { frequency: 'daily', count: 7 };
		if (cfg.max_weekly > 0) return { frequency: 'weekly', count: cfg.max_weekly };
		if (cfg.max_monthly > 0) return { frequency: 'monthly', count: cfg.max_monthly };
		return { frequency: 'daily', count: cfg.max_daily || 7 };
	}

	// 주기·개수 → max_* 매핑
	function formToConfig(freq: Frequency, count: number) {
		return {
			max_daily: freq === 'daily' ? count : 0,
			max_weekly: freq === 'weekly' ? count : 0,
			max_monthly: freq === 'monthly' ? count : 0,
		};
	}

	function openAutoForm() {
		autoForm = configToForm();
		showAutoForm = true;
	}

	async function handleToggleAutoBackup() {
		if (autoEnabled) {
			await s.disableAutoBackup();
		} else {
			autoForm = { frequency: 'daily', count: 7 };
			showAutoForm = true;
		}
	}

	async function handleSaveAutoBackup() {
		const { max_daily, max_weekly, max_monthly } = formToConfig(autoForm.frequency, autoForm.count);
		await s.saveAutoBackupConfig(max_daily, max_weekly, max_monthly);
		showAutoForm = false;
	}

	// Tutorial (synthetic mockup) sessions name every backup they create with a tut- prefix.
	const tutorialSession = $derived(page.data?.mockup?.active === true && isMockAuthActive());
	function autoBackupName(): string {
		const prefix = tutorialSession ? 'tut-' : '';
		const base = s.instance?.name ?? 'backup';
		const now = new Date();
		const pad = (n: number) => String(n).padStart(2, '0');
		const date = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
		const time = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
		return `${prefix}${base}-${date}-${time}`;
	}

	function toggleBackupForm() {
		showBackupForm = !showBackupForm;
		s.backupError = '';
		// Prefill the visible tut- name in tutorial sessions so the created backup is recognisable.
		if (showBackupForm && !newBackup.name && tutorialSession) newBackup.name = autoBackupName();
	}

	async function handleCreateBackup() {
		const name = newBackup.name.trim() || autoBackupName();
		const ok = await s.createBackup(name, newBackup.description);
		if (ok) {
			showBackupForm = false;
			newBackup = { name: '', description: '' };
		}
	}
</script>

{#snippet tableState()}
	{#if s.areaState?.backups?.error && !s.areaState.backups.settled}
		<Alert tone="warning">{s.areaState.backups.error}</Alert>
	{:else if s.areaState && !s.areaState.backups?.settled}
		<LoadingState variant="section" />
	{:else if s.backups.length === 0}
		<div class="text-ink-2 text-xs">{tr('backups.empty')}</div>
	{:else}
		<p class="text-sm text-ink-2" role="status">{tl('table.noMatches')}</p>
	{/if}
{/snippet}

<DbRestoreModal
	bind:open={showRestoreModal}
	backup={selectedBackup}
	flavors={s.flavors}
	onRestore={async (id, name, fid, vs) => { await s.restoreBackup(id, name, fid, vs); }}
	onClose={() => { showRestoreModal = false; }}
/>

<!-- 자동 백업 설정 -->
<div class="bg-surface-base border border-line rounded-xl p-4 mb-3">
	<div class="flex items-center justify-between">
		<div>
			<h2 class="text-sm font-semibold text-ink-0">{tr('auto.title')}</h2>
			{#if s.areaState?.autoBackup?.error}
				<Alert tone="warning">{s.areaState.autoBackup.error}</Alert>
			{:else if s.areaState && !s.areaState.autoBackup?.settled}
				<LoadingState variant="section" />
			{/if}
			{#if autoEnabled}
				{@const f = configToForm()}
				<p class="text-xs text-ink-2 mt-0.5">{tr('auto.summary', { frequency: FREQ_LABEL[f.frequency], count: f.count })}</p>
			{:else if !s.areaState || s.areaState.autoBackup?.settled}
				<p class="text-xs text-ink-2 mt-0.5">{tr('state.disabled')}</p>
			{/if}
		</div>
		<div class="flex items-center gap-2">
			{#if autoEnabled}
				<button onclick={openAutoForm}
					class="text-xs text-ink-2 hover:text-ink-0 border border-line-2 hover:border-line-2 px-2 py-1 rounded transition-colors">
					{tr('auto.edit')}
				</button>
			{/if}
			{#if s.savingAutoBackup && !showAutoForm}<LoadingState variant="control" label={tr('state.saving')} />{/if}
			<button
				onclick={handleToggleAutoBackup}
				disabled={s.savingAutoBackup || !!s.areaState && !s.areaState.autoBackup?.settled}
				title={autoEnabled ? tr('auto.disable') : tr('auto.enable')}
				class="relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out disabled:opacity-50 {autoEnabled ? 'bg-action-warm' : 'bg-surface-selected'}"
			>
				<span class="pointer-events-none inline-block h-4 w-4 transform rounded-full bg-surface-base shadow ring-0 transition duration-200 ease-in-out {autoEnabled ? 'translate-x-4' : 'translate-x-0'}"></span>
			</button>
		</div>
	</div>

	{#if showAutoForm}
		<div class="mt-3 bg-surface-sunken rounded-lg p-3 space-y-3">
			<div class="flex gap-3">
				<label class="flex flex-col gap-1 flex-1">
					<span class="text-xs text-ink-2">{tr('auto.frequency')}</span>
					<select bind:value={autoForm.frequency}
						class="bg-surface-selected border border-line-2 rounded px-2 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm">
						<option value="daily">{tr('auto.daily')}</option>
						<option value="weekly">{tr('auto.weekly')}</option>
						<option value="monthly">{tr('auto.monthly')}</option>
					</select>
				</label>
				<label class="flex flex-col gap-1 w-24">
					<span class="text-xs text-ink-2">{tr('auto.retention')}</span>
					<input type="number" min="1" max="30" bind:value={autoForm.count}
						class="bg-surface-selected border border-line-2 rounded px-2 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm text-center" />
				</label>
			</div>
			<div class="flex gap-2">
				<button onclick={handleSaveAutoBackup} disabled={s.savingAutoBackup || !!s.areaState && !s.areaState.autoBackup?.settled}
					class="inline-flex items-center gap-1.5 text-xs bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm px-3 py-1.5 rounded transition-colors">
					{#if s.savingAutoBackup}<LoadingState variant="control" label="" />{/if}{s.savingAutoBackup ? tr('state.saving') : tr('actions.save')}
				</button>
				<button onclick={() => { showAutoForm = false; }}
					class="text-xs text-ink-2 hover:text-ink-0 border border-line-2 hover:border-line-2 px-3 py-1.5 rounded transition-colors">
					{tr('actions.cancel')}
				</button>
			</div>
		</div>
	{/if}
</div>

{#if s.areaState?.backups?.error && s.areaState.backups.settled}<Alert tone="warning">{s.areaState.backups.error} · {tl('table.lastSuccessfulRead')}</Alert>{/if}

<!-- 수동 백업 -->
<div class="bg-surface-base border border-line rounded-xl p-4">
	<div class="flex items-center justify-between mb-3">
		<h2 class="text-sm font-semibold text-ink-0">{tr('labels.backups')}</h2>
		<button data-tour="database-backups-create-open" onclick={toggleBackupForm}
			class="text-xs text-ink-2 hover:text-ink-0 border border-line-2 hover:border-line-2 px-2 py-1 rounded transition-colors">
			{showBackupForm ? tr('actions.cancel') : tr('actions.createBackup')}
		</button>
	</div>
	{#if showBackupForm}
		<div data-tour="database-backups-create-form" class="bg-surface-sunken rounded-lg p-3 mb-3 space-y-2">
			<input data-tour-name type="text" bind:value={newBackup.name} placeholder={tr('backups.namePlaceholder', { name: s.instance?.name ?? 'db' })}
				class="w-full bg-surface-selected border border-line-2 rounded px-3 py-1.5 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm" />
			<input type="text" bind:value={newBackup.description} placeholder={tr('form.description')}
				class="w-full bg-surface-selected border border-line-2 rounded px-3 py-1.5 text-sm text-ink-0 focus:outline-none focus:border-action-warm" />
			{#if s.backupError}<p class="text-red-400 text-xs">{s.backupError}</p>{/if}
			<button data-tour="database-backups-create-submit" onclick={handleCreateBackup} disabled={s.creatingBackup}
				class="inline-flex items-center gap-1.5 text-xs bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-action-on-warm px-3 py-1.5 rounded transition-colors">
				{#if s.creatingBackup}<LoadingState variant="control" label="" />{/if}{s.creatingBackup ? tr('state.creating') : tr('actions.backup')}
			</button>
		</div>
	{/if}
	<TableControls view={s.backupView} id="database-detail-backups-search" bind:search={s.backupSearch} class="lg:hidden" />
	<div data-tour="database-backups-list">
    <ResponsiveTable embedded>
      {#snippet cards()}
       {#if s.backupView.rows.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
        {#each s.backupView.rows as b (b.id)}
          <CompactResourceCard>
            <div data-tour={tourCreatedId === b.id ? 'database-backups-created' : undefined} class="flex flex-wrap items-center gap-2"><strong class="min-w-0 break-all">{b.name}</strong><StatusChip status={b.status} />{#if isStuck(b)}<span class="text-xs text-state-danger-text" title={tr('backups.stuckHelp')}>{tr('backups.stuck')}</span>{/if}</div>
            <p class="text-xs text-ink-2">{tr('labels.size')}: {b.size == null ? '-' : `${b.size} GB`}</p>
            {#snippet details()}<p class="text-xs break-all">{b.id}</p><p class="text-xs">{tr('labels.created')}: {b.created_at ? b.created_at.slice(0, 10) : '-'}</p>{/snippet}
            {#snippet actions()}
              <button onclick={() => { selectedBackup = b; showRestoreModal = true; }} disabled={s.restoringBackup === b.id || (!!s.areaState && !s.areaState.flavors?.settled)} class="inline-flex items-center gap-1 text-warm-text disabled:text-ink-3 text-xs px-2 py-1 rounded border border-action-warm">{#if s.restoringBackup === b.id}<LoadingState variant="control" label="" />{tr('state.restoring')}{:else}{tr('actions.restore')}{/if}</button>
              <button data-tour={tourDeleteId === b.id ? 'database-backups-delete' : undefined} onclick={() => s.deleteBackup(b.id)} disabled={s.deletingBackup === b.id} class="inline-flex items-center gap-1 text-state-danger-text disabled:text-ink-3 text-xs px-2 py-1 rounded border border-line-2">{#if s.deletingBackup === b.id}<LoadingState variant="control" label="" />{tr('state.deletingShort')}{:else}{tr('actions.delete')}{/if}</button>
            {/snippet}
          </CompactResourceCard>
        {/each}
      {/snippet}
		<table class="w-full text-sm">
			<thead>
				<tr class="text-ink-2 text-xs">
					<TableColumnHeader view={s.backupView} columnKey="name" />
					<TableColumnHeader view={s.backupView} columnKey="status" />
					<TableColumnHeader view={s.backupView} columnKey="size" />
					<TableColumnHeader view={s.backupView} columnKey="created" />
					<th class="text-right py-2 font-medium">{tr('labels.actions')}</th>
				</tr>
			</thead>
			<tbody>
				{#if s.backupView.rows.length === 0}
					<TablePlaceholderRow colspan={5}>{@render tableState()}</TablePlaceholderRow>
				{/if}
				{#each s.backupView.rows as b (b.id)}
					<tr data-tour={tourCreatedId === b.id ? 'database-backups-created' : undefined} class="border-t border-line/50" in:rowEnter out:rowExit use:rowChanged={b}>
						<td class="py-2 text-ink-0">{b.name}</td>
						<td class="py-2">
							<div class="flex items-center gap-1">
								<StatusChip status={b.status} />
								{#if isStuck(b)}
									<span class="text-xs text-red-400 ml-1" title={tr('backups.stuckHelp')}>{tr('backups.stuck')}</span>
								{/if}
							</div>
						</td>
						<td class="py-2 text-ink-2 text-xs">{b.size == null ? '-' : `${b.size} GB`}</td>
						<td class="py-2 text-ink-2 text-xs">{b.created_at ? b.created_at.slice(0, 10) : '-'}</td>
						<td class="py-2 text-right">
							<div class="flex justify-end gap-1">
								<button onclick={() => { selectedBackup = b; showRestoreModal = true; }} disabled={s.restoringBackup === b.id || (!!s.areaState && !s.areaState.flavors?.settled)}
									class="inline-flex items-center gap-1 text-warm-text hover:text-warm-text-hover disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-action-warm hover:border-action-warm transition-colors">
									{#if s.restoringBackup === b.id}<LoadingState variant="control" label="" />{tr('state.restoring')}{:else}{tr('actions.restore')}{/if}
								</button>
								<button data-tour={tourDeleteId === b.id ? 'database-backups-delete' : undefined} onclick={() => s.deleteBackup(b.id)} disabled={s.deletingBackup === b.id}
									class="inline-flex items-center gap-1 text-red-400 hover:text-red-300 disabled:text-ink-3 text-xs px-2 py-0.5 rounded border border-red-900 hover:border-red-700 transition-colors">
									{#if s.deletingBackup === b.id}<LoadingState variant="control" label="" />{tr('state.deletingShort')}{:else}{tr('actions.delete')}{/if}
								</button>
							</div>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
    </ResponsiveTable>
	</div>
</div>

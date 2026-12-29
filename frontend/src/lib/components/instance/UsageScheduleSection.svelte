<script lang="ts">
	import { separatedSpace } from '$lib/stores/separatedSpace';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { Alert, Button, Pill } from '$lib/components/ui';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/usage-schedule';
	import type { InstanceUsageController } from '$lib/stores/instanceUsageController.svelte';
	import { calendarMonthAfter, fromLocalDateTime, toLocalDateTime, usageDraftError } from '$lib/utils/instanceUsage';
	import UsageScheduleFields from './UsageScheduleFields.svelte';
	import WaygateManagedNote from './WaygateManagedNote.svelte';

	let { controller, adminMode = false, canWrite = false, waygateLocked = false, onClose }: {
		/** Owned by the instance detail, which also shows the expiry beside the creation date. */
		controller: InstanceUsageController;
		adminMode?: boolean;
		canWrite?: boolean;
		/** Waygate gateway on the project surface: the schedule edit (PUT) is locked; only extension (POST …/extend) remains. */
		waygateLocked?: boolean;
		onClose?: () => void;
	} = $props();
	const locked = $derived(!!controller.schedule && !['active', 'blocked', 'complete'].includes(controller.schedule.state));
	const draftError = $derived(usageDraftError(controller.draft, controller.schedule?.expires_at, Date.now(), controller.schedule?.starts_at));
	const resumeError = $derived.by(() => {
		if (!controller.schedule || !['blocked', 'complete'].includes(controller.schedule.state)) return null;
		const expires = fromLocalDateTime(controller.draft.expiresLocal);
		if (!expires || Date.parse(expires) <= Date.now()) return 'pastDate';
		return controller.schedule.expires_at && Date.parse(expires) <= Date.parse(controller.schedule.expires_at) ? 'shorterDate' : null;
	});

	// Only an explicit change is attributed, and a scheduled booking refuses one: this is a resident GPU instance.
	const residentLimit = $derived(adminMode && canWrite && controller.schedule?.source === 'gpu-reservation'
		&& (controller.schedule.expires_at === null || !!controller.schedule.extended_by));

	function formatDate(value: string) {
		return new Intl.DateTimeFormat(intlLocale(), {
			year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
		}).format(new Date(value));
	}

	function extendDraft() {
		if (!controller.editable) return;
		if (!controller.schedule?.expires_at) return;
		controller.draft = { ...controller.draft, expiresLocal: toLocalDateTime(calendarMonthAfter(new Date(controller.schedule.expires_at)).toISOString()) };
	}
</script>

<section id="usage-schedule" aria-labelledby="usage-schedule-title" aria-busy={controller.loading || controller.saving}
	class="usage-schedule w-[min(42rem,calc(100vw-2rem))] min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<div class="mb-4 flex min-w-0 flex-wrap items-start justify-between gap-3">
		<h2 id="usage-schedule-title" class="min-w-0 break-words text-[15px] font-semibold text-ink-0">{t('title')}</h2>
		<div class="flex min-w-0 flex-wrap gap-2">
			<Button variant="secondary" size="sm" class="min-h-11 max-w-full whitespace-normal" disabled={controller.loading || controller.saving}
				onclick={() => void controller.refresh()}>{t('refresh')}</Button>
			{#if onClose}
				<Button variant="ghost" size="sm" class="min-h-11 max-w-full whitespace-normal" disabled={controller.saving} onclick={onClose}>{t('close')}</Button>
			{/if}
		</div>
	</div>

	<div class="min-w-0 space-y-4 break-words [overflow-wrap:anywhere]">
		{#if controller.loading}<LoadingState variant="inline" label={t('loading')} />{/if}
		{#if controller.error}<Alert flat tone="danger">{controller.error}</Alert>{/if}
		{#if controller.saved}<Alert flat tone="success">{t('saved')}</Alert>{/if}
		{#if controller.pendingRequest}
			<Alert flat tone="info">{#if controller.pendingRequest.status === 'deferred'}{t('deferredSubmitted')}{:else}{t(controller.pendingRequest.approval === 'system' ? 'pendingSystem' : 'pendingSubmitted')}<br />{t('pendingWarning')}{/if}</Alert>
			<p class="text-sm text-ink-1">{t('requestedExpiry')}: <time datetime={controller.pendingRequest.expires_at}>{formatDate(controller.pendingRequest.expires_at)}</time></p>
		{/if}

		{#if controller.schedule}
			{@const schedule = controller.schedule}
			<div class="flex min-w-0 flex-wrap items-center gap-2">
				<Pill tone={locked || schedule.last_error || schedule.state === 'blocked' ? 'danger' : schedule.state === 'complete' ? 'neutral' : 'info'}
					class="max-w-full whitespace-normal text-xs">{t(`state.${schedule.state}`)}</Pill>
				<p class="min-w-0 text-sm text-ink-2">{t(schedule.source === 'gpu-reservation' ? 'sourceReservation' : schedule.source === 'adopted' ? 'sourceAdopted' : 'sourceCreated')}</p>
			</div>
			<dl class="grid min-w-0 grid-cols-1 gap-4 text-sm md:grid-cols-2">
				<div class="min-w-0"><dt class="mb-1 text-xs text-ink-2">{t('starts')}</dt>
					<dd class="tabular-nums text-ink-0"><time datetime={schedule.starts_at}>{formatDate(schedule.starts_at)}</time></dd></div>
				<div class="min-w-0"><dt class="mb-1 text-xs text-ink-2">{t('expires')}</dt>
					<dd class="tabular-nums text-ink-0">{#if schedule.expires_at}<time datetime={schedule.expires_at}>{formatDate(schedule.expires_at)}</time>{:else}{t('never')}{/if}</dd></div>
				{#if schedule.expires_at}<div class="min-w-0"><dt class="mb-1 text-xs text-ink-2">{t('action')}</dt>
					<dd class="text-ink-0">{t(schedule.expiry_action === 'delete' ? 'delete' : schedule.expiry_action === 'warn' ? 'warn' : 'shelve')}</dd></div>{/if}
				{#if schedule.reason}<div class="min-w-0"><dt class="mb-1 text-xs text-ink-2">{t('lastReason')}</dt>
					<dd class="whitespace-pre-wrap text-ink-0">{schedule.reason}</dd></div>{/if}
			</dl>
			{#if schedule.delete_volumes}<Alert flat tone="warning">{t('deleteVolumes')}<br />{t('destructive')}</Alert>
			{:else}<p class="text-sm text-ink-2">{t('retain')}</p>{/if}
			{#if schedule.expiry_action === 'delete'}<p class="text-xs leading-relaxed text-ink-2">{t('storageScope')}</p>{/if}
			{#if schedule.expires_at}<p class="text-sm text-ink-2">{t('noResume')}</p>{/if}
			{#if schedule.archived}<Alert flat tone="info">{t('archivedHint')}</Alert>{/if}
			{#if !adminMode && schedule.expires_at}
				<p class="text-sm text-ink-2">{t('policyHelp')}</p>
				<a href="/dashboard/usage#usage-extension-review" class="inline-flex min-h-11 items-center text-sm text-accent underline underline-offset-4">{t('reviewTitle')}</a>
			{/if}
			{#if schedule.last_error}<Alert flat tone="danger">{schedule.last_error}</Alert>{/if}
			{#if locked}<Alert flat tone="danger">{t('locked')}</Alert>{/if}
			{#if schedule.source === 'gpu-reservation' && !residentLimit}
				<Alert flat tone="info">{t(schedule.expires_at ? 'reservationManaged' : 'neverHelp')}</Alert>
				{#if !$separatedSpace}<Button href="/dashboard/compute/gpu-reservations" variant="outline" size="sm" class="min-h-11 whitespace-normal">{t('reservationManage')}</Button>{/if}
			{:else if !canWrite}
				<p class="text-sm text-ink-2">{t('readonly')}</p>
			{:else}
				{#if waygateLocked}<WaygateManagedNote flat />{/if}
				{#if !schedule.expires_at}<Alert flat tone="info">{t('neverHelp')}</Alert>{/if}
				<form class="min-w-0 space-y-4 border-t border-line pt-4" aria-label={t('edit')}
					onsubmit={(event) => { event.preventDefault(); void controller.save(); }}>
					<UsageScheduleFields flat admin={adminMode} value={controller.draft} onchange={(value) => { controller.draft = value; }}
						disabled={!controller.editable} currentExpiry={schedule.expires_at ?? undefined} startsAt={schedule.starts_at} idPrefix="usage-schedule-edit"
						extensionOnly={waygateLocked || residentLimit} />
					{#if resumeError && !draftError}<Alert flat tone="danger">{t(resumeError)}</Alert>{/if}
					<div class="flex min-w-0 flex-wrap gap-2">
						{#if schedule.expires_at}<Button variant="secondary" class="min-h-11 max-w-full whitespace-normal" disabled={!controller.editable}
							onclick={extendDraft}>{t('extend')}</Button>{/if}
						<Button type="submit" class="min-h-11 max-w-full whitespace-normal" disabled={!controller.editable || !!draftError || !!resumeError}
							ariaBusy={controller.saving}>{#if controller.saving}<LoadingState variant="control" label="" />{/if}{t(controller.saving ? 'saving' : 'save')}</Button>
					</div>
				</form>
			{/if}
		{:else if !controller.loading && !controller.error}
			<p class="text-sm leading-relaxed text-ink-2">{t('none')}</p>
		{/if}
	</div>
</section>

<style>
	.usage-schedule :global(.btn) {
		min-height: 2.75rem;
		max-width: 100%;
		white-space: normal;
	}
	.usage-schedule :global(.pill) {
		max-width: 100%;
		white-space: normal;
		font-size: 0.75rem;
	}
</style>

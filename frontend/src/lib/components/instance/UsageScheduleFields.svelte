<script lang="ts">
	import { Alert, DateTimePicker, Field, TextInput, ToggleGroup } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/usage-schedule';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { UsageScheduleDraft } from '$lib/types/instanceUsage';
	import { calendarMonthAfter, usageDraftError, toLocalDateTime } from '$lib/utils/instanceUsage';
	let { value, onchange, disabled = false, currentExpiry, startsAt, idPrefix = 'usage-schedule', extensionOnly = false, flat = false }: {
		value: UsageScheduleDraft; onchange: (value: UsageScheduleDraft) => void;
		disabled?: boolean; currentExpiry?: string; startsAt?: string; idPrefix?: string;
		/** Only a later expiry and its reason can change (Waygate gateways); the expiry action stays as is. */
		extensionOnly?: boolean;
		/** Flatten feedback only when these fields already belong to a section surface. */
		flat?: boolean;
	} = $props();
	const error = $derived(usageDraftError(value, currentExpiry, Date.now(), startsAt));
	const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const extended = $derived(value.expiresLocal > toLocalDateTime(currentExpiry ?? value.defaultExpiresAt));
	const reasonBytes = $derived(new TextEncoder().encode(value.reason.trim()).length);
	// Selectable window: strictly after now (and the start). An edit stops one calendar month past the
	// current expiry (backend extension cap); a new schedule is uncapped, but past its one-month
	// default it needs a reason (usageDraftError `reasonRequired`).
	const openedAt = Date.now();
	const earliest = $derived(new Date(Math.max(openedAt, startsAt ? Date.parse(startsAt) || 0 : 0) + 60_000));
	const latest = $derived(currentExpiry ? calendarMonthAfter(new Date(currentExpiry)) : null);
	// A schedule that expired more than a month ago has no later minute the backend accepts.
	const selectable = $derived(!latest || latest > earliest);
	const rangeText = $derived.by(() => {
		const format = new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' });
		if (!selectable) return t('pickerNone');
		if (!latest) return t('pickerFrom', { start: format.format(earliest), default: format.format(new Date(value.defaultExpiresAt)) });
		return t('pickerRange', { start: format.format(earliest), end: format.format(latest) });
	});
	let warningOpen = $state(false);
	let warningPinned = $state(false);
</script>

<div class="min-w-0 space-y-4">
	<Field label={t('expires')} for="{idPrefix}-expires" required help={t('timezone', { zone })}>
		<DateTimePicker id="{idPrefix}-expires" value={value.expiresLocal} disabled={disabled || !selectable} ariaLabel={t('expires')}
			min={toLocalDateTime(earliest.toISOString())} max={latest ? toLocalDateTime(latest.toISOString()) : undefined}
			ariaDescribedby="{idPrefix}-expires-message {idPrefix}-expires-range" invalid={['invalidDate', 'pastDate', 'shorterDate', 'beforeStart', 'extensionLimit'].includes(error ?? '')}
			onchange={(expiresLocal) => onchange({ ...value, expiresLocal })} />
		<p id="{idPrefix}-expires-range" class="text-xs leading-relaxed text-ink-2">{rangeText}</p>
	</Field>
	{#if !currentExpiry && value.expiresLocal === toLocalDateTime(value.defaultExpiresAt)}
		<p class="text-xs leading-relaxed text-ink-2">{t('defaultDate')}</p>
	{/if}
	{#if currentExpiry}<p class="text-xs leading-relaxed text-ink-2">{t('extensionLimitHelp')}</p>{/if}
	{#if !extensionOnly}
	<Field label={t('action')} for="{idPrefix}-action">
		<div class="flex min-w-0 items-center gap-2">
			<div id="{idPrefix}-action" class="min-w-0 flex-1">
				<ToggleGroup fullWidth ariaLabel={t('action')} value={value.expiryAction}
					options={[{ value: 'shelve', label: t('actionShelve'), disabled }, { value: 'delete', label: t('actionDelete'), disabled }]}
					onchange={(action) => { warningOpen = warningPinned = false; onchange({ ...value, expiryAction: action as 'shelve' | 'delete', deleteVolumes: false }); }} />
			</div>
			{#if value.expiryAction === 'delete'}
				<!-- Hover previews the warning; click pins it open until dismissed. -->
				<div class="relative shrink-0" role="presentation"
					onpointerenter={() => (warningOpen = true)} onpointerleave={() => (warningOpen = warningPinned)}>
					<button type="button" class="usage-warning-trigger" aria-label={t('deleteWarning')} aria-expanded={warningOpen}
						aria-controls="{idPrefix}-delete-warning" onclick={() => { warningPinned = !warningPinned; warningOpen = warningPinned; }}
						onfocus={() => (warningOpen = true)} onblur={() => (warningOpen = warningPinned)}
						onkeydown={(event) => { if (event.key === 'Escape') warningOpen = warningPinned = false; }}>
						<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2 21h20zM12 10v5m0 3h.01" /></svg>
					</button>
					{#if warningOpen}
						<div id="{idPrefix}-delete-warning" role="tooltip" class="usage-warning-popover">
							<p>{t('destructive')}</p>
							<p class="text-ink-2">{t('storageScope')}</p>
						</div>
					{/if}
				</div>
			{/if}
		</div>
	</Field>
	{#if value.expiryAction === 'delete'}
		<label class="flex min-h-11 items-start gap-3 text-sm text-ink-1">
			<input type="checkbox" checked={value.deleteVolumes} {disabled} class="mt-1 shrink-0"
				onchange={(event) => onchange({ ...value, deleteVolumes: event.currentTarget.checked })} />
			<span class="min-w-0 break-words">{t('deleteVolumes')}</span>
		</label>
		{#if !value.deleteVolumes}<p class="text-sm text-ink-2">{t('retain')}</p>{/if}
	{:else}
		<p class="text-sm text-ink-2">{t('retain')}</p>
	{/if}
	{/if}
	{#if extended || value.reason}
	<Field label={t('reason')} for="{idPrefix}-reason" required={extended} help={t('reasonHelp')}>
		<TextInput id="{idPrefix}-reason" value={value.reason} {disabled} required={extended} ariaInvalid={error === 'reasonInvalid' || error === 'reasonRequired'}
			oninput={(event) => onchange({ ...value, reason: (event.target as HTMLInputElement).value })} />
		<span class="text-xs tabular-nums text-ink-2">{reasonBytes} / 255 UTF-8</span>
		{#if extended}<p class="text-sm leading-relaxed text-ink-2">{t('reasonFollowup')}</p>{/if}
	</Field>
	{/if}
	{#if error}<Alert {flat} tone="danger">{t(error)}</Alert>{/if}
</div>

<style>
	.usage-warning-trigger {
		display: inline-grid;
		place-items: center;
		width: 2rem;
		height: 2rem;
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--color-state-warning-text);
		cursor: pointer;
	}
	.usage-warning-trigger svg { width: 1.125rem; height: 1.125rem; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
	.usage-warning-trigger:hover { background: var(--color-surface-selected); }
	.usage-warning-trigger:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.usage-warning-popover {
		position: absolute;
		top: calc(100% + 0.375rem);
		right: 0;
		z-index: 20;
		display: grid;
		gap: 0.375rem;
		width: min(18rem, 80vw);
		padding: 0.625rem 0.75rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: var(--color-surface-raised);
		box-shadow: var(--shadow-popover);
		color: var(--color-ink-1);
		font-size: var(--type-support);
		line-height: 1.45;
	}
	.usage-warning-popover p { margin: 0; }
</style>

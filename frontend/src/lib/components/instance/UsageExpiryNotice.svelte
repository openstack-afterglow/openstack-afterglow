<script module lang="ts">
	import { readable } from 'svelte/store';

	// One clock for all visible rows and details, even when list polling is off.
	const now = readable(0, (set) => {
		if (typeof window === 'undefined') return;
		const update = () => set(Date.now());
		update();
		const timer = window.setInterval(update, 60_000);
		window.addEventListener('focus', update);
		return () => { window.clearInterval(timer); window.removeEventListener('focus', update); };
	});
</script>

<script lang="ts">
	import { Alert, Button, Pill } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/usage-schedule';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { expiryUrgency } from '$lib/utils/instanceUsage';

	let { expiresAt, action, onExtend }: {
		/** null: the instance never expires. */
		expiresAt: string | null;
		action?: 'shelve' | 'delete' | 'warn';
		onExtend?: () => void;
	} = $props();
	const urgency = $derived($now && expiresAt ? expiryUrgency(expiresAt, $now) : null);
	const tone = $derived(action === 'warn' ? 'warning' : urgency === 'expired' ? 'danger' : 'warning');

</script>

{#if !expiresAt}
	{#if !action}<p class="text-xs text-ink-2">{t('never')}</p>{/if}
{:else if urgency && urgency !== 'attention'}
	{#if action}
		<Alert {tone} title={t(urgency)} class="mb-4">
			<p>{t('expiryDate')}: <time datetime={expiresAt}>{new Date(expiresAt).toLocaleString(intlLocale())}</time></p>
			<p>{t('action')}: {t(action)}</p>
			{#if onExtend}
				<Button variant="link" size="sm" class="mt-1 min-h-11" onclick={onExtend}>{t('openExtend')}</Button>
			{/if}
		</Alert>
	{:else}
		<div><Pill {tone} size="xs" class="max-w-full whitespace-normal">{t(urgency)}</Pill></div>
	{/if}
{/if}

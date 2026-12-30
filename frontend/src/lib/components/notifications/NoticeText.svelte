<script lang="ts">
	import { onDestroy } from 'svelte';
	import { api } from '$lib/api/client';
	import { auth } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { LOCALES, LOCALE_NATIVE_NAMES, isLocale, type Locale } from '$lib/i18n/locales';
	import { getLocale } from '$lib/i18n/runtime.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import type { AnnouncementUser } from '$lib/types/announcements';

	/** A notice body. A notice the service wrote can be read in every language it was rendered in. */
	let { notice }: { notice: AnnouncementUser } = $props();

	let selected = $state<string>(getLocale());
	let texts = $state<Record<string, { title: string; body: string }> | null>(null);
	let failed = $state(false);
	let controller: AbortController | null = null;
	const available = $derived(LOCALES.filter((locale) => notice.locales?.includes(locale)));
	const other = $derived(selected === getLocale() ? null : (texts?.[selected] ?? null));
	const shown = $derived<Locale | undefined>(other && isLocale(selected) ? selected : undefined);

	async function load() {
		failed = false;
		if (texts || controller || selected === getLocale()) return;
		controller = new AbortController();
		try {
			texts = await api.get<Record<string, { title: string; body: string }>>(
				`/api/v1/announcements/${notice.id}/translations`, $auth.token ?? undefined, $auth.projectId ?? undefined,
				{ signal: controller.signal },
			);
		} catch {
			if (!controller.signal.aborted) failed = true;
		} finally {
			controller = null;
		}
	}
	onDestroy(() => controller?.abort());
</script>

{#if available.length > 1}
	<div class="mb-3 max-w-48">
		<SelectInput id="notice-language-{notice.id}" bind:value={selected} ariaLabel={t('notifications.language')} ariaDescribedBy="notice-language-{notice.id}-message" onchange={() => void load()}>
			{#each available as locale (locale)}
				<option value={locale}>{LOCALE_NATIVE_NAMES[locale]}</option>
			{/each}
		</SelectInput>
	</div>
{/if}
<div lang={shown} aria-live="polite">
	{#if other}<p class="mb-2 text-sm font-medium text-[var(--color-ink-0)]">{other.title}</p>{/if}
	<p class="text-xs text-[var(--color-ink-1)] whitespace-pre-wrap leading-relaxed">{other?.body ?? notice.body}</p>
</div>
<p id="notice-language-{notice.id}-message" class="text-xs text-[var(--color-ink-2)]" class:mt-2={failed}>{failed ? t('notifications.languageFailed') : ''}</p>

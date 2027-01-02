<script lang="ts">
	import { Alert, Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/nav';
</script>

<svelte:head><title>{t('spaceUnavailable.title')}</title></svelte:head>

<div class="mx-auto max-w-2xl p-4 md:p-8">
	<Alert tone="info" title={t('spaceUnavailable.title')}>
		<p>{t('spaceUnavailable.body')}</p>
		<div class="mt-4"><Button href="/dashboard" variant="secondary">{t('items.overview')}</Button></div>
	</Alert>
</div>

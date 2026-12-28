<script lang="ts">
	import { page } from '$app/stores';
	import { tutorialHref, tutorialLocale, tutorialMessages } from '$lib/services/catalog';
	const locale = $derived(tutorialLocale($page.data.docsLocale ?? $page.data.locale));
</script>
<h1>{$page.error?.message ?? tutorialMessages[locale].notFound}</h1>
<a href={tutorialHref('', locale, $page.url)}>{tutorialMessages[locale].title} →</a>

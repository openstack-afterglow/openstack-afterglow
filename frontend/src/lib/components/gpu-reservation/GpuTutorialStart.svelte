<script lang="ts">
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-operations';
	import { auth, isMockAuthActive } from '$lib/stores/auth';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import { tutorialViewport } from '$lib/tutorial/viewport';

	/**
	 * Tours only run on example data. From a real session this opens them in a separate tab, whose example session
	 * ends with that tab, so the person stays signed in here and nothing real can be created.
	 */
	let { tour, invite = true }: { tour: 'gpu-reservation' | 'gpu-resident-create' | 'gpu-volume'; /** False in a toolbar, which has no room for the invitation. */ invite?: boolean } = $props();
	const example = $derived.by(() => {
		void $auth;
		return isMockAuthActive();
	});
	const href = $derived(tour === 'gpu-resident-create'
		? '/dashboard/compute/gpu-reservations?tutorial=admin&tab=manage&tour=gpu-resident-create'
		: `/dashboard/compute/gpu-reservations?tutorial=on&tour=${tour}`);
</script>

{#if example}
	<TutorialStartButton {tour} {invite} />
{:else if tutorialViewport.current}
	<Button variant="outline" size="sm" {href} target="_blank" rel="noopener" ariaLabel={t('tutorial.openHelp')}>{t('tutorial.open')}</Button>
{/if}

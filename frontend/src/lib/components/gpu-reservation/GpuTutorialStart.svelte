<script lang="ts">
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';

	/** The start button asks for the mode: the person's real resources, or example data in a separate tab. */
	let { tour, invite = true }: { tour: 'gpu-reservation' | 'gpu-resident-create' | 'gpu-volume'; /** False in a toolbar, which has no room for the invitation. */ invite?: boolean } = $props();
</script>

<TutorialStartButton {tour} {invite} />

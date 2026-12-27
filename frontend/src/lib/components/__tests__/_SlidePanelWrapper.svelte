<script lang="ts">
	import SlidePanel from '../SlidePanel.svelte';

	interface Props {
		onClose: () => void;
		content?: string;
		dataTour?: string;
		storageKey?: string;
		title?: string;
		closePlacement?: 'flow' | 'overlay';
	}

	let { onClose, content = '테스트 내용', dataTour, storageKey, title, closePlacement }: Props = $props();
</script>

{#snippet header()}<h1>{title}</h1>{/snippet}

<SlidePanel {onClose} {dataTour} {storageKey} {closePlacement} header={title ? header : undefined} ariaLabel="테스트 패널">
	{content}
</SlidePanel>

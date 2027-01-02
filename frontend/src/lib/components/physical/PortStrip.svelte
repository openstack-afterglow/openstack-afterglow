<script lang="ts" module>
	export interface StripPort {
		key: string;
		name: string;
		speedMbps?: number | null;
		state?: string | null;
		active?: boolean;
		anchor?: string;
		description?: string;
		badge?: string | null;
		muted?: boolean;
	}
</script>

<script lang="ts">
	import PortJack from './PortJack.svelte';
	import { shortPortLabel } from './ports';

	interface Props {
		ports: StripPort[];
		ariaLabel: string;
		selected?: string | null;
		onselect?: (port: StripPort) => void;
		/** rack: two rows (odd over even) like a switch front panel; row: a single wrapping row. */
		layout?: 'rack' | 'row';
		size?: 'sm' | 'md';
	}

	let { ports, ariaLabel, selected = null, onselect, layout = 'row', size = 'md' }: Props = $props();
	let root = $state<HTMLElement>();
	const rack = $derived(layout === 'rack' && ports.length > 8);
	// One tab stop for the whole chassis; arrows move between jacks (roving tabindex).
	const focusKey = $derived(ports.some((port) => port.key === selected) ? selected : (ports[0]?.key ?? null));

	function move(event: KeyboardEvent, index: number) {
		const across = rack ? 2 : 1;
		const steps: Record<string, number> = { ArrowRight: across, ArrowLeft: -across, ArrowDown: 1, ArrowUp: -1 };
		const step: number | undefined = steps[event.key];
		let next: number | null = step === undefined ? null : index + step;
		if (event.key === 'Home') next = 0;
		if (event.key === 'End') next = ports.length - 1;
		if (next === null) return;
		event.preventDefault();
		next = Math.max(0, Math.min(ports.length - 1, next));
		root?.querySelectorAll<HTMLButtonElement>('button.hit')[next]?.focus();
	}
</script>

<div bind:this={root} class="strip" class:rack role={onselect ? 'group' : 'list'} aria-label={ariaLabel} style:--rack-columns={Math.ceil(ports.length / 2)}>
	{#each ports as port, index (port.key)}
		<span class="cell" role={onselect ? undefined : 'listitem'}>
			<PortJack
				name={port.name}
				speedMbps={port.speedMbps}
				state={port.state}
				active={port.active}
				anchor={port.anchor}
				description={port.description}
				badge={port.badge}
				muted={port.muted}
				label={shortPortLabel(port.name)}
				selected={selected === port.key}
				{size}
				tabindex={onselect ? (port.key === focusKey ? 0 : -1) : undefined}
				onselect={onselect ? () => onselect(port) : undefined}
				onkeydown={onselect ? (event) => move(event, index) : undefined}
			/>
		</span>
	{/each}
</div>

<style>
	.strip { display: flex; flex-wrap: wrap; gap: 0.25rem 0.375rem; min-width: 0; }
	.rack { display: grid; grid-auto-flow: column; grid-template-rows: repeat(2, auto); grid-template-columns: repeat(var(--rack-columns), minmax(2.25rem, max-content)); gap: 0.25rem 0.25rem; overflow-x: auto; padding-block-end: 0.25rem; }
	.cell { display: inline-flex; }
</style>

<script lang="ts">
	import type { PortKind, PortState } from './ports';
	let { kind = 'other', state = 'unknown' }: { kind?: PortKind; state?: PortState } = $props();
</script>

<svg class="jack" data-kind={kind} data-state={state} width="32" height="26" viewBox="0 0 32 26" aria-hidden="true">
	<rect class="shell" x="1" y="1" width="30" height="24" rx="3" />
	<path class="recess" d="M6 7h20v10h-5v4H11v-4H6z" />
	<path class="pins" d="M10 8v4m4-4v4m4-4v4m4-4v4" />
	<circle class="led" cx="26" cy="4.5" r="1.5" />
</svg>

<style>
	.jack { display: inline-block; flex: none; --port-tone: var(--color-state-success); }
	.jack[data-kind='instance'] { --port-tone: var(--color-accent); }
	.jack[data-kind='router'] { --port-tone: var(--color-accent-2); }
	.jack[data-kind='dhcp'] { --port-tone: var(--color-state-info); }
	.jack[data-kind='external'] { --port-tone: var(--color-state-warning); }
	.jack[data-kind='loadBalancer'] { --port-tone: var(--color-warm); }
	.jack[data-state='unknown'], .jack[data-state='down'] { --port-tone: var(--color-state-neutral); }
	.shell { fill: var(--color-surface-raised); stroke: var(--port-tone); }
	.recess { fill: var(--color-surface-sunken); stroke: var(--port-tone); }
	.pins { stroke: var(--port-tone); }
	.led { fill: var(--port-tone); }
	.jack:not([data-state='up']) .led { fill: var(--color-surface-sunken); stroke: var(--port-tone); }
</style>

<script lang="ts">
	import type { Shape } from './model';
	let { shape, size = 28 }: { shape: Shape; size?: number } = $props();
</script>
<svg viewBox="0 0 28 28" width={size} height={size} fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
	{#if shape === 'router'}
		<circle cx="14" cy="14" r="11" /><path d="M14 11.5V6m-2.2 2.2L14 6l2.2 2.2M14 16.5V22m-2.2-2.2L14 22l2.2-2.2M6 14h5.5m-2.2-2.2 2.2 2.2-2.2 2.2M22 14h-5.5m2.2-2.2L16.5 14l2.2 2.2" />
	{:else if shape === 'switch' || shape === 'shared'}
		<rect x="2.5" y="6" width="23" height="16" rx="2" /><path d="M7 11.5h13m-2.5-2.2 2.5 2.2-2.5 2.2M21 17H8m2.5-2.2L8 17l2.5 2.2" />
	{:else if shape === 'external'}
		<path d="M8 21.5a5.5 5.5 0 0 1-.7-10.9 7 7 0 0 1 13.4-.3 5.7 5.7 0 0 1-.9 11.2Z" />
	{:else if shape === 'database'}
		<ellipse cx="14" cy="7" rx="9" ry="3.5" /><path d="M5 7v14c0 1.9 4 3.5 9 3.5s9-1.6 9-3.5V7M5 14c0 1.9 4 3.5 9 3.5s9-1.6 9-3.5" />
	{:else if shape === 'floating'}
		<circle cx="14" cy="14" r="11" /><path d="M3 14h22M14 3c3.5 3 5 6.7 5 11s-1.5 8-5 11c-3.5-3-5-6.7-5-11s1.5-8 5-11Z" />
	{:else if shape === 'balancer'}
		<circle cx="6" cy="14" r="3" /><path d="M9 14h6M15 14l7-7m0 0h-4m4 0v4M15 14h7m-2.5-2.5L22 14l-2.5 2.5M15 14l7 7m0 0h-4m4 0v-4" />
	{:else}
		<rect x="4" y="3.5" width="20" height="9" rx="1.5" /><rect x="4" y="15.5" width="20" height="9" rx="1.5" /><path d="M8 8h.01M8 20h.01M13 8h7M13 20h7" />
	{/if}
</svg>
<style>svg { flex: none; }</style>

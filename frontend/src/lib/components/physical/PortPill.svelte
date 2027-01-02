<script lang="ts">
	import { t } from '$lib/i18n/ns/physical-ports';
	import { jackState, speedLabel, speedTier, SPEED_TONE } from './ports';

	interface Props {
		/** Port name at this cable end, e.g. "Te2/0/4". */
		label: string;
		speedMbps?: number | null;
		state?: string | null;
		/** Optional owner shown before the port, e.g. a host or switch name. */
		owner?: string | null;
		/** Evidenced VLAN text ("VLAN 20", "trunk"); omitted when the VLAN was not collected. */
		vlan?: string | null;
		class?: string;
	}

	let { label, speedMbps = null, state = null, owner = null, vlan = null, class: className = '' }: Props = $props();
	const link = $derived(jackState(state));
	const speed = $derived(speedLabel(speedMbps));
	const tone = $derived(link === 'down' ? 'var(--color-state-danger)' : SPEED_TONE[speedTier(speedMbps)]);
</script>

<span class="port-pill {className}" style:--pill-tone={tone} data-link={link}>
	<span class="mark" aria-hidden="true">{link === 'up' ? '●' : link === 'down' ? '×' : '?'}</span>
	{#if owner}<span class="owner">{owner}</span>{/if}
	<span class="name">{label}</span>
	<span class="sep" aria-hidden="true">|</span>
	<span class="speed">{speed ?? t('speedUnknownShort')}</span>
	{#if vlan}<span class="sep" aria-hidden="true">|</span><span class="vlan">{vlan}</span>{/if}
	<span class="sr-only">{t(`state.${link}`)}</span>
</span>

<style>
	.port-pill { display: inline-flex; align-items: center; gap: 0.3rem; max-width: 100%; min-width: 0; border: 1px solid var(--pill-tone); border-radius: 999px; padding: 0.0625rem 0.5rem; background: var(--color-surface-raised); color: var(--color-ink-1); font: 0.6875rem/1.4 var(--font-mono); white-space: nowrap; }
	[data-link='unknown'] { border-style: dashed; }
	.mark { color: var(--pill-tone); font-size: 0.625rem; }
	.owner { color: var(--color-ink-2); overflow: hidden; text-overflow: ellipsis; max-width: 9rem; }
	.name { overflow: hidden; text-overflow: ellipsis; }
	.sep { color: var(--color-line-2); }
	.speed { color: var(--pill-tone); font-weight: 600; }
	.vlan { color: var(--color-ink-1); overflow: hidden; text-overflow: ellipsis; }
</style>

<script lang="ts">
	import { t } from '$lib/i18n/ns/topology';
	import type { TopologyData, TopologyTraffic } from '$lib/types/topology';
	import type { Policy } from './connectivity';
	import { bitrate } from './traffic';
	let { policy, data, traffic }: { policy: Policy; data: TopologyData; traffic?: TopologyTraffic | null } = $props();
	let limit = $state(16);
	const nets = $derived(new Map(data.networks.map(n => [n.id, n])));
	const groups = $derived(new Map(policy.security_groups.map(g => [g.id, g])));
	const floating = $derived.by(() => {
		const result = new Map<string, string[]>();
		for (const ip of data.floating_ips) if (ip.port_id) result.set(ip.port_id, [...(result.get(ip.port_id) ?? []), ip.floating_ip_address]);
		return result;
	});
</script>
{#each policy.ports.slice(0, limit) as port (port.id)}
	{@const network = port.network_id ? nets.get(port.network_id) : undefined}
	{@const rate = traffic?.interfaces?.[port.id]}
	<details class="port">
		<summary><span class:up={port.status === 'ACTIVE'} class:down={port.status === 'DOWN'} class="dot"></span> {port.name || port.fixed_ips[0]?.ip_address || port.id}</summary>
		<dl>
			<dt>ID</dt><dd>{port.id}</dd>
			<dt>MAC</dt><dd>{port.mac_address ?? '—'}</dd>
			<dt>{t('resource.network')}</dt><dd>{network?.name ?? port.network_id ?? '—'}</dd>
			<dt>{t('panel.status')}</dt><dd>{port.status || '—'}</dd>
			<dt>{t('bench.adminState')}</dt><dd>{port.admin_state_up === true ? 'UP' : port.admin_state_up === false ? 'DOWN' : '—'}</dd>
			<dt>{t('resource.subnet')} / IP</dt><dd>{port.fixed_ips.map(ip => `${ip.ip_address} · ${network?.subnet_details.find(s => s.id === ip.subnet_id)?.cidr ?? ip.subnet_id ?? '—'}`).join(', ') || '—'}</dd>
			<dt>{t('legend.floatingIp')}</dt><dd>{floating.get(port.id)?.join(', ') ?? '—'}</dd>
			<dt>{t('bench.observedRate')}</dt><dd>{rate ? `${t('sparkline.rx')} ${bitrate(rate.rx_bps)} · ${t('sparkline.tx')} ${bitrate(rate.tx_bps)}` : '—'}</dd>
			<dt>{t('bench.policy')}</dt><dd>{port.security_group_ids?.map(id => groups.get(id)?.name ?? id).join(', ') || '—'}</dd>
		</dl>
		{#each port.security_group_ids ?? [] as id (id)}
			{@const group = groups.get(id)}
			{#if group}<details><summary>{group.name} · {group.rules.length}</summary><ul>
				{#each group.rules as rule (rule.id)}
					<li>{rule.direction} · {rule.ethertype} · {rule.protocol ?? '*'} · {rule.port_range_min ?? '*'}–{rule.port_range_max ?? '*'} · {rule.remote_ip_prefix ?? rule.remote_group_id ?? '*'}</li>
				{/each}
			</ul></details>{/if}
		{/each}
	</details>
{:else}<p>{t('empty.resources')}</p>{/each}
{#if limit < policy.ports.length}<button type="button" onclick={() => limit += 16}>↓ {policy.ports.length - limit}</button>{/if}

<style>
	.port { border-top: 1px solid var(--color-line); padding: .55rem 0; }
	summary { cursor: pointer; overflow-wrap: anywhere; }
	dl { display: grid; grid-template-columns: 1fr 1.3fr; gap: .25rem .5rem; margin: .5rem 0; font-size: .75rem; }
	dt { color: var(--color-ink-2); }
	dd, li { overflow-wrap: anywhere; }
	ul { padding-inline-start: 1rem; font-size: .75rem; }
	.dot { display: inline-block; width: .45rem; height: .45rem; background: var(--color-ink-3); }
	.dot.up { background: var(--color-state-success); }
	.dot.down { background: var(--color-state-danger); }
</style>

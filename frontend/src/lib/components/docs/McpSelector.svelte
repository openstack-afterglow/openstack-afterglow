<script lang="ts">
	import { page } from '$app/stores';
	import { api } from '$lib/api/client';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { siteConfig } from '$lib/config/site';
	import type { DocsLocale } from '$lib/docs/locales';
	import { mcpReference, shortToolName } from '$lib/docs/mcp/reference';
	import { requirementsFor, toolVerdict, type McpConnectionSummary, type McpProjectRights, type Verdict } from '$lib/docs/mcp/permissions';
	import { MCP_SERVICE_IDS, isMcpServiceId } from '$lib/docs/mcp/services';
	import { fmt, refMessages } from '$lib/docs/ref';
	import { auth, isLoggedIn } from '$lib/stores/auth';

	let { locale }: { locale: DocsLocale } = $props();
	const m = $derived(refMessages[locale]);
	const tools = mcpReference.services.flatMap((service) => service.tools.map((tool) => ({ ...tool, service: service.id })));
	const initial = ($page.url.searchParams.get('service') ?? '').split(',').filter(isMcpServiceId);
	let services = $state<string[]>(initial);
	let query = $state('');
	let picked = $state<string[]>(initial.length ? tools.filter(({ service }) => initial.includes(service)).map(({ name }) => name) : []);
	let status = $state<'idle' | 'loading' | 'done' | 'error'>('idle');
	let rights = $state<McpProjectRights | undefined>();
	let connections = $state<(McpConnectionSummary & { key: string })[]>([]);
	let chosen = $state('all');

	const visible = $derived(tools.filter((tool) => {
		if (services.length && !services.includes(tool.service)) return false;
		const text = `${tool.name} ${tool.description}`.toLowerCase();
		return query.trim().toLowerCase().split(/\s+/).every((term) => text.includes(term));
	}));
	const selected = $derived(tools.filter(({ name }) => picked.includes(name)));
	const need = $derived(requirementsFor(selected));
	const checked = $derived(status === 'done');
	const usable = $derived(chosen === 'all' ? connections : connections.filter(({ key }) => key === chosen));
	// Feature flags by their short names (trove, manila, k3s, swift, barbican, waygate); a missing one stays unknown.
	const flags = $derived($siteConfig.services as Record<string, boolean | undefined>);
	const fallbackWrite = $derived($auth.canWrite ?? $auth.roles.some((role) => ['admin', 'member', 'project_member', 'project_admin', 'project_owner'].includes(role.toLowerCase())));

	function toggleService(id: string) { services = services.includes(id) ? services.filter((item) => item !== id) : [...services, id]; }
	function toggleTool(name: string) { picked = picked.includes(name) ? picked.filter((item) => item !== name) : [...picked, name]; }
	const selectVisible = () => { picked = [...new Set([...picked, ...visible.map(({ name }) => name)])]; };
	const clear = () => { picked = []; };
	const verdictOf = (tool: (typeof tools)[number]) => toolVerdict(tool, {
		project: rights, roles: $auth.roles, services: flags, connections: usable, projectId: $auth.projectId ?? '',
	});
	const tone = (verdict: Verdict) => (verdict === 'allowed' ? 'ok' : verdict === 'unknown' ? 'warn' : 'no');
	const mark = (verdict: Verdict) => (verdict === 'allowed' ? '✓' : verdict === 'unknown' ? '?' : '✕');

	async function check() {
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!token || !projectId) return;
		status = 'loading';
		const read = <T,>(path: string, scoped: boolean) => api.get<T>(path, token, scoped ? projectId : undefined, { refresh: true, suppressAuthRedirect: true, cache: 'no-store', timeoutMs: 40_000 });
		const [projects, keys, grants] = await Promise.allSettled([
			read<McpProjectRights[]>('/api/v1/auth/mcp-projects?preview=true', true),
			read<McpConnectionSummary[]>('/api/v1/auth/mcp-tokens', false),
			read<McpConnectionSummary[]>('/api/v1/auth/mcp-oauth/grants', false),
		]);
		if (keys.status === 'rejected' && grants.status === 'rejected') { status = 'error'; return; }
		const found = projects.status === 'fulfilled' ? projects.value.find(({ id }) => id === projectId) : undefined;
		// Without the policy preview only the role names are known; service authorization then stays "cannot tell".
		rights = found ?? { id: projectId, name: $auth.projectName ?? projectId, can_write: fallbackWrite };
		connections = [
			...(keys.status === 'fulfilled' ? keys.value : []),
			...(grants.status === 'fulfilled' ? grants.value : []),
		].map((connection) => ({ ...connection, key: `${connection.source}:${connection.id}` }));
		chosen = 'all';
		status = 'done';
	}
</script>

<div class="selector">
	<fieldset class="services">
		<legend>{m.selServices}</legend>
		<div class="chips">
			{#each MCP_SERVICE_IDS as id (id)}
				<label class="chip" class:on={services.includes(id)}><input type="checkbox" checked={services.includes(id)} onchange={() => toggleService(id)} /><span>{m.svc[id]}</span></label>
			{/each}
		</div>
	</fieldset>
	<div class="search"><Field for="mcp-tool-search" label={m.selSearch} help={m.selSearchHelp}><TextInput id="mcp-tool-search" type="search" bind:value={query} class="min-h-11" /></Field></div>

	<section class="auth" aria-live="polite">
		{#if !$isLoggedIn}
			<p>{m.selSignedOut}</p>
		{:else}
			<p>{m.selSignedIn}</p>
			{#if $auth.projectName}<p class="meta">{fmt(m.selProject, { name: $auth.projectName })}{#if $auth.roles.length} · {fmt(m.selRoles, { roles: $auth.roles.join(', ') })}{/if}</p>{/if}
			<div class="actions">
				<Button variant="primary" class="min-h-11" onclick={check} disabled={status === 'loading'}>{status === 'loading' ? m.selChecking : m.selCheck}</Button>
				<a href="/dashboard/account/mcp">{m.selManage}<span aria-hidden="true"> →</span></a>
			</div>
			{#if status === 'error'}<p role="alert" class="meta">{m.selFailed}</p>{/if}
			{#if checked}
				<label class="pick"><span>{m.selConnection}</span>
					<select bind:value={chosen}>
						<option value="all">{m.selAllConnections}</option>
						{#each connections as connection (connection.key)}<option value={connection.key}>{connection.name} · {connection.source === 'oauth' ? 'OAuth' : 'API'} · v{connection.catalogue_version ?? 1}</option>{/each}
					</select>
				</label>
				{#if !connections.length}<p class="meta">{m.selNoConnection}</p>{/if}
				<p class="meta">{m.selCheckedNote}</p>
			{/if}
		{/if}
	</section>

	<section class="need" aria-labelledby="need-title">
		<h2 id="need-title">{m.selNeeds}</h2>
		{#if selected.length}
			<dl>
				<div><dt>{m.selNeedScopes}</dt><dd>{#each need.scopes as scope (scope)}<code>{scope}</code> {/each}</dd></div>
				<div><dt>{m.selNeedRole}</dt><dd>{m.roles[need.role]}</dd></div>
				<div><dt>{m.selNeedOps}</dt><dd>{need.operations.map((operation) => m.ops[operation as 'read']).join(' · ') || m.none}</dd></div>
				<div><dt>{m.selNeedCatalogue}</dt><dd>v{need.catalogueVersion}</dd></div>
				{#if need.servicePermissions.length}<div><dt>{m.selNeedService}</dt><dd>{#each need.servicePermissions as permission (permission)}<code>{permission}</code> {/each}</dd></div>{/if}
			</dl>
		{/if}
		<p class="meta" role="status">{fmt(m.selSelected, { n: selected.length, total: tools.length })}</p>
	</section>

	<div class="bulk"><Button variant="secondary" size="sm" class="min-h-11" onclick={selectVisible}>{m.selAll}</Button><Button variant="ghost" size="sm" class="min-h-11" onclick={clear}>{m.selNone}</Button></div>
	<div class="table-scroll" role="region" aria-label={m.toolsTitle} tabindex="0">
		<table>
			<thead>
				<tr>
					<th scope="col"><span class="visually-hidden">{m.selAll}</span></th><th scope="col">{m.pName}</th><th scope="col">{m.read} · {m.write}</th><th scope="col">{m.role}</th><th scope="col">{m.scope}</th><th scope="col">{m.operation}</th>
					{#if checked}<th scope="col">{m.selResult}</th>{/if}
				</tr>
			</thead>
			<tbody>
				{#each visible as tool (tool.name)}
					{@const result = checked ? verdictOf(tool) : undefined}
					<tr class:picked={picked.includes(tool.name)}>
						<td><input type="checkbox" class="check" checked={picked.includes(tool.name)} onchange={() => toggleTool(tool.name)} aria-label={tool.name} /></td>
						<th scope="row"><code>{shortToolName(tool.name)}</code>{#if tool.servicePermission}<br /><span class="sub">{tool.servicePermission}</span>{/if}</th>
						<td>{tool.effect === 'write' ? m.write : m.read}{tool.destructive ? ` · ${m.destructive}` : ''}</td>
						<td>{m.roles[tool.role]}</td>
						<td><code>{tool.scope}</code></td>
						<td>{tool.operation ? m.ops[tool.operation] : m.none}</td>
						{#if result}<td><span class={`verdict ${tone(result.verdict)}`}><span aria-hidden="true">{mark(result.verdict)}</span> {m.verdict[result.verdict]}</span>{#if result.connections.length > 1 && chosen === 'all'}<br /><span class="sub">{result.connections.map(({ name }) => name).join(', ')}</span>{/if}</td>{/if}
					</tr>
				{:else}
					<tr><td colspan="7">{m.selNoTools}</td></tr>
				{/each}
			</tbody>
		</table>
	</div>
</div>

<style>
	.selector { display: grid; min-width: 0; gap: 1rem; font-size: 0.8125rem; line-height: 1.7; }
	.services { min-width: 0; margin: 0; padding: 0; border: 0; }
	legend { padding: 0; margin-bottom: 0.375rem; color: var(--color-ink-1); font-size: 0.75rem; font-weight: 600; }
	.chips { display: flex; flex-wrap: wrap; gap: 0.375rem; }
	.chip { position: relative; display: inline-flex; min-height: 2.75rem; align-items: center; border: 1px solid var(--color-line); border-radius: 999px; padding: 0 0.875rem; background: var(--color-surface-base); color: var(--color-ink-1); cursor: pointer; }
	.chip input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
	.chip.on { border-color: var(--color-accent); color: var(--color-accent); font-weight: 600; }
	.chip:focus-within { box-shadow: var(--focus-ring); }
	.auth, .need { border: 1px solid var(--color-line); border-radius: var(--radius-lg); padding: 0.75rem 1rem; background: var(--color-surface-base); }
	.auth p, .need p { margin: 0.25rem 0; }
	.meta { color: var(--color-ink-2); font-size: 0.75rem; }
	.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 1rem; margin-top: 0.5rem; }
	.actions a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-accent); text-underline-offset: 0.25rem; }
	.pick { display: grid; gap: 0.25rem; max-width: 28rem; margin-top: 0.5rem; }
	.pick select { min-height: 2.75rem; border: 1px solid var(--color-line); border-radius: var(--radius-md); padding: 0 0.5rem; background: var(--color-surface-base); color: var(--color-ink-0); }
	.need h2 { margin: 0 0 0.5rem; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; }
	.need dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(12rem, 1fr)); gap: 0.5rem 1.25rem; margin: 0; }
	dt { color: var(--color-ink-2); font-size: 0.75rem; }
	dd { margin: 0.125rem 0 0; color: var(--color-ink-0); overflow-wrap: anywhere; }
	code { font-family: var(--font-mono); font-size: 0.8125rem; overflow-wrap: anywhere; }
	.bulk { display: flex; flex-wrap: wrap; gap: 0.5rem; }
	.table-scroll { max-width: 100%; max-height: min(34rem, 70dvh); overflow: auto; border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.table-scroll:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	table { width: 100%; border-collapse: collapse; }
	th, td { padding: 0.375rem 0.75rem; border-bottom: 1px solid var(--color-line); text-align: left; vertical-align: top; line-height: 1.6; }
	thead th { position: sticky; top: 0; z-index: 1; background: var(--color-surface-base); color: var(--color-ink-2); font-size: 0.75rem; font-weight: 600; }
	tbody th { font-weight: 500; }
	tr.picked { background: var(--color-surface-sunken); }
	.check { width: 1.25rem; height: 1.25rem; accent-color: var(--color-accent); }
	.sub { color: var(--color-ink-2); font-size: 0.75rem; }
	.verdict { font-weight: 600; white-space: nowrap; }
	.verdict.ok { color: var(--color-accent); }
	.verdict.warn { color: var(--color-ink-1); }
	.verdict.no { color: var(--color-ink-2); }
	.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
	@media (min-width: 64rem) { .selector { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); } .services, .bulk, .table-scroll { grid-column: 1 / -1; } }
</style>

<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, Field, Pill, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { TEMPLATES_PATH, type AptRecipe, type AptTemplate, type TemplatePage } from '$lib/utils/gpuAptTemplates';
	import { callErrorText } from '$lib/utils/gpuPackageRequests';

	let { token, projectId }: { token: string; projectId: string } = $props();
	const id = $props.id();
	const controller = new AbortController();
	const options = { signal: controller.signal };
	const fields = ['name', 'description', 'uri', 'key_url', 'suites', 'components', 'architectures', 'releases', 'packages'] as const;
	const single = fields.slice(0, 4) as readonly string[];
	const adminPath = `${TEMPLATES_PATH}/admin`;
	const blank = () => Object.fromEntries(fields.map(field => [field, ''])) as Record<typeof fields[number], string>;
	let form = $state(blank());
	let revision = $state<string | null>(null);
	let pending = $state.raw<AptTemplate | null>(null);
	let fingerprint = $state('');
	let rows = $state.raw<AptTemplate[]>([]);
	let offset = $state<number | null>(0);
	let busy = $state(false);
	let error = $state('');

	async function action(work: () => Promise<void>) {
		if (busy) return;
		busy = true;
		error = '';
		try { await work(); }
		catch (caught) { if (!controller.signal.aborted) error = callErrorText(caught); }
		finally { busy = false; }
	}
	async function load(next = 0) {
		const page = await api.get<TemplatePage>(`${adminPath}?offset=${next}`, token, projectId, { ...options, refresh: true });
		rows = next ? [...rows, ...page.items] : page.items;
		offset = page.next_offset;
	}
	onMount(() => { void action(load); return () => controller.abort(); });
	function fill(recipe: AptRecipe, templateId: string | null) {
		form = Object.fromEntries(fields.map(field => [field, Array.isArray(recipe[field]) ? recipe[field].join(', ') : recipe[field]])) as typeof form;
		revision = templateId;
		pending = null;
		fingerprint = '';
	}
	const ready = $derived(fields.every(field => form[field].trim()));
	const prefill = () => action(async () => fill(await api.get<AptRecipe>(`${TEMPLATES_PATH}/prefill/docker`, token, projectId, options), null));
	const save = () => action(async () => {
		const body = Object.fromEntries(fields.map(field => [field, single.includes(field) ? form[field].trim() : form[field].split(/[\s,]+/).filter(Boolean)]));
		pending = await api.post<AptTemplate>(revision ? `${adminPath}/${encodeURIComponent(revision)}` : adminPath, body, token, projectId, options);
		revision = pending.id;
		fingerprint = '';
		await load();
	});
	const confirm = () => action(async () => {
		if (!pending || fingerprint.replace(/\s/g, '').toUpperCase() !== pending.fingerprint) return;
		const result = await api.post<AptTemplate>(`${adminPath}/${encodeURIComponent(pending.id)}/${pending.version}/confirm`,
			{ fingerprint: pending.fingerprint }, token, projectId, options);
		pending = null;
		fingerprint = '';
		fill(result, result.id);
		await load();
	});
</script>

<Card surface="base">
	<div class="space-y-4" aria-busy={busy}>
		<h2 class="text-lg font-semibold text-ink-0">{t('template.admin')}</h2>
		<p class="max-w-prose text-sm text-ink-2">{t('template.help', { codename: '{codename}', arch: '{arch}' })}</p>
		{#if error}<Alert flat tone="danger">{error}</Alert>{/if}
		<div class="flex flex-wrap gap-2">
			<Button variant="secondary" disabled={busy} onclick={() => void prefill()}>{t('template.docker')}</Button>
			<Button variant="secondary" disabled={busy} onclick={() => { form = blank(); revision = null; pending = null; fingerprint = ''; }}>{t('template.new')}</Button>
		</div>
		{#if revision}<code class="block break-all text-xs text-ink-2">{revision}</code>{/if}
		<form class="space-y-4" onsubmit={(event) => { event.preventDefault(); if (ready) void save(); }}>
			<div class="grid gap-3 sm:grid-cols-2">
				{#each fields as field (field)}
					<Field label={t(`template.field.${field}`)} for={`${id}-${field}`} required>
						<TextInput id={`${id}-${field}`} bind:value={form[field]} disabled={busy || Boolean(pending)}
							maxlength={field === 'name' ? 100 : field === 'uri' || field === 'key_url' ? 300 : 1000} />
					</Field>
				{/each}
			</div>
			<Button type="submit" disabled={busy || !ready || Boolean(pending)}>{t('template.fetch')}</Button>
		</form>
		{#if pending}
			<section class="space-y-3 border-t border-line pt-3">
				<Alert tone="warning">{t('template.verify')}</Alert>
				<code class="block break-all text-sm text-ink-0">{pending.fingerprint}</code>
				<Field for={`${id}-fingerprint`} label={t('template.fingerprint')}><TextInput id={`${id}-fingerprint`} maxlength={64} bind:value={fingerprint} /></Field>
				<Button disabled={busy || fingerprint.replace(/\s/g, '').toUpperCase() !== pending.fingerprint} onclick={() => void confirm()}>{t('template.publish')}</Button>
			</section>
		{/if}
		<ul class="divide-y divide-line" role="list">
			{#each rows as row (`${row.id}:${row.version}`)}
				<li class="space-y-2 py-3 text-sm">
					<div class="flex flex-wrap items-center gap-2"><strong class="break-words">{row.name}</strong><span>v{row.version}</span>
						<Pill tone={row.confirmed_at ? 'success' : 'neutral'}>{t(row.confirmed_at ? 'template.approved' : 'template.draft')}</Pill></div>
					<p class="break-all font-mono text-xs text-ink-2">{row.fingerprint} · {row.created_by} {row.created_at}{#if row.confirmed_at} · {row.confirmed_by} {row.confirmed_at}{/if}</p>
					<Button size="sm" variant="secondary" disabled={busy} onclick={() => fill(row, row.id)}>{t('template.revise')}</Button>
					{#if !row.confirmed_at}<Button size="sm" variant="secondary" disabled={busy} onclick={() => { fill(row, row.id); pending = row; }}>{t('template.fingerprint')}</Button>{/if}
				</li>
			{/each}
		</ul>
		{#if offset !== null}<Button size="sm" variant="secondary" disabled={busy} onclick={() => void action(() => load(offset ?? 0))}>{t('template.more')}</Button>{/if}
	</div>
</Card>

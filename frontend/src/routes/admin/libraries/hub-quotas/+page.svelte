<script lang="ts">
	import { onMount } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { t } from '$lib/i18n/ns/palimpsest-admin';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';

	const root = '/api/v1/admin/palimpsest/image-quota';
	const fields = ['max_images', 'max_chain_bytes', 'max_source_bytes'] as const;
	const kinds = ['user', 'project'] as const;
	type Kind = typeof kinds[number];
	type Limits = Record<typeof fields[number], string | null>;
	type Tier = 'free' | 'paid';
	type Visibility = 'public' | 'internal';
	type Policy = Limits & { tier: Tier; visibility: Visibility; source: 'stored' | 'seed' };
	type Effective = Limits & { tier: Tier; visibility: Visibility; source: 'tier' | 'override' };
	type Subject = { kind: Kind; id: string };
	type Editor = { path: string; label: string; subject?: Subject; reset?: boolean; fields: { value: string; unlimited: boolean }[] };
	const visibility: Record<Kind, Visibility> = { user: 'public', project: 'internal' };
	const controller = new AbortController();
	const options = { cache: 'no-store', signal: controller.signal, replayOnUnauthorized: false } as const;
	let policies = $state<Policy[]>([]);
	let ids = $state({ user: '', project: '' });
	let effective = $state<Record<Kind, { id: string; limits: Effective } | null>>({ user: null, project: null });
	let errors = $state({ user: '', project: '', policies: '', mutation: '' });
	let pending = $state(false);
	let editor = $state<Editor | null>(null);
	let valid = $derived(editor?.fields.every(field => field.unlimited || (
		/^(0|[1-9][0-9]{0,18})$/.test(field.value) && BigInt(field.value) <= 9223372036854775807n
	)) ?? false);

	function readError(error: unknown) {
		return error instanceof ApiError && (error.status === 403 || error.status === 401)
			? t('quota.accessError') : t('quota.readError');
	}

	async function fetchPolicies() {
		policies = [];
		errors.policies = '';
		try {
			policies = (await api.get<{ items: Policy[] }>(`${root}/policies`, undefined, undefined, options)).items;
		} catch (error) {
			if (!controller.signal.aborted) errors.policies = readError(error);
		}
	}

	async function fetchSubject({ kind, id }: Subject) {
		effective[kind] = null;
		errors[kind] = '';
		if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(id)) {
			errors[kind] = t('quota.idError');
			return;
		}
		try {
			const limits = await api.get<Effective>(`${root}/usage/${kind}/${encodeURIComponent(id)}`, undefined, undefined, options);
			if (ids[kind] === id) effective[kind] = { id, limits };
		} catch (error) {
			if (!controller.signal.aborted && ids[kind] === id) errors[kind] = readError(error);
		}
	}

	async function run(operation: () => Promise<void>) {
		if (pending) return;
		pending = true;
		try { await operation(); } finally { pending = false; }
	}

	onMount(() => {
		void run(fetchPolicies);
		return () => controller.abort();
	});

	function open(path: string, label: string, limits: Limits, subject?: Subject, reset = false) {
		errors.mutation = '';
		editor = { path, label, subject, reset, fields: fields.map(key => ({ value: limits[key] ?? '', unlimited: limits[key] === null })) };
	}

	function editSubject(kind: Kind, id: string, limits: Effective, reset = false) {
		open(`${root}/overrides/${kind}/${encodeURIComponent(id)}/${visibility[kind]}`, t(`quota.${kind}`) + ` — ${id}`, limits, { kind, id }, reset);
	}

	async function save() {
		const target = editor;
		if (!target || (!target.reset && !valid)) return;
		await run(async () => {
			try {
				if (target.reset) await api.delete(target.path, undefined, undefined, options);
				else await api.put(target.path, Object.fromEntries(fields.map((key, index) => [
					key, target.fields[index].unlimited ? null : target.fields[index].value,
				])), undefined, undefined, options);
			} catch {
				if (!controller.signal.aborted) errors.mutation = t('quota.writeError');
			} finally {
				editor = null;
			}
			// A lost response may follow a committed change. Always re-read, never replay.
			if (controller.signal.aborted) return;
			if (target.subject) await fetchSubject(target.subject);
			else {
				const loaded = kinds.flatMap(kind => effective[kind] ? [{ kind, id: effective[kind].id }] : []);
				await Promise.all([fetchPolicies(), ...loaded.map(fetchSubject)]);
			}
		});
	}
</script>

{#snippet quotaValues(limits: Limits)}
	<dl class="my-3 grid gap-2 text-sm sm:grid-cols-3">
		{#each fields as key (key)}
			<div class="min-w-0">
				<dt class="text-ink-2">{t(`quota.${key}`)}</dt>
				<dd class="break-all tabular-nums">{limits[key] ?? t('quota.unlimited')}</dd>
			</div>
		{/each}
	</dl>
{/snippet}

<PageShell>
	<PageHeader title={t('quota.title')} subtitle={t('quota.subtitle')} breadcrumb="Palimpsest">
		{#snippet actions()}
			<Button variant="secondary" href="/admin/libraries">{t('quota.back')}</Button>
			<Button variant="secondary" disabled={pending} onclick={() => run(async () => {
				const loaded = kinds.flatMap(kind => effective[kind] ? [{ kind, id: effective[kind].id }] : []);
				await Promise.all([fetchPolicies(), ...loaded.map(fetchSubject)]);
			})}>{t('actions.refresh')}</Button>
		{/snippet}
	</PageHeader>
	<div class="space-y-4" aria-busy={pending}>
		{#if errors.mutation}<Alert>{errors.mutation}</Alert>{/if}
		{#if errors.policies}<Alert>{errors.policies}</Alert>{/if}
		{#each kinds as kind (kind)}
			<Card>
				<h2 class="text-lg font-semibold">{t(`quota.${kind}`)}</h2>
				<h3 class="mt-3 text-sm font-semibold">{t('quota.defaults')}</h3>
				<div class="grid gap-3 lg:grid-cols-2">
					{#each policies.filter(policy => policy.visibility === visibility[kind]) as policy (policy.tier)}
						<Card surface="base" padding="sm">
							<h4 class="font-medium">{t(`quota.${policy.tier}`)} · {t(`quota.${policy.source}`)}</h4>
							{@render quotaValues(policy)}
							<Button variant="secondary" size="sm" disabled={pending} onclick={() => open(
								`${root}/policies/${policy.tier}/${policy.visibility}`, t(`quota.${kind}`) + ' — ' + t(`quota.${policy.tier}`), policy
							)}>{t('quota.editDefault')}</Button>
						</Card>
					{/each}
				</div>
				<form class="mt-4 flex flex-wrap items-end gap-2" onsubmit={(event) => {
					event.preventDefault(); void run(() => fetchSubject({ kind, id: ids[kind] }));
				}}>
					<label class="flex min-w-0 flex-col gap-1 text-sm" for={`quota-${kind}`}>
						{t(`quota.${kind}Id`)}
						<input id={`quota-${kind}`} class="input" type="text" maxlength="64" spellcheck="false" autocomplete="off"
							bind:value={ids[kind]} disabled={pending} oninput={() => { effective[kind] = null; errors[kind] = ''; }} />
					</label>
					<Button variant="secondary" type="submit" disabled={pending || !ids[kind]}>{t('quota.lookup')}</Button>
				</form>
				{#if errors[kind]}<Alert>{errors[kind]}</Alert>{/if}
				{#if effective[kind]}
					{@const subject = effective[kind]}
					<div class="mt-4 border-t border-line pt-3">
						<h3 class="break-all font-medium">{t('quota.effective')} — {subject.id}</h3>
						<p class="text-sm text-ink-2">{t(`quota.${subject.limits.tier}`)} · {t(`quota.${subject.limits.source}`)}</p>
						{@render quotaValues(subject.limits)}
						<div class="flex flex-wrap gap-2">
							<Button variant="secondary" disabled={pending} onclick={() => editSubject(kind, subject.id, subject.limits)}>{t('quota.editOverride')}</Button>
							{#if subject.limits.source === 'override'}
								<Button variant="secondary" disabled={pending} onclick={() => editSubject(kind, subject.id, subject.limits, true)}>{t('quota.reset')}</Button>
							{/if}
						</div>
					</div>
				{/if}
			</Card>
		{/each}
		<Card>
			<h2 class="text-lg font-semibold">{t('quota.private')}</h2>
			<p class="text-sm text-ink-2">{t('quota.privateHelp')}</p>
		</Card>
		<Card>
			<h2 class="text-lg font-semibold">{t('quota.deployment')}</h2>
			<p class="text-sm text-ink-2">{t('quota.deploymentHelp')}</p>
		</Card>
	</div>
</PageShell>

{#if editor}
	<Modal open dismissible={!pending} onClose={() => { editor = null; }} labelledBy="quota-editor-title">
		<Card surface="modal" class="w-[min(30rem,90vw)]">
			<h2 id="quota-editor-title" class="break-all text-lg font-semibold">{editor.label}</h2>
			<form class="mt-4 space-y-3" onsubmit={(event) => { event.preventDefault(); void save(); }}>
				{#if editor.reset}
					<p>{t('quota.resetHelp')}</p>
				{:else}
					<p class="text-sm text-ink-2">{t(editor.subject ? 'quota.overrideHelp' : 'quota.defaultHelp')}</p>
					{#each fields as key, index (key)}
						<div class="flex flex-wrap items-end gap-2">
							<label class="flex min-w-0 flex-col gap-1 text-sm" for={`quota-limit-${key}`}>
								{t(`quota.${key}`)}
								<input id={`quota-limit-${key}`} class="input" inputmode="numeric" maxlength="19" type="text"
									bind:value={editor.fields[index].value} disabled={pending || editor.fields[index].unlimited} />
							</label>
							<label class="flex items-center gap-1 text-sm">
								<input type="checkbox" bind:checked={editor.fields[index].unlimited} disabled={pending} />
								{t('quota.unlimited')}
							</label>
						</div>
					{/each}
					{#if !valid}<Alert>{t('quota.limitError')}</Alert>{/if}
				{/if}
				<div class="flex flex-wrap justify-end gap-2">
					<Button variant="secondary" disabled={pending} onclick={() => { editor = null; }}>{t('quota.cancel')}</Button>
					<Button variant="primary" type="submit" disabled={pending || (!editor.reset && !valid)}>{t(editor.reset ? 'quota.confirmReset' : 'quota.save')}</Button>
				</div>
			</form>
		</Card>
	</Modal>
{/if}

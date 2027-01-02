<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { ApiError } from '$lib/api/errors';
	import { skillDirectory, type DirectorySkill, type Skill, type SkillPreview } from '$lib/api/skillDirectory';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import SlideOver from '$lib/components/ui/SlideOver.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { t as commonT } from '$lib/i18n/ns/common';

	let { token, projectId, admin, onImported }: {
		token: string;
		projectId?: string;
		admin: boolean;
		onImported: (skill: Skill) => void;
	} = $props();

	type Reference = Pick<DirectorySkill, 'source' | 'skill_id'>;
	const id = $props.id();
	let enabled = $state(false);
	let open = $state(false);
	let statusFailed = $state(false);
	let busy = $state<'status' | 'lookup' | 'preview' | 'import' | null>(null);
	let issue = $state<'unavailable' | 'disabled' | 'invalidReference' | 'notFound' | 'previewFailed' | 'importFailed' | 'changed' | null>(null);
	let query = $state('');
	let input = $state('');
	let results = $state<DirectorySkill[] | null>(null);
	let selected = $state<Reference | null>(null);
	let preview = $state<SkillPreview | null>(null);
	let success = $state(false);
	let heading = $state<HTMLElement>();
	let searchInput = $state<HTMLInputElement | null>(null);
	let request: AbortController | undefined;
	const searchValid = $derived(Array.from(query.trim()).length >= 2);
	const sourceLink = $derived.by(() => {
		const url = URL.parse(preview?.source_url ?? '');
		return url?.protocol === 'https:' && !url.username && !url.password && !url.port
			&& ['github.com', 'raw.githubusercontent.com', 'skills.sh', 'www.skills.sh'].includes(url.hostname)
			? url.href : null;
	});

	function reset() {
		request?.abort();
		request = undefined;
		busy = null;
		issue = null;
		query = '';
		input = '';
		results = null;
		selected = null;
		preview = null;
		success = false;
	}

	function begin(stage: NonNullable<typeof busy>) {
		request?.abort();
		request = new AbortController();
		busy = stage;
		issue = null;
		return { token, projectId, signal: request.signal };
	}

	async function checkStatus() {
		const scope = begin('status');
		try {
			statusFailed = false;
			const status = await skillDirectory.status(scope);
			if (!scope.signal.aborted) enabled = status.enabled === true;
		} catch (error) {
			if (!scope.signal.aborted) statusFailed = !(error instanceof ApiError && [403, 404].includes(error.status));
		} finally {
			if (!scope.signal.aborted) busy = null;
		}
	}

	onMount(() => {
		void checkStatus();
		return () => request?.abort();
	});

	function recordFailure(error: unknown, fallback: NonNullable<typeof issue>) {
		if (error instanceof ApiError) {
			if (error.message === 'skill_directory_disabled') { issue = 'disabled'; return; }
			if (error.message === 'invalid_skill_reference') { issue = 'invalidReference'; return; }
			if (error.status === 404) { issue = 'notFound'; return; }
			if (error.status === 503) { issue = 'unavailable'; return; }
		}
		issue = fallback;
	}

	async function lookup(resolve: boolean) {
		if (busy || (resolve ? !input.trim() : !searchValid)) return;
		const scope = begin('lookup');
		results = null;
		try {
			if (resolve) {
				const response = await skillDirectory.resolve(input.trim(), scope);
				if (scope.signal.aborted) return;
				results = response.items;
				if (response.skill_id) {
					await showPreview({ source: response.source, skill_id: response.skill_id });
				}
			} else {
				const response = await skillDirectory.search(query.trim(), scope);
				if (!scope.signal.aborted) results = response.items;
			}
		} catch (error) {
			if (!scope.signal.aborted) recordFailure(error, 'unavailable');
		} finally {
			if (!scope.signal.aborted) busy = null;
		}
	}

	async function showPreview(reference: Reference) {
		const scope = begin('preview');
		selected = reference;
		preview = null;
		try {
			const response = await skillDirectory.preview(reference, scope);
			if (!scope.signal.aborted) preview = response;
		} catch (error) {
			if (!scope.signal.aborted) recordFailure(error, 'previewFailed');
		} finally {
			if (!scope.signal.aborted) {
				busy = null;
				await tick();
				heading?.focus();
			}
		}
	}

	async function back() {
		request?.abort();
		busy = null;
		selected = null;
		preview = null;
		issue = null;
		await tick();
		searchInput?.focus();
	}

	async function importSkill() {
		if (busy || !preview?.importable || preview.blockers.length) return;
		const scope = begin('import');
		try {
			const imported = await skillDirectory.import(preview, admin, scope);
			if (scope.signal.aborted) return;
			success = true;
			onImported(imported);
			await tick();
			heading?.focus();
		} catch (error) {
			if (scope.signal.aborted) return;
			if (error instanceof ApiError && error.status === 409 && error.message === 'skill_changed') {
				preview = null;
				issue = 'changed';
			} else {
				recordFailure(error, 'importFailed');
			}
		} finally {
			if (!scope.signal.aborted) busy = null;
		}
	}

	function warning(code: string) {
		switch (code) {
			case 'resources_not_imported': return t('extensions.directory.resources');
			case 'scripts_not_imported': return t('extensions.directory.scripts');
			case 'allowed_tools_ignored': return t('extensions.directory.allowedTools');
			default: return code;
		}
	}

	function blocker(code: string) {
		switch (code) {
			case 'instructions_too_large': return t('extensions.directory.tooLarge');
			case 'name_missing': return t('extensions.directory.missingName');
			case 'instructions_empty': return t('extensions.directory.emptyInstructions');
			default: return code;
		}
	}
</script>

{#if enabled}
	<Button class="min-h-11! whitespace-normal!" variant="secondary" onclick={async () => { open = true; await tick(); searchInput?.focus(); }}>
		{t('extensions.directory.title')}
	</Button>
{:else if statusFailed}
	<Alert tone="warning" flat>{t('extensions.directory.unavailable')}</Alert>
	<Button class="min-h-11! whitespace-normal!" variant="secondary" disabled={busy === 'status'} onclick={checkStatus}>{t('extensions.directory.retry')}</Button>
{/if}

<SlideOver bind:open title={t('extensions.directory.title')} dismissible={busy !== 'import'} onClose={reset}>
	{#if success}
		<h3 bind:this={heading} tabindex="-1" class="text-base font-semibold text-ink-0">{t('extensions.directory.imported')}</h3>
		<p class="text-sm text-ink-2">{t('extensions.directory.manage')}</p>
	{:else if selected}
		<h3 bind:this={heading} tabindex="-1" class="[overflow-wrap:anywhere] text-base font-semibold text-ink-0">{preview?.name ?? selected.skill_id}</h3>
		{#if preview}
			{#if preview.description}<p class="[overflow-wrap:anywhere] text-sm text-ink-2">{preview.description}</p>{/if}
			<Alert tone="warning" flat>{t('extensions.directory.untrusted')}</Alert>
			<p class="text-sm text-ink-2">{t(admin ? 'extensions.directory.globalTarget' : 'extensions.directory.privateTarget')}</p>
			<dl class="grid gap-2 border-y border-line py-3 text-sm [overflow-wrap:anywhere]">
				<div>
					<dt class="font-medium text-ink-0">{t('extensions.directory.source')}</dt>
					<dd class="text-ink-2">
						{preview.source} / {preview.skill_id}<br />
						{#if sourceLink}<a class="underline" href={sourceLink} target="_blank" rel="noreferrer">{preview.source_url}</a>
						{:else}{preview.source_url}{/if}
					</dd>
				</div>
				<div><dt class="font-medium text-ink-0">{t('extensions.directory.digest')}</dt><dd class="text-ink-2"><code>{preview.content_digest}</code></dd></div>
				{#if preview.license}<div><dt class="font-medium text-ink-0">{t('extensions.directory.license')}</dt><dd class="text-ink-2">{preview.license}</dd></div>{/if}
			</dl>
			{#if !preview.importable || preview.blockers.length}
				<Alert tone="danger" flat>
					{t('extensions.directory.blocked')}
					{#if preview.blockers.length}<ul class="list-inside list-disc">{#each preview.blockers as code}<li>{blocker(code)}</li>{/each}</ul>{/if}
				</Alert>
			{/if}
			{#if preview.warnings.length}
				<Alert tone="warning" flat><ul class="list-inside list-disc">{#each preview.warnings as code}<li>{warning(code)}</li>{/each}</ul></Alert>
			{/if}
			<h4 class="text-sm font-semibold text-ink-0">{t('extensions.directory.instructions')}</h4>
			<p class="text-sm text-ink-2">{t('extensions.directory.size', { count: preview.instruction_chars.toLocaleString(intlLocale()), limit: preview.size_limit.toLocaleString(intlLocale()) })}</p>
			{#if preview.instruction_chars > 4000}<p class="text-sm text-ink-2">{t('extensions.directory.truncated')}</p>{/if}
			<pre class="rounded-md border border-line bg-surface-sunken p-3 text-sm text-ink-1 whitespace-pre-wrap [overflow-wrap:anywhere]">{preview.instructions_preview}</pre>
		{/if}
	{:else}
		<p class="text-sm text-ink-2">{t('extensions.directory.mcpHint')}</p>
		<form class="grid gap-2" onsubmit={(event) => { event.preventDefault(); void lookup(false); }}>
			<Field for={`${id}-search`} label={t('extensions.directory.searchLabel')}>
				<TextInput id={`${id}-search`} type="search" bind:value={query} bind:element={searchInput} maxlength={100} />
			</Field>
			<div><Button class="min-h-11! whitespace-normal!" type="submit" disabled={!searchValid || !!busy}>{t('extensions.directory.search')}</Button></div>
		</form>
		<form class="grid gap-2 border-t border-line pt-4" onsubmit={(event) => { event.preventDefault(); void lookup(true); }}>
			<Field for={`${id}-reference`} label={t('extensions.directory.referenceLabel')} help={t('extensions.directory.referenceHelp')}>
				<TextInput id={`${id}-reference`} bind:value={input} autocomplete="off" />
			</Field>
			<div><Button class="min-h-11! whitespace-normal!" type="submit" variant="secondary" disabled={!input.trim() || !!busy}>{t('extensions.directory.resolve')}</Button></div>
		</form>
		{#if results?.length}
			<ul aria-label={t('extensions.directory.results')} class="divide-y divide-line border-y border-line">
				{#each results as skill (skill.id)}
					<li class="flex flex-wrap items-center justify-between gap-2 py-3">
						<div class="min-w-0 flex-1 [overflow-wrap:anywhere]">
							<p class="text-sm font-semibold text-ink-0">{skill.name}</p>
							<p class="text-sm text-ink-2">{skill.source}{#if skill.installs != null} · {t('extensions.directory.installs', { count: skill.installs.toLocaleString(intlLocale()) })}{/if}</p>
						</div>
						<Button class="min-h-11! whitespace-normal!" variant="secondary" ariaLabel={t('extensions.directory.previewName', { name: skill.name })} onclick={() => showPreview(skill)}>{t('extensions.directory.preview')}</Button>
					</li>
				{/each}
			</ul>
		{:else if results}
			<p role="status" class="text-sm text-ink-2">{t('extensions.directory.empty')}</p>
		{/if}
	{/if}
	{#if issue}<Alert tone="danger" flat>{t(`extensions.directory.${issue}`)}</Alert>{/if}
	{#if busy}<LoadingState variant="inline" label={t(busy === 'import' ? 'extensions.directory.importing' : 'extensions.directory.loading')} />{/if}

	{#snippet footer()}
		{#if selected && !success}
			<Button class="min-h-11! whitespace-normal!" variant="secondary" disabled={busy === 'import'} onclick={back}>{t('extensions.directory.back')}</Button>
			{#if preview}
				<Button class="min-h-11! whitespace-normal!" disabled={!!busy || !preview.importable || !!preview.blockers.length} onclick={importSkill}>{t('extensions.directory.confirm')}</Button>
			{:else if !busy}
				<Button class="min-h-11! whitespace-normal!" onclick={() => selected && showPreview(selected)}>{t('extensions.directory.repreview')}</Button>
			{/if}
		{:else}
			<Button class="min-h-11! whitespace-normal!" variant="secondary" onclick={() => { open = false; reset(); }}>{commonT('actions.close')}</Button>
		{/if}
	{/snippet}
</SlideOver>

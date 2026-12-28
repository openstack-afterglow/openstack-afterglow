<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { ApiError } from '$lib/api/errors';
	import { Alert, Button, Card, Pagination, Pill, ResponsiveTable, TableShell, TextInput, ToggleGroup } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import { t as tp } from '$lib/i18n/ns/gpu-packages';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import {
		REQUESTS_PATH, callErrorText, isOpen, packageRequestErrorText, type PackageInventory, type PackageMatches, type PackageRequestRow,
	} from '$lib/utils/gpuPackageRequests';
	import {
		PACKAGES_PATH, packageOsText, packagePhaseText, type PackageAnswer, type PackageDetail, type PackageOperation,
	} from '$lib/utils/gpuPackages';
	import AptCacheSearch from './AptCacheSearch.svelte';
	import PackageChange from './PackageChange.svelte';
	import PackageRequestForm from './PackageRequestForm.svelte';
	import PackageRequestList from './PackageRequestList.svelte';
	import PackageSources from './PackageSources.svelte';

	/** Installed and available packages of one instance. The server decides who sees what; without a right this shows nothing. */
	let { residentId, token, projectId }: { residentId: string; token: string; projectId: string } = $props();
	const id = $props.id();
	const PAGE = 50;
	const SEARCH_PAGE = 100;
	type List = 'updates' | 'installed' | 'available' | 'sources';
	interface Row { name: string; installed: string | null; version: string | null; origin?: string | null; security?: boolean; held?: string }

	const controller = new AbortController();
	let view = $state.raw<PackageInventory | null>(null);
	let requests = $state.raw<PackageRequestRow[]>([]);
	let hidden = $state(false);
	let loadError = $state(false);
	let list = $state<List>('updates');
	let query = $state('');
	let securityOnly = $state(false);
	let page = $state(1);
	let matches = $state.raw<PackageMatches | null>(null);
	let searching = $state(false);
	let working = $state.raw<PackageOperation | null>(null);
	let error = $state('');
	let changing = $state(false);
	let asking = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	let searched = 0;

	const time = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	const number = $derived(new Intl.NumberFormat(intlLocale()));
	const updates = $derived((view?.upgradable ?? []).filter(row => (!securityOnly || row.security)
		&& query.toLowerCase().split(/\s+/).every(word => row.name.includes(word))));
	const rows = $derived<Row[]>(list === 'updates'
		? updates.slice((page - 1) * PAGE, page * PAGE).map(row => ({
			name: row.name, installed: row.old, version: row.new, origin: row.origin, security: row.security,
			held: row.hold === 'protected' ? tp('hold.protected') : row.hold ? tp('hold.system') : undefined,
		}))
		: (matches?.items ?? []).map(row => ({
			name: row.name, installed: row.installed, version: list === 'installed' ? row.update : row.version, held: row.held ? tp('hold.system') : undefined,
		})));
	const total = $derived(list === 'updates' ? updates.length : matches?.total ?? 0);
	const size = $derived(list === 'updates' ? PAGE : SEARCH_PAGE);
	const pages = $derived(Math.max(1, Math.ceil(total / size)));
	const lists = $derived(view?.checked ? [
		{ value: 'updates', label: t('list.updates', { count: number.format(view.totals?.pending ?? 0) }) },
		{ value: 'installed', label: t('list.installed', { count: number.format(view.installed_total ?? 0) }) },
		{ value: 'available', label: t('list.available', { count: number.format(view.available_total ?? 0) }) },
		{ value: 'sources', label: t('list.sources', { count: number.format(view.sources?.length ?? 0) }) },
	] : []);

	function statement(shown: PackageInventory): { tone: 'success' | 'warning' | 'danger' | 'info'; text: string } {
		const { pending = 0, security = 0, held = 0 } = shown.totals ?? {};
		switch (shown.statement) {
			case 'security': return { tone: 'danger', text: t('state.security', { pending, security }) };
			case 'updates': return { tone: 'warning', text: t('state.updates', { pending: pending - held }) };
			case 'held': return { tone: 'info', text: t('state.held', { held }) };
			case 'current': return { tone: 'success', text: t('state.current') };
			default: return { tone: 'warning', text: t('state.unknown') };
		}
	}

	async function load(): Promise<void> {
		clearTimeout(timer);
		const options = { signal: controller.signal, refresh: true };
		const [shown, asked] = await Promise.allSettled([
			api.get<PackageInventory>(`${PACKAGES_PATH}/instances/${encodeURIComponent(residentId)}`, token, projectId, options),
			api.get<{ items: PackageRequestRow[] }>(`${REQUESTS_PATH}/mine`, token, projectId, options),
		]);
		if (controller.signal.aborted) return;
		if (asked.status === 'fulfilled') requests = asked.value.items.filter(row => row.resident_id === residentId);
		if (shown.status === 'fulfilled') {
			view = shown.value;
			hidden = loadError = false;
		} else {
			hidden = shown.reason instanceof ApiError && shown.reason.status === 404;
			loadError = !hidden;
		}
		if (requests.some(row => isOpen(row.state))) timer = setTimeout(() => void load(), requests.some(row => row.state === 'installing') ? 8000 : 30000);
	}

	onMount(() => {
		void load();
		return () => { controller.abort(); clearTimeout(timer); clearTimeout(searchTimer); };
	});

	async function search(delay = 0): Promise<void> {
		clearTimeout(searchTimer);
		const current = ++searched;
		if (list !== 'installed' && list !== 'available') return;
		searching = true;
		searchTimer = setTimeout(async () => {
			const params = new URLSearchParams({ list, q: query.trim().slice(0, 100), offset: String((page - 1) * SEARCH_PAGE) });
			try {
				const next = await api.get<PackageMatches>(`${PACKAGES_PATH}/instances/${encodeURIComponent(residentId)}/search?${params}`, token, projectId, { signal: controller.signal, refresh: true });
				if (current === searched) matches = next;
			} catch {
				if (current === searched && !controller.signal.aborted) error = tp('loadFailed');
			} finally {
				if (current === searched) searching = false;
			}
		}, delay);
	}
	function open(next: List): void {
		list = next;
		page = 1;
		matches = null;
		void search();
	}
	function turn(next: number): void {
		page = next;
		void search();
	}

	/** Follow an operation of this instance to its end, then show the new state. */
	async function follow(operation: PackageOperation): Promise<void> {
		working = operation;
		while (!controller.signal.aborted && working?.status === 'working') {
			await new Promise(resolve => setTimeout(resolve, 3000));
			if (controller.signal.aborted) return;
			try {
				working = await api.get<PackageDetail>(`${PACKAGES_PATH}/${encodeURIComponent(operation.id)}`, token, projectId, { signal: controller.signal, refresh: true });
			} catch { /* Asked again; the operation does not depend on this page. */ }
		}
		if (controller.signal.aborted) return;
		if (working?.error_code) error = packageRequestErrorText(working.error_code);
		working = null;
		await load();
		void search();
	}

	async function check(): Promise<void> {
		error = '';
		try {
			const answer = await api.post<PackageAnswer>(`${PACKAGES_PATH}/instances/${encodeURIComponent(residentId)}/apt-cache/refresh`, {}, token, projectId);
			const [item] = answer.items;
			if (item?.operation) void follow(item.operation);
			else error = packageRequestErrorText(item?.error_code ?? null);
		} catch (caught) {
			error = callErrorText(caught);
		}
	}

	async function changeSource(name: string, action: 'disable' | 'remove'): Promise<void> {
		const message = action === 'disable' ? t('source.disableConfirm', { name }) : t('source.removeConfirm', { name });
		if (!await confirmDialog(message, { confirmLabel: action === 'disable' ? t('source.disable') : t('source.remove') })) return;
		error = '';
		try {
			void follow(await api.post<PackageOperation>(`${PACKAGES_PATH}/source`, { resident_id: residentId, source: name, action }, token, projectId));
		} catch (caught) {
			error = callErrorText(caught);
		}
	}
</script>

{#snippet notes(row: Row)}
	{#if row.security}<Pill tone="danger">{tp('detail.security')}</Pill>{/if}
	{#if row.held}<Pill tone="neutral">{row.held}</Pill>{/if}
{/snippet}

{#if view || loadError || requests.length}
	<section aria-labelledby={`${id}-title`}>
		<Card surface="base">
			<div class="space-y-4">
				<div class="flex flex-wrap items-start justify-between gap-3">
					<div class="min-w-0">
						<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0">{t('title')}</h2>
						{#if view?.supported}<p class="text-sm text-ink-2">{t('description')}</p>{/if}
					</div>
					{#if view?.supported}
						<div class="flex flex-wrap gap-2">
							{#if view.manager}
								<Button variant="secondary" disabled={Boolean(working)} onclick={() => void check()}>{t('cache.refresh')}</Button>
								<Button disabled={Boolean(working)} onclick={() => { changing = true; }}>{t('install')}</Button>
							{:else}
								<Button onclick={() => { asking = true; }}>{t('request')}</Button>
							{/if}
						</div>
					{/if}
				</div>
				{#if view?.supported}<AptCacheSearch {residentId} {token} {projectId} />{/if}
				{#if loadError}
					<Alert flat tone="warning">
						{tp('loadFailed')}
						{#snippet actions()}<Button variant="secondary" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
					</Alert>
				{/if}
				{#if error}<Alert flat tone="danger">{error}</Alert>{/if}
				{#if working}<LoadingState variant="inline" label={packagePhaseText(working)} />{/if}
				{#if view}
					{#if !view.supported}
						<Alert flat tone="warning">{t('unsupported')}{#if view.os} ({packageOsText(view.os)}){/if}</Alert>
					{:else if !view.checked}
						<p class="text-sm text-ink-1">{view.manager ? t('unchecked') : t('uncheckedUser')}</p>
					{:else}
						{@const state = statement(view)}
						<Alert flat tone={state.tone}>{state.text}</Alert>
						<div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-2">
							{#if view.updated_at}<span>{t('updatedAt', { time: time.format(new Date(view.updated_at)) })}</span>{/if}
							{#if view.os}<span>{packageOsText(view.os)}{view.kernel ? ` · ${view.kernel}` : ''}</span>{/if}
							{#if view.reboot_required}<Pill tone="warning">{tp('row.reboot')}</Pill>{/if}
						</div>
						{#if view.outdated}<p class="text-sm text-state-warning-text">{t('state.outdated')}</p>{/if}
						{#if view.messages?.length}
							<ul class="space-y-1 text-sm text-ink-2" role="list">{#each view.messages as message, index (index)}<li class="break-words font-mono text-xs">{message}</li>{/each}</ul>
						{/if}
						<div class="max-w-full overflow-x-auto"><ToggleGroup value={list} options={lists} ariaLabel={t('list.label')} onchange={(value) => open(value as List)} /></div>
						{#if list === 'sources'}
							<PackageSources sources={view.sources ?? []} manager={view.manager} disabled={Boolean(working)} onaction={(name, action) => void changeSource(name, action)} />
						{:else}
							<div class="flex flex-wrap items-center gap-3">
								<div class="w-full sm:w-72">
									<TextInput type="search" ariaLabel={t('list.search')} placeholder={t('list.search')} value={query} maxlength={100} spellcheck={false}
										oninput={(event) => { query = (event.currentTarget as HTMLInputElement).value; page = 1; void search(300); }} />
								</div>
								{#if list === 'updates'}
									<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" checked={securityOnly} onchange={(event) => { securityOnly = event.currentTarget.checked; page = 1; }} />{t('list.securityOnly')}</label>
								{/if}
								{#if searching}<LoadingState variant="inline" />{/if}
							</div>
							{#if rows.length}
								<ResponsiveTable embedded>
									{#snippet cards()}
										<ul class="divide-y divide-line border-y border-line" role="list">
											{#each rows as row (row.name)}
												<li class="min-w-0 space-y-1 py-2 text-sm">
													<div class="flex flex-wrap items-center gap-2"><code class="break-all font-mono text-ink-0">{row.name}</code>{@render notes(row)}</div>
													<p class="break-all font-mono text-xs text-ink-2">{[row.installed, row.version].filter(Boolean).join(' → ')}</p>
													{#if row.origin}<p class="break-all text-xs text-ink-2">{row.origin}</p>{/if}
												</li>
											{/each}
										</ul>
									{/snippet}
									<TableShell density="compact">
										<table>
											<thead><tr>
												<th scope="col">{t('col.package')}</th>
												<th scope="col">{t('col.installed')}</th>
												<th scope="col">{list === 'available' ? t('col.version') : t('col.candidate')}</th>
												{#if list === 'updates'}<th scope="col">{t('col.origin')}</th>{/if}
												<th scope="col">{t('col.note')}</th>
											</tr></thead>
											<tbody>
												{#each rows as row (row.name)}
													<tr>
														<td class="font-mono text-ink-0">{row.name}</td>
														<td class="font-mono text-xs text-ink-2">{row.installed ?? '—'}</td>
														<td class="font-mono text-xs text-ink-1">{row.version ?? '—'}</td>
														{#if list === 'updates'}<td class="text-xs text-ink-2">{row.origin ?? '—'}</td>{/if}
														<td>{@render notes(row)}</td>
													</tr>
												{/each}
											</tbody>
										</table>
									</TableShell>
								</ResponsiveTable>
								{#if pages > 1}
									<Pagination {page} totalPages={pages} {total} pageSize={size} hasPrev={page > 1} hasNext={page < pages} onPrev={() => turn(page - 1)} onNext={() => turn(page + 1)} />
								{/if}
							{:else if !searching}
								<p class="text-sm text-ink-2">{list === 'updates' && !query && !securityOnly ? t('state.current') : t('list.empty')}</p>
							{/if}
						{/if}
					{/if}
				{/if}
				<PackageRequestList {requests} {token} {projectId} onchanged={() => void load()} />
			</div>
		</Card>
	</section>
{/if}

{#if changing && view}
	<PackageChange resident={{ id: residentId, name: view.name }} {token} {projectId} onclose={() => { changing = false; void load(); void search(); }} />
{/if}
{#if asking && view}
	<PackageRequestForm {residentId} known={view.known_sources} {token} {projectId} onclose={() => { asking = false; }} onsent={() => { asking = false; void load(); }} />
{/if}

<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { createApiAccessController, type ApiAccessKind } from '$lib/stores/apiAccessController.svelte';
	import { t } from '$lib/i18n/ns/account';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { OwnAccessKey, OwnApplication } from '$lib/types/apiAccess';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { credentialExpiry, expiryTime, type CredentialExpiry } from '$lib/utils/credentialExpiry';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import ApiAccessForm from './ApiAccessForm.svelte';
	import ApiAccessIssued from './ApiAccessIssued.svelte';

	const ctrl = createApiAccessController();
	const uid = $props.id();
	const EXPIRY_TONES = { expired: 'danger', soon: 'warning', later: 'neutral', none: 'warning', unknown: 'warning' } as const;
	const KINDS = ['application', 'key'] as const;
	const times = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));

	const roleNames = (row: OwnApplication) => row.roles.map(role => role.name || role.id);
	const keyName = (row: OwnAccessKey) => row.deletable ? row.name || row.access : t('apiAccess.key.managed');
	function expiryLabel(state: CredentialExpiry) {
		if (state === 'none') return t('apiAccess.neverExpires');
		if (state === 'expired') return t('apiAccess.expired');
		if (state === 'soon') return t('apiAccess.expiringSoon');
		return state === 'later' ? t('apiAccess.expiresLater') : t('apiAccess.expiryUnknown');
	}
	function timeLabel(value: string) {
		const time = expiryTime(value);
		return time === null ? value : times.format(time);
	}

	let applicationSearch = $state(''), keySearch = $state('');
	const applicationColumns = $derived<TableColumn<OwnApplication>[]>([
		{ key: 'name', label: t('keypairs.name'), value: row => row.name, filterable: false },
		{ key: 'roles', label: t('apiAccess.roles'), value: row => roleNames(row).join(', '), filterValues: roleNames },
		{ key: 'expiry', label: t('apiAccess.expiry'), value: row => expiryTime(row.expires_at), filterValues: row => [credentialExpiry(row.expires_at)], format: (_, row) => expiryLabel(credentialExpiry(row.expires_at)) },
	]);
	const keyColumns = $derived<TableColumn<OwnAccessKey>[]>([
		{ key: 'name', label: t('keypairs.name'), value: keyName, filterable: false },
		{ key: 'access', label: t('apiAccess.key.access'), value: row => row.access, filterable: false },
		{ key: 'created', label: t('apiAccess.key.created'), value: row => expiryTime(row.created_at), format: (_, row) => row.created_at ? timeLabel(row.created_at) : '—' },
	]);
	const applicationView = createTableView<OwnApplication>({
		locale: () => intlLocale(), rows: () => ctrl.rows.application ?? [], columns: () => applicationColumns, search: () => applicationSearch,
		searchable: row => [row.name, row.description, row.id, ...roleNames(row)],
	});
	const keyView = createTableView<OwnAccessKey>({
		locale: () => intlLocale(), rows: () => ctrl.rows.key ?? [], columns: () => keyColumns, search: () => keySearch,
		searchable: row => [keyName(row), row.access],
	});

	// The tutorial deletes only what this page issued during its life.
	let lastIssuedId = $state<string | null>(null);
	$effect(() => { const issued = ctrl.issued; if (issued) untrack(() => { lastIssuedId = issued.row.id; }); });

	async function remove(kind: ApiAccessKind, id: string, name: string) {
		const owner = sessionScopeKey(get(auth));
		// The S3 gateways remember a key they have checked for about five minutes.
		const question = kind === 'key' ? t('apiAccess.key.deleteConfirm', { name }) : t('apiAccess.deleteConfirm', { name });
		if (!(await confirmDialog(question, { confirmLabel: t('keypairs.delete') }))) return;
		// The project may have changed while the question was open.
		if (sessionScopeKey(get(auth)) === owner) await ctrl.remove(kind, id);
	}

	const modal = $derived(ctrl.issued ? 'issued' : ctrl.creating ? 'create' : ctrl.viewed ? 'view' : null);
	const modalTitle = $derived(modal === 'issued' ? t('apiAccess.issued.title') : modal === 'view' ? t('apiAccess.details')
		: ctrl.creating === 'key' ? t('apiAccess.key.create') : t('apiAccess.application.create'));

	onMount(() => {
		const sync = () => {
			const state = get(auth);
			ctrl.setAuthority({
				sessionId: state.sessionId ?? undefined, token: state.token ?? undefined, userId: state.userId ?? undefined,
				projectId: state.projectId ?? undefined, admin: state.isSystemAdmin,
				ready: !!state.token && get(authReady) && !get(projectSwitching) && !get(logoutInProgress),
			}, sessionScopeKey(state));
		};
		const subscriptions = [auth, authReady, projectSwitching, logoutInProgress].map(store => store.subscribe(sync));
		return () => { for (const unsubscribe of subscriptions) unsubscribe(); ctrl.dispose(); };
	});
</script>

{#snippet expiry(value: string | null)}
	{@const state = credentialExpiry(value)}
	{#if value}<time datetime={value} title={value}>{timeLabel(value)}</time>{/if}
	{#if state !== 'later'}<Pill tone={EXPIRY_TONES[state]}>{expiryLabel(state)}</Pill>{/if}
{/snippet}
{#snippet limits(row: OwnApplication)}
	{#if row.unrestricted}<Pill tone="danger">{t('apiAccess.unrestricted')}</Pill>{/if}
	{#if row.access_rules.length}<Pill>{t('apiAccess.ruleCount', { count: row.access_rules.length })}</Pill>{/if}
{/snippet}
{#snippet applicationActions(row: OwnApplication)}
	<Button variant="ghost" size="sm" onclick={() => ctrl.view(row)}>{t('apiAccess.details')}</Button>
	<Button variant="danger" size="sm" disabled={ctrl.deleting !== null} onclick={() => remove('application', row.id, row.name)} dataTour={row.id === lastIssuedId ? 'api-access-delete' : undefined}>{t('keypairs.delete')}</Button>
{/snippet}
{#snippet keyActions(row: OwnAccessKey)}
	<Button variant="danger" size="sm" disabled={!row.deletable || ctrl.deleting !== null} title={row.deletable ? undefined : t('apiAccess.key.managedHelp')} onclick={() => remove('key', row.id, keyName(row))}>{t('keypairs.delete')}</Button>
{/snippet}
{#snippet placeholder(kind: ApiAccessKind)}
	<!-- "None" may be said only after the list was really read. -->
	{#if ctrl.listErrors[kind]}<p class="text-sm text-ink-2">{t('apiAccess.notConfirmed')}</p>
	{:else if !ctrl.rows[kind]}<LoadingState variant="surface" label={t('apiAccess.loading')} />
	{:else if ctrl.rows[kind].length}<p class="text-sm text-ink-2">{t('apiAccess.noMatches')}</p>
	{:else}<p class="text-sm text-ink-2">{t(`apiAccess.${kind}.empty`)}</p>{/if}
{/snippet}

<div class="space-y-5">
	<div class="flex flex-wrap items-start justify-between gap-3">
		<p class="max-w-2xl text-sm text-ink-2 break-words">{#if ctrl.options?.context}{t('apiAccess.intro', { project: ctrl.options.context.project_name || ctrl.options.context.project_id })}{/if}</p>
		<TutorialStartButton tour="account-api-access" compactOnMobile />
	</div>
	{#if ctrl.optionsError}
		<Alert>{ctrl.optionsError} <Button variant="ghost" size="sm" onclick={() => void ctrl.load()}>{t('apiAccess.retry')}</Button></Alert>
	{:else if ctrl.options?.blocked}
		<Alert tone="warning">{ctrl.refusal('application')}</Alert>
	{/if}
	{#if ctrl.actionError}<Alert>{ctrl.actionError}</Alert>{/if}

	{#each KINDS as kind (kind)}
		<Card>
			<section aria-labelledby={`${uid}-${kind}`} data-tour={`api-access-${kind}`}>
				<div class="mb-4 flex flex-wrap items-start justify-between gap-3">
					<div class="min-w-0 max-w-2xl">
						<h2 id={`${uid}-${kind}`} class="text-sm font-semibold text-ink-0">{t(`apiAccess.${kind}.title`)}</h2>
						<p class="mt-1 text-xs text-ink-2">{t(`apiAccess.${kind}.help`)}</p>
						{#if !ctrl.options?.blocked && ctrl.refusal(kind)}<p class="mt-1 text-xs text-state-warning-text">{ctrl.refusal(kind)}</p>{/if}
					</div>
					<Button size="sm" disabled={!ctrl.canCreate(kind) || ctrl.busy} onclick={() => void ctrl.open(kind)} dataTour={kind === 'application' ? 'api-access-create' : undefined}>{t(`apiAccess.${kind}.create`)}</Button>
				</div>
				{#if ctrl.listErrors[kind]}
					<Alert class="mb-3">{ctrl.listErrors[kind]} <Button variant="ghost" size="sm" onclick={() => void ctrl.load()}>{t('apiAccess.retry')}</Button></Alert>
				{/if}
				{#if kind === 'application'}
					<TableControls view={applicationView} id={`${uid}-application-search`} bind:search={applicationSearch} label={t('apiAccess.application.search')} class="mb-3" />
					<ResponsiveTable>
						{#snippet cards()}
							{#each applicationView.rows as row (row.id)}
								<CompactResourceCard>
									<strong class="break-words text-sm">{row.name}</strong>
									<p class="text-xs text-ink-2 break-words">{roleNames(row).join(', ')}</p>
									<p class="text-xs">{@render expiry(row.expires_at)} {@render limits(row)}</p>
									{#snippet actions()}{@render applicationActions(row)}{/snippet}
								</CompactResourceCard>
							{:else}{@render placeholder(kind)}{/each}
						{/snippet}
						<TableShell><table>
							<thead><tr>{#each applicationColumns as column (column.key)}<TableColumnHeader view={applicationView} columnKey={column.key} />{/each}<th>{t('apiAccess.actions')}</th></tr></thead>
							<tbody>
								{#each applicationView.rows as row (row.id)}<tr>
									<td class="break-words" title={row.id}>{row.name} {@render limits(row)}</td>
									<td class="break-words">{roleNames(row).join(', ')}</td>
									<td>{@render expiry(row.expires_at)}</td>
									<td><div class="flex gap-2">{@render applicationActions(row)}</div></td>
								</tr>{:else}<TablePlaceholderRow colspan={applicationColumns.length + 1}>{@render placeholder(kind)}</TablePlaceholderRow>{/each}
							</tbody>
						</table></TableShell>
					</ResponsiveTable>
				{:else}
					<TableControls view={keyView} id={`${uid}-key-search`} bind:search={keySearch} label={t('apiAccess.key.search')} class="mb-3" />
					<ResponsiveTable>
						{#snippet cards()}
							{#each keyView.rows as row (row.id)}
								<CompactResourceCard>
									<strong class="break-words text-sm">{keyName(row)}</strong>
									<p class="break-all font-mono text-xs">{row.access}</p>
									{#if row.created_at}<p class="text-xs text-ink-2">{t('apiAccess.key.created')}: {timeLabel(row.created_at)}</p>{/if}
									{#snippet actions()}{@render keyActions(row)}{/snippet}
								</CompactResourceCard>
							{:else}{@render placeholder(kind)}{/each}
						{/snippet}
						<TableShell><table>
							<thead><tr>{#each keyColumns as column (column.key)}<TableColumnHeader view={keyView} columnKey={column.key} />{/each}<th>{t('apiAccess.actions')}</th></tr></thead>
							<tbody>
								{#each keyView.rows as row (row.id)}<tr>
									<td class="break-words" title={row.deletable ? undefined : t('apiAccess.key.managedHelp')}>{keyName(row)}</td>
									<td class="break-all font-mono text-xs">{row.access}</td>
									<td>{row.created_at ? timeLabel(row.created_at) : '—'}</td>
									<td>{@render keyActions(row)}</td>
								</tr>{:else}<TablePlaceholderRow colspan={keyColumns.length + 1}>{@render placeholder(kind)}</TablePlaceholderRow>{/each}
							</tbody>
						</table></TableShell>
					</ResponsiveTable>
				{/if}
			</section>
		</Card>
	{/each}

	<Card>
		<h2 class="text-sm font-semibold text-ink-0">{t('apiAccess.life.title')}</h2>
		<ul class="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-2">
			<li>{t('apiAccess.life.password')}</li>
			<li>{t('apiAccess.life.roles')}</li>
			<li>{t('apiAccess.life.disabled')}</li>
		</ul>
	</Card>
</div>

<!-- The secret stays until the person says that it is saved; a click beside the window must not lose it. -->
<Modal open={modal !== null} labelledBy={`${uid}-dialog`} onClose={ctrl.close} dismissible={!ctrl.busy && modal !== 'issued'}>
	<Card surface="modal" padding="lg" class="w-[32rem] max-w-full">
		<h2 id={`${uid}-dialog`} class="mb-5 text-lg font-semibold text-ink-0">{modalTitle}</h2>
		{#if ctrl.issued}
			<ApiAccessIssued issued={ctrl.issued} endpoints={ctrl.options?.endpoints ?? { auth_url: null, region: '', s3_url: null }} onclose={ctrl.close} />
		{:else if ctrl.creating}
			<ApiAccessForm {ctrl} />
		{:else if ctrl.viewed}
			<dl class="space-y-3 text-sm break-words">
				<div><dt class="text-ink-2">{t('keypairs.name')}</dt><dd>{ctrl.viewed.name}</dd></div>
				<div><dt class="text-ink-2">{t('apiAccess.issued.id')}</dt><dd class="font-mono break-all">{ctrl.viewed.id}</dd></div>
				{#if ctrl.viewed.description}<div><dt class="text-ink-2">{t('apiAccess.form.description')}</dt><dd>{ctrl.viewed.description}</dd></div>{/if}
				<div><dt class="text-ink-2">{t('apiAccess.roles')}</dt><dd>{roleNames(ctrl.viewed).join(', ')}</dd></div>
				<div><dt class="text-ink-2">{t('apiAccess.expiry')}</dt><dd>{@render expiry(ctrl.viewed.expires_at)}</dd></div>
				{#if ctrl.viewed.unrestricted}<div><dd>{@render limits(ctrl.viewed)}</dd></div>{/if}
				{#if ctrl.viewed.access_rules.length}
					<div><dt class="text-ink-2">{t('apiAccess.form.rules')}</dt>{#each ctrl.viewed.access_rules as rule, index (index)}<dd class="font-mono text-xs break-all">{rule.service} {rule.method} {rule.path}</dd>{/each}</div>
				{/if}
			</dl>
			<div class="mt-6 flex justify-end"><Button variant="secondary" onclick={ctrl.close}>{t('apiAccess.close')}</Button></div>
		{/if}
	</Card>
</Modal>

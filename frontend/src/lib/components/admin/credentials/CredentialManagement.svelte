<script lang="ts">
  import { onMount, untrack, type Snippet } from 'svelte';
  import { get } from 'svelte/store';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { auth, authReady, projectSwitching } from '$lib/stores/auth';
  import { createAdminCredentialsController } from '$lib/stores/adminCredentialsController.svelte';
  import { isTourActive } from '$lib/tutorial/engine';
  import { createTableView, type TableColumn, type TableViewState } from '$lib/utils/tableView.svelte';
  import { credentialExpiry, expiryTime, type CredentialExpiry } from '$lib/utils/credentialExpiry';
  import type { ApplicationCredential, CredentialFailure, CredentialNamedOwner, CredentialOwnerState, UserCredential } from '$lib/types/adminCredential';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Card from '$lib/components/ui/Card.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import Modal from '$lib/components/ui/Modal.svelte';
  import PageHeader from '$lib/components/ui/PageHeader.svelte';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import Pagination from '$lib/components/ui/Pagination.svelte';
  import Pill from '$lib/components/ui/Pill.svelte';
  import ProgressTrack from '$lib/components/ui/ProgressTrack.svelte';
  import ResourceToolbar from '$lib/components/ui/ResourceToolbar.svelte';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import SearchSelect from '$lib/components/ui/SearchSelect.svelte';
  import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
  import TableControls from '$lib/components/ui/TableControls.svelte';
  import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import TableShell from '$lib/components/ui/TableShell.svelte';
  import TextareaInput from '$lib/components/ui/TextareaInput.svelte';
  import TextInput from '$lib/components/ui/TextInput.svelte';
  import { t } from '$lib/i18n/ns/admin-identity';
  import { t as dt } from '$lib/i18n/ns/domain-admin';
  import { intlLocale } from '$lib/i18n/runtime.svelte';

  type Row = ApplicationCredential | UserCredential;
  let { kind, actions: pageActions, settings }: { kind: 'application' | 'user'; actions?: Snippet; settings?: Snippet } = $props();
  // Each route mounts its own instance, so the kind never changes during its life.
  // svelte-ignore state_referenced_locally
  const ctrl = createAdminCredentialsController(kind);
  const componentId = $props.id();
  const modalTitleId = `${componentId}-title`;
  const PAGE_SIZE = 20;
  const SHOWN_FAILURES = 8;
  const application = $derived(kind === 'application');
  const anchor = $derived(application ? 'admin-app-credentials' : 'admin-user-credentials');

  // Older links carry the owner in the address; they open the full list with that filter on.
  const LINKS = [['domain_id', 'userDomain'], ['user_id', 'user'], ['project_id', 'project']] as const;
  const linked = () => LINKS.map(([param]) => page.url.searchParams.get(param) ?? '');
  const tableState = $state<TableViewState>({ sort: null, filters: {} });
  let applied = linked();
  LINKS.forEach(([, key], index) => { if (applied[index]) tableState.filters[key] = [applied[index]]; });
  $effect(() => {
    const next = linked();
    untrack(() => {
      if (next.every((value, index) => value === applied[index])) return;
      const filters = { ...tableState.filters };
      LINKS.forEach(([, key], index) => {
        if (next[index] === applied[index]) return;
        if (next[index]) filters[key] = [next[index]]; else delete filters[key];
      });
      applied = next;
      tableState.filters = filters;
    });
  });
  $effect(() => {
    const next = LINKS.map(([, key]) => { const values = tableState.filters[key] ?? []; return values.length === 1 && !values[0].startsWith('\u0000') ? values[0] : ''; });
    untrack(() => {
      if (next.every((value, index) => value === applied[index])) return;
      applied = next;
      const url = new URL(page.url);
      LINKS.forEach(([param], index) => { if (next[index]) url.searchParams.set(param, next[index]); else url.searchParams.delete(param); });
      void goto(url, { replaceState: true, keepFocus: true, noScroll: true });
    });
  });

  let search = $state('');
  let currentPage = $state(1);
  // Tutorial delete anchors target only the credential issued or created in this page instance.
  let lastIssuedId = $state<string | null>(null);
  $effect(() => { const issued = ctrl.issued; if (issued) untrack(() => { lastIssuedId = issued.id; }); });
  const ownId = $derived(application ? lastIssuedId : ctrl.created?.id ?? null);

  const title = $derived(t(application ? 'credentials.applicationTitle' : 'credentials.userTitle'));
  const expiryFormatter = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
  const numbers = $derived(new Intl.NumberFormat(intlLocale()));
  function expiryLabel(value: string) {
    const time = expiryTime(value);
    return time === null ? value : expiryFormatter.format(time);
  }
  function expiryStateLabel(state: CredentialExpiry) {
    if (state === 'none') return dt('credentials.neverExpires');
    if (state === 'expired') return dt('credentials.expired');
    if (state === 'soon') return t('credentials.expiringSoon');
    return state === 'later' ? t('credentials.expiresLater') : t('credentials.expiryUnknown');
  }
  const EXPIRY_TONES = { expired: 'danger', soon: 'warning', later: 'neutral', none: 'neutral', unknown: 'warning' } as const;
  const stateLabel = (state: CredentialOwnerState | null | undefined) =>
    state === 'deleted' ? t('credentials.ownerDeleted') : state === 'unknown' ? t('credentials.ownerUnknown') : '';
  /** Names repeat across domains, so a filter value also shows its domain; a lost name leaves the ID. */
  const ownerLabel = (id: string, name?: string, domain?: string) => name ? (domain ? `${name} · ${domain}` : name) : id;
  const rowTitle = (row: Row) => 'name' in row ? row.name : row.type;
  /** An S3 key that was issued on the web has a name; its type stays the value to sort and filter by. */
  const rowLabel = (row: Row) => 'key_name' in row && row.key_name ? `${row.type} · ${row.key_name}` : rowTitle(row);

  const columns = $derived<TableColumn<Row>[]>([
    ...(application
      ? [{ key: 'name', label: t('form.name'), value: rowTitle, filterable: false } satisfies TableColumn<Row>]
      : [{ key: 'type', label: t('credentials.type'), value: rowTitle } satisfies TableColumn<Row>]),
    { key: 'user', label: t('credentials.userName'), value: row => row.user_name || row.user_id, filterValues: row => [row.user_id], format: (_, row) => ownerLabel(row.user_id, row.user_name, row.user_domain_name) },
    { key: 'userDomain', label: t('credentials.userDomain'), value: row => row.user_domain_name || row.user_domain_id, filterValues: row => [row.user_domain_id], format: (_, row) => row.user_domain_name || row.user_domain_id || '' },
    { key: 'project', label: t('credentials.projectName'), value: row => row.project_name || row.project_id, filterValues: row => [row.project_id], format: (_, row) => ownerLabel(row.project_id ?? '', row.project_name, row.project_domain_name) },
    { key: 'projectDomain', label: t('credentials.projectDomain'), value: row => row.project_domain_name || row.project_domain_id, filterValues: row => [row.project_domain_id], format: (_, row) => row.project_domain_name || row.project_domain_id || '' },
    ...(application ? [{
      key: 'expiry', label: t('credentials.expiry'),
      value: row => 'expires_at' in row ? expiryTime(row.expires_at) : null,
      filterValues: row => ['expires_at' in row ? credentialExpiry(row.expires_at) : 'none'],
      format: (_, row) => expiryStateLabel('expires_at' in row ? credentialExpiry(row.expires_at) : 'none'),
    } satisfies TableColumn<Row>] : []),
  ]);
  const tableView = createTableView<Row>({
    rows: () => ctrl.items as Row[], state: tableState, locale: () => intlLocale(), search: () => search, columns: () => columns,
    searchable: row => [row.id, rowLabel(row), 'description' in row ? row.description : '', row.user_id, row.user_name, row.user_domain_name, row.project_id, row.project_name, row.project_domain_name].map(value => String(value ?? '')),
  });
  // While a tour runs, keep the row it just created on the first page so the delete step can find it.
  const filtered = $derived.by(() => {
    const rows = tableView.rows;
    const own = ownId && isTourActive() ? rows.find(row => row.id === ownId) : undefined;
    return own ? [own, ...rows.filter(row => row !== own)] : rows;
  });
  const totalPages = $derived(Math.max(1, Math.ceil(filtered.length / PAGE_SIZE)));
  const shown = $derived(filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE));
  const condition = $derived(JSON.stringify([search, tableView.filters, tableView.sort]));
  $effect(() => { condition; untrack(() => { currentPage = 1; }); });
  $effect(() => { if (currentPage > totalPages) currentPage = totalPages; });
  const hasFilters = $derived(Boolean(search || Object.keys(tableView.filters).length));

  const managedTotal = $derived(Object.values(ctrl.managed).reduce((sum, count) => sum + count, 0));
  const managedDetail = $derived(Object.entries(ctrl.managed).map(([type, count]) => `${type === 'system-account' ? t('credentials.systemAccount') : type} ${numbers.format(count)}`).join(', '));
  function failureLabel(failure: CredentialFailure) {
    const name = failure.name || failure.id;
    const part = failure.kind === 'user' ? t('credentials.partUser', { name })
      : failure.kind === 'domain' ? t('credentials.partDomain', { name })
      : failure.kind === 'domains' ? t('credentials.partDomains')
      : failure.kind === 'projects' ? t('credentials.partProjects') : t('credentials.partCredentials');
    return failure.reason === 'truncated' ? t('credentials.partTruncated', { part }) : part;
  }
  const progressText = $derived(ctrl.progress ? t('credentials.progress', { scanned: numbers.format(ctrl.progress.scanned), total: numbers.format(ctrl.progress.total) }) : '');

  const ownerOptions = (owners: CredentialNamedOwner[]) => owners.map(owner => ({ value: owner.id, label: owner.name || owner.id, description: `${owner.domain_name || owner.domain_id} · ${owner.id}` }));
  const userOptions = $derived(ownerOptions(ctrl.owners?.users ?? []));
  const projectOptions = $derived([{ value: '', label: t('credentials.none') }, ...ownerOptions(ctrl.owners?.projects ?? [])]);

  const modalTitle = $derived(ctrl.mode === 'issued' ? t('credentials.issued') : ctrl.mode === 'delete' ? t('credentials.deleteTitle') : ctrl.mode === 'edit' ? t('credentials.editTitle') : ctrl.mode === 'create' ? t('credentials.createTitle') : t('credentials.detailTitle'));
  const dialogAnchor = $derived(ctrl.mode === 'create' ? `${anchor}-form` : application && ctrl.mode === 'issued' ? `${anchor}-issued` : undefined);
  onMount(() => {
    const sync = () => {
      const state = get(auth);
      ctrl.setAuthority({ sessionId: state.sessionId ?? undefined, token: state.token ?? undefined, userId: state.userId ?? undefined, projectId: state.projectId ?? undefined, admin: state.isSystemAdmin, ready: get(authReady) && !get(projectSwitching) });
    };
    const subscriptions = [auth.subscribe(sync), authReady.subscribe(sync), projectSwitching.subscribe(sync)];
    return () => { for (const unsubscribe of subscriptions) unsubscribe(); ctrl.dispose(); };
  });
</script>

{#snippet owner(id: string | null, name: string | undefined, state: CredentialOwnerState | null | undefined)}
  {#if !id}{t('credentials.none')}
  {:else}
    {#if name}<span class="break-words" title={id}>{name}</span>{:else}<span class="break-all font-mono text-xs">{id}</span>{/if}
    {#if stateLabel(state)}<Pill tone="warning">{stateLabel(state)}</Pill>{/if}
  {/if}
{/snippet}
{#snippet expiry(value: string | null)}
  {@const state = credentialExpiry(value)}
  {#if value}<time datetime={value} title={value}>{expiryLabel(value)}</time>{/if}
  {#if state !== 'later'}<Pill tone={EXPIRY_TONES[state]}>{expiryStateLabel(state)}</Pill>{/if}
{/snippet}
{#snippet rowActions(item: Row)}
  <Button variant="ghost" size="sm" onclick={() => ctrl.open('detail', item)}>{t('credentials.details')}</Button>
  <Button variant="danger" size="sm" disabled={!ctrl.canManageCredential(item)} title={ctrl.canManageCredential(item) ? undefined : t('credentials.ownerUnverified')} onclick={() => ctrl.open('delete', item)} dataTour={item.id === ownId ? `${anchor}-delete` : undefined}>{t('actions.delete')}</Button>
{/snippet}
{#snippet placeholder()}
  <!-- Nothing here may say "none" before the whole list was read without a gap. -->
  {#if ctrl.loading}
    <LoadingState variant="surface" label={progressText || t('state.loading')} />
  {:else if ctrl.items.length && hasFilters}
    <p class="text-sm text-ink-2">{t('credentials.noMatches')}</p>
  {:else if ctrl.complete}
    <p class="text-sm text-ink-2">{t('credentials.empty')}</p>
  {:else}
    <p class="text-sm text-ink-2">{t('credentials.notConfirmed')}</p>
  {/if}
{/snippet}

<PageShell>
  <div data-tour={`${anchor}-scope`}>
    <PageHeader {title} breadcrumb={t('credentials.identity')} subtitle={t('credentials.allDomains')}>
      {#snippet actions()}
        {@render pageActions?.()}
        <Button variant="primary" disabled={!ctrl.canCreate} onclick={() => ctrl.open('create')} dataTour={`${anchor}-create-open`}>{t('actions.create')}</Button>
        <Button variant="secondary" disabled={!ctrl.allowed || ctrl.loading} onclick={ctrl.load}>{t('credentials.refresh')}</Button>
      {/snippet}
    </PageHeader>
    <Alert tone="info" class="mb-4">{t(application ? 'credentials.applicationNotice' : 'credentials.userNotice')}</Alert>
  </div>
  {#if $authReady && !$projectSwitching && !ctrl.allowed}
    <Alert>{dt('scope.denied')}</Alert>
  {:else if ctrl.allowed}
    {@render settings?.()}
    <ResourceToolbar label={t('credentials.filters')} class="mb-4">
      <TableControls view={tableView} id="credential-search" bind:search label={t('credentials.search')} class="lg:hidden" />
    </ResourceToolbar>
    {#if ctrl.loading && ctrl.progress && ctrl.progress.total > 0}
      <div class="mb-3 space-y-1 text-sm text-ink-2" role="status">
        <ProgressTrack value={(ctrl.progress.scanned / ctrl.progress.total) * 100} label={t('credentials.progressLabel')} valueText={progressText} active />
        <p>{progressText}</p>
      </div>
    {:else if ctrl.loading && ctrl.items.length}<LoadingState variant="inline" label={t('state.loading')} />{/if}
    {#if ctrl.error}
      <Alert class="mb-3">{ctrl.error}{#if ctrl.items.length} {t('credentials.staleList')}{/if} <Button variant="ghost" size="sm" disabled={ctrl.loading} onclick={ctrl.load}>{t('credentials.retry')}</Button></Alert>
    {/if}
    {#if ctrl.failures.length}
      <Alert tone="warning" class="mb-3">
        <p>{t('credentials.incomplete', { count: ctrl.failures.length })}</p>
        <ul class="mt-1 list-disc pl-5 break-words">
          {#each ctrl.failures.slice(0, SHOWN_FAILURES) as failure, index (index)}<li>{failureLabel(failure)}</li>{/each}
        </ul>
        {#if ctrl.failures.length > SHOWN_FAILURES}<p class="mt-1">{t('credentials.moreFailures', { count: ctrl.failures.length - SHOWN_FAILURES })}</p>{/if}
        <Button variant="ghost" size="sm" disabled={ctrl.loading} onclick={ctrl.load}>{t('credentials.retry')}</Button>
      </Alert>
    {/if}
    {#if managedTotal}<p class="mb-3 text-sm text-ink-2 break-words">{t('credentials.managed', { count: numbers.format(managedTotal), detail: managedDetail })}</p>{/if}
    <div data-tour={`${anchor}-list`}>
      <ResponsiveTable>
        {#snippet cards()}
          {#if shown.length === 0}{@render placeholder()}{/if}
          {#each shown as item (item.id)}
            <CompactResourceCard>
              <strong class="break-words text-sm">{rowLabel(item)}</strong>
              <dl class="space-y-1 text-xs">
                <div><dt class="text-ink-2">{t('credentials.userName')}</dt><dd>{@render owner(item.user_id, item.user_name, item.user_state)}{#if item.user_domain_name} · {item.user_domain_name}{/if}</dd></div>
                <div><dt class="text-ink-2">{t('credentials.projectName')}</dt><dd>{@render owner(item.project_id, item.project_name, item.project_state)}{#if item.project_domain_name} · {item.project_domain_name}{/if}</dd></div>
                {#if 'expires_at' in item}<div><dt class="text-ink-2">{t('credentials.expiry')}</dt><dd>{@render expiry(item.expires_at)}</dd></div>{/if}
              </dl>
              {#snippet actions()}{@render rowActions(item)}{/snippet}
              {#snippet details()}<dl class="space-y-2 text-xs"><div><dt class="text-ink-2">{t('credentials.id')}</dt><dd class="break-all font-mono">{item.id}</dd></div><div><dt class="text-ink-2">{t('credentials.user')}</dt><dd class="break-all font-mono">{item.user_id}</dd></div>{#if item.project_id}<div><dt class="text-ink-2">{t('credentials.project')}</dt><dd class="break-all font-mono">{item.project_id}</dd></div>{/if}</dl>{/snippet}
            </CompactResourceCard>
          {/each}
        {/snippet}
        <TableShell><table>
          <thead><tr>{#each columns as column (column.key)}<TableColumnHeader view={tableView} columnKey={column.key} />{/each}<th>{t('credentials.actions')}</th></tr></thead>
          <tbody>
            {#if shown.length === 0}<TablePlaceholderRow colspan={columns.length + 1}>{@render placeholder()}</TablePlaceholderRow>{/if}
            {#each shown as item (item.id)}<tr>
              <td class="break-words" title={item.id}>{rowLabel(item)}</td>
              <td>{@render owner(item.user_id, item.user_name, item.user_state)}</td>
              <td title={item.user_domain_id ?? undefined}>{item.user_domain_name || item.user_domain_id || t('credentials.none')}</td>
              <td>{@render owner(item.project_id, item.project_name, item.project_state)}</td>
              <td title={item.project_domain_id ?? undefined}>{item.project_domain_name || item.project_domain_id || t('credentials.none')}</td>
              {#if 'expires_at' in item}<td>{@render expiry(item.expires_at)}</td>{/if}
              <td><div class="flex gap-2">{@render rowActions(item)}</div></td>
            </tr>{/each}
          </tbody>
        </table></TableShell>
      </ResponsiveTable>
      {#if filtered.length}
        <Pagination page={currentPage} {totalPages} hasPrev={currentPage > 1} hasNext={currentPage < totalPages} onPrev={() => currentPage -= 1} onNext={() => currentPage += 1} total={filtered.length} pageSize={PAGE_SIZE} note={ctrl.complete ? null : t('credentials.partialNote')} />
      {/if}
    </div>
  {/if}
</PageShell>

<Modal open={ctrl.mode !== null} labelledBy={modalTitleId} onClose={ctrl.close} dismissible={!ctrl.busy && ctrl.mode !== 'issued'}>
  <Card surface="modal" padding="lg" class="w-[28rem] max-w-full">
  <div data-tour={dialogAnchor}>
  <h2 id={modalTitleId} class="text-lg font-semibold text-ink-0 mb-5">{modalTitle}</h2>
  <div class="space-y-4">
    {#if ctrl.busy}<LoadingState variant="inline" label={t('state.loading')} />{/if}
    {#if ctrl.modalError}<Alert>{ctrl.modalError}</Alert>{/if}
    {#if ctrl.mode === 'issued' && ctrl.issued}
      <Alert tone="warning">{t('credentials.onceOnly')}</Alert>
      <Field label={t('credentials.id')}><p class="font-mono break-all">{ctrl.issued.id}</p></Field>
      <Field label={t('credentials.secret')}><p class="font-mono break-all select-all">{ctrl.issued.secret}</p></Field>
    {:else if ctrl.mode === 'delete' && ctrl.detail}
      <Alert tone="warning">{t('credentials.deleteWarning', { id: ctrl.detail.id })}</Alert>
      <dl class="space-y-2 text-sm">
        <div><dt class="text-ink-2">{t(application ? 'form.name' : 'credentials.type')}</dt><dd class="break-words">{rowTitle(ctrl.detail)}</dd></div>
        <div><dt class="text-ink-2">{t('credentials.userName')}</dt><dd>{@render owner(ctrl.detail.user_id, ctrl.detail.user_name, ctrl.detail.user_state)}{#if ctrl.detail.user_domain_name} · {ctrl.detail.user_domain_name}{/if}</dd></div>
        <div><dt class="text-ink-2">{t('credentials.projectName')}</dt><dd>{@render owner(ctrl.detail.project_id, ctrl.detail.project_name, ctrl.detail.project_state)}{#if ctrl.detail.project_domain_name} · {ctrl.detail.project_domain_name}{/if}</dd></div>
      </dl>
    {:else if ctrl.mode === 'create' || ctrl.mode === 'edit'}
      {#if application}
        <Alert tone="info">{t('credentials.ownOnly')}</Alert>
        {#if ctrl.context}<p class="text-sm text-ink-2 break-all">{t('credentials.creationScope', { user: ownerLabel(ctrl.context.user_id, ctrl.context.user_name, ctrl.context.domain_name), project: ownerLabel(ctrl.context.project_id, ctrl.context.project_name, ctrl.context.project_domain_name) })}</p>{/if}
        <Field label={t('form.name')}><TextInput bind:value={ctrl.draft.name} ariaLabel={t('form.name')} disabled={ctrl.busy} /></Field>
        <Field label={t('form.description')}><TextareaInput bind:value={ctrl.draft.description} ariaLabel={t('form.description')} disabled={ctrl.busy} /></Field>
        <Field label={t('credentials.expiry')} help={t('credentials.optionalExpiry')}><input type="datetime-local" bind:value={ctrl.draft.expires_at} aria-label={t('credentials.expiry')} disabled={ctrl.busy} class="w-full rounded-md border border-line-2 bg-surface-sunken px-3 py-2 text-sm text-ink-0" /></Field>
        <fieldset class="space-y-2" data-tour={ctrl.context ? 'admin-app-credentials-roles' : undefined}><legend class="text-sm text-ink-1 mb-2">{t('credentials.roles')}</legend>
          {#each ctrl.context?.roles ?? [] as role (role.id)}<label class="flex items-center gap-2 text-sm min-h-11"><input type="checkbox" value={role.id} bind:group={ctrl.draft.role_ids} disabled={ctrl.busy} />{role.name || role.id}{#if role.implies?.length}<span class="text-ink-2">{t('credentials.implies', { roles: role.implies.map(id => ctrl.context?.roles.find(item => item.id === id)?.name || id).join(', ') })}</span>{/if}</label>{/each}
        </fieldset>
      {:else}
        <div data-tour="admin-user-credentials-fields" class="space-y-4">
          {#if ctrl.owners?.failures.length}<Alert tone="warning">{t('credentials.ownersIncomplete')}</Alert>{/if}
          <Field for={`${componentId}-user`} label={t('credentials.userName')}><SearchSelect id={`${componentId}-user`} value={ctrl.draft.user_id} options={userOptions} disabled={ctrl.busy || !ctrl.owners} placeholder={t('credentials.chooseOwner')} ariaLabel={t('credentials.userName')} onchange={value => ctrl.draft.user_id = value} /></Field>
          <Field for={`${componentId}-project`} label={t('credentials.projectName')} help={t('credentials.projectHelp')}><SearchSelect id={`${componentId}-project`} value={ctrl.draft.project_id} options={projectOptions} disabled={ctrl.busy || !ctrl.owners} ariaLabel={t('credentials.projectName')} onchange={value => ctrl.draft.project_id = value} /></Field>
          <Field label={t('credentials.type')} help={t('credentials.typeHelp')}><TextInput bind:value={ctrl.draft.type} ariaLabel={t('credentials.type')} disabled={ctrl.busy} /></Field>
          <Field label={t('credentials.blob')} help={t('credentials.blobHelp')}><TextareaInput rows={8} bind:value={ctrl.draft.blob} ariaLabel={t('credentials.blob')} disabled={ctrl.busy} /></Field>
        </div>
      {/if}
    {:else if ctrl.mode === 'detail' && ctrl.detail}
      <dl class="space-y-3 text-sm break-words">
        <div><dt class="text-ink-2">{t('credentials.id')}</dt><dd class="font-mono break-all">{ctrl.detail.id}</dd></div>
        <div><dt class="text-ink-2">{t('credentials.userName')}</dt><dd>{@render owner(ctrl.detail.user_id, ctrl.detail.user_name, ctrl.detail.user_state)}{#if ctrl.detail.user_domain_name} · {ctrl.detail.user_domain_name}{/if}</dd>{#if ctrl.detail.user_name}<dd class="font-mono text-xs break-all text-ink-2">{ctrl.detail.user_id}</dd>{/if}</div>
        <div><dt class="text-ink-2">{t('credentials.projectName')}</dt><dd>{@render owner(ctrl.detail.project_id, ctrl.detail.project_name, ctrl.detail.project_state)}{#if ctrl.detail.project_domain_name} · {ctrl.detail.project_domain_name}{/if}</dd>{#if ctrl.detail.project_name}<dd class="font-mono text-xs break-all text-ink-2">{ctrl.detail.project_id}</dd>{/if}</div>
        {#if 'roles' in ctrl.detail}
          <div><dt class="text-ink-2">{t('form.name')}</dt><dd>{ctrl.detail.name}</dd></div>
          <div><dt class="text-ink-2">{t('form.description')}</dt><dd>{ctrl.detail.description}</dd></div>
          <div><dt class="text-ink-2">{t('credentials.roles')}</dt><dd>{ctrl.detail.roles.map(role => role.name || role.id).join(', ')}</dd></div>
          <div><dt class="text-ink-2">{t('credentials.expiry')}</dt><dd>{@render expiry(ctrl.detail.expires_at)}</dd></div>
          <div><dt class="text-ink-2">{t('credentials.restricted')}</dt><dd>{ctrl.detail.unrestricted ? t('credentials.no') : t('credentials.yes')}</dd></div>
        {:else}
          <div><dt class="text-ink-2">{t('credentials.type')}</dt><dd class="break-words">{rowLabel(ctrl.detail)}</dd></div>
          {#if ctrl.detail.blob !== undefined}<Alert tone="warning">{t('credentials.sensitive')}</Alert><pre class="whitespace-pre-wrap break-all font-mono">{ctrl.detail.blob}</pre>{/if}
        {/if}
      </dl>
    {/if}
  </div>
  <div class="flex flex-wrap justify-end gap-3 mt-6">
    <Button variant="secondary" onclick={ctrl.close} dataTour={application && ctrl.mode === 'issued' ? 'admin-app-credentials-close' : undefined}>{t('credentials.close')}</Button>
    {#if ctrl.mode === 'create' || ctrl.mode === 'edit' || ctrl.mode === 'delete'}
      <Button variant={ctrl.mode === 'delete' ? 'danger' : 'primary'} disabled={ctrl.busy || (ctrl.mode === 'create' ? !ctrl.canCreate || (application ? !ctrl.context : !ctrl.owners) : !ctrl.detail || !ctrl.canManageCredential(ctrl.detail))} onclick={ctrl.submit} dataTour={ctrl.mode === 'delete' ? `${anchor}-delete-confirm` : ctrl.mode === 'create' ? `${anchor}-submit` : undefined}>{ctrl.mode === 'delete' ? t('actions.delete') : t('actions.save')}</Button>
    {:else if ctrl.mode === 'detail' && !application}
      <Button variant="secondary" disabled={ctrl.busy || !ctrl.detail || !ctrl.canManageCredential(ctrl.detail)} onclick={() => ctrl.reveal()}>{t('credentials.reveal')}</Button>
      <Button variant="primary" disabled={ctrl.busy || !ctrl.detail || !ctrl.canManageCredential(ctrl.detail)} onclick={() => ctrl.reveal(true)}>{t('credentials.editSensitive')}</Button>
    {/if}
  </div>
  </div>
  </Card>
</Modal>

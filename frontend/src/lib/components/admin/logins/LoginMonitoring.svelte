<script lang="ts">
	import { createObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import { t as tc } from '$lib/i18n/ns/common';
  import { onMount } from 'svelte';
  import { get } from 'svelte/store';
  import { auth, authReady, projectSwitching } from '$lib/stores/auth';
  import { createLoginMonitoringController } from '$lib/stores/loginMonitoringController.svelte';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import PageHeader from '$lib/components/ui/PageHeader.svelte';
  import Card from '$lib/components/ui/Card.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
  import { compileRegexSearch, matchesRegexSearch } from '$lib/utils/regexSearch';
  import SelectInput from '$lib/components/ui/SelectInput.svelte';
  import TableShell from '$lib/components/ui/TableShell.svelte';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import LoginCharts from './LoginCharts.svelte';
  import { t } from '$lib/i18n/ns/login-monitoring';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import type { LoginWindow } from '$lib/types/loginMonitoring';
  const ctrl = createLoginMonitoringController();
  let search = $state('');
  const compiledSearch = $derived(compileRegexSearch(search));
  const filtered = $derived(ctrl.users.filter(user => matchesRegexSearch(compiledSearch, [user.name, user.id])));
  const date = (value: string | null) => value ? new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(value)) : t('unknown');
  const number = (value: number | null) => value === null ? t('unknown') : new Intl.NumberFormat(intlLocale()).format(value);
  function errorMessage(code: string) {
    if (code === 'login_monitoring_native_denied') return t('nativeDenied');
    if (code === 'login_monitoring_admin_denied') return t('adminDenied');
    if (code === 'login_monitoring_directory_unavailable') return t('directoryUnavailable');
    if (code === 'login_monitoring_user_not_found') return t('notFound');
    return t('unavailable');
  }
  onMount(() => {
    const sync = () => {
      const state = get(auth);
      ctrl.setAuthority({ token: state.token ?? undefined, userId: state.userId ?? undefined, projectId: state.projectId ?? undefined, admin: state.isSystemAdmin, ready: get(authReady) && !get(projectSwitching) });
    };
    const subscriptions = [auth.subscribe(sync), authReady.subscribe(sync), projectSwitching.subscribe(sync)];
    return () => { subscriptions.forEach(unsubscribe => unsubscribe()); ctrl.dispose(); };
  });

	const observationView0 = createObservationView(() => (ctrl.data?.history.events ?? []), () => ([{ key: 'time', label: t('timestamp'), value: row => row.at }, { key: 'action', label: t('action'), value: row => `${row.resource_type} ${row.action}` }, { key: 'status', label: t('status'), value: row => row.status }, { key: 'project', label: t('project'), value: row => row.project_id }, { key: 'method', label: t('method'), value: row => row.auth_method }]));
</script>

{#snippet loadFailure(error: string)}
  <Alert>{errorMessage(error)}<Button variant="ghost" onclick={ctrl.load}>{t('retry')}</Button></Alert>
{/snippet}

{#snippet historyPlaceholder()}
  {#if ctrl.loading && !ctrl.data?.history.events?.length}
    <LoadingState variant="surface" label={t('loading')} />
  {:else}
    {#if ctrl.error}{@render loadFailure(ctrl.error)}{/if}
    {#if ctrl.data?.history.state === 'unavailable'}<Alert class="mb-4">{t('historyUnavailable')}</Alert>{/if}
    {#if ctrl.data?.history.state === 'partial'}<Alert tone="warning" class="mb-4">{t('historyPartial')}</Alert>{/if}
    {#if ctrl.data?.history.events?.length}
      <p class="px-4 py-3 text-sm text-ink-2" role="status">{tc('table.noMatches')}</p>
    {:else if ctrl.data?.history.events?.length === 0}
      <p class="px-4 py-3 text-sm text-ink-2">{t('emptyEvents')}</p>
    {/if}
  {/if}
{/snippet}

<PageShell>
  <PageHeader title={t('title')} breadcrumb={t('breadcrumb')}>
    {#snippet actions()}<Button variant="secondary" disabled={!ctrl.allowed || ctrl.loading || !ctrl.selectedUser} onclick={ctrl.load}>{t('refresh')}</Button>{/snippet}
  </PageHeader>
  <Alert tone="info" class="mb-4">{t('notice')}</Alert>
  {#if $authReady && !$projectSwitching && !$auth.isSystemAdmin}<Alert class="mb-4">{t('adminDenied')}</Alert>{/if}
  <Card surface="base" class="mb-4">
    <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
      <div><RegexSearch id="login-user-search" bind:value={search} label={t('search')} /><p class="mt-1 text-xs text-ink-2">{t('searchNotice')}</p></div>
      <Field label={t('user')}><SelectInput value={ctrl.selectedUser} ariaLabel={t('user')} disabled={!ctrl.allowed} onchange={event => ctrl.selectUser((event.currentTarget as HTMLSelectElement).value)}>
        <option value="">{t('select')}</option>{#each filtered as user (user.id)}<option value={user.id}>{user.name} · {user.id}</option>{/each}
      </SelectInput></Field>
      <Field label={t('range')}><SelectInput value={ctrl.window} ariaLabel={t('range')} onchange={event => ctrl.selectWindow((event.currentTarget as HTMLSelectElement).value as LoginWindow)}>
        <option value="24h">{t('range24h')}</option><option value="7d">{t('range7d')}</option><option value="30d">{t('range30d')}</option>
      </SelectInput></Field>
    </div>
    <div class="mt-3 flex flex-wrap items-center gap-3">
      <Button variant="ghost" disabled={!ctrl.allowed || ctrl.directoryLoading} onclick={() => ctrl.loadUsers()}>{t('refresh')}</Button>
      {#if ctrl.nextMarker}<Button variant="secondary" disabled={ctrl.directoryLoading} onclick={() => ctrl.loadUsers(true)}>{t('more')}</Button>{/if}
      {#if ctrl.directoryLoading}<LoadingState variant="inline" label={t('directoryLoading')} />{/if}
      {#if search && !filtered.length && !ctrl.directoryLoading}<p class="text-sm text-ink-2">{t('noMatches')}</p>{/if}
    </div>
    {#if ctrl.directoryError}<Alert class="mt-3">{errorMessage(ctrl.directoryError)}<Button variant="ghost" onclick={() => ctrl.loadUsers(!!ctrl.nextMarker)}>{t('retry')}</Button></Alert>{/if}
  </Card>
  {#if ctrl.loading && ctrl.data?.history.events?.length}<LoadingState variant="inline" label={t('loading')} />{/if}
  {#if ctrl.error && (!ctrl.allowed || !ctrl.selectedUser || observationView0.view.rows.length)}{@render loadFailure(ctrl.error)}{/if}
  {#if ctrl.allowed && ctrl.data}
    {@const data = ctrl.data}
    <p class="text-sm font-medium break-all">{data.user.name} · {data.user.id}</p>
    <p class="text-xs text-ink-2 mb-4">{t('snapshot', { at: date(data.as_of) })}</p>
    <Alert tone="warning" class="mb-4">{t('failuresNotice')}</Alert>
    {#if observationView0.view.rows.length}
      {#if data.history.state === 'unavailable'}<Alert class="mb-4">{t('historyUnavailable')}</Alert>{/if}
      {#if data.history.state === 'partial'}<Alert tone="warning" class="mb-4">{t('historyPartial')}</Alert>{/if}
    {/if}
    <dl class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
      {#each [{ label: t('successes'), value: data.history.login_successes }, { label: t('failures'), value: data.history.failure_history === 'not_collected' && data.history.recorded_login_failures === 0 ? null : data.history.recorded_login_failures }, { label: t('validSessions'), value: data.sessions.valid_count }, { label: t('observed'), value: data.sessions.observed_recent_count }] as stat}
        <Card surface="base"><dt class="text-xs text-ink-2">{stat.label}</dt><dd class="text-xl font-semibold tabular-nums mt-2">{number(stat.value)}</dd></Card>
      {/each}
    </dl>
    {#if data.history.timeline && data.history.hour_distribution}<LoginCharts timeline={data.history.timeline} hours={data.history.hour_distribution} />{/if}
    <section class="mt-6 space-y-3" aria-label={t('validSessions')}>
      <h2 class="text-sm font-semibold">{t('validSessions')}</h2>
      <p class="text-sm text-ink-2">{t('sessionsNotice')}</p>
      <Alert tone="info">{t('observationNotice')}</Alert>
      {#if data.sessions.state === 'unavailable'}<Alert>{t('sessionsUnavailable')}</Alert>
      {:else if data.sessions.state === 'unknown'}<Alert tone="warning">{t('sessionsUnknown')}</Alert>
      {:else if data.sessions.state === 'partial'}<Alert tone="warning">{t('sessionsPartial')}</Alert>{/if}
      {#if data.sessions.state === 'ready' && data.sessions.items?.length === 0}<p class="text-sm text-ink-2">{t('emptySessions')}</p>{/if}
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {#each data.sessions.items ?? [] as session}
          <Card surface="base"><dl class="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm break-words">
            <div><dt class="text-xs text-ink-2">{t('started')}</dt><dd class="tabular-nums">{date(session.started_at)}</dd></div>
            <div><dt class="text-xs text-ink-2">{t('lastSeen')}</dt><dd class="tabular-nums">{date(session.last_seen)}</dd><dd class="text-xs text-ink-2">{session.observed_recently ? t('recently') : t('notRecently')}</dd></div>
            <div><dt class="text-xs text-ink-2">{t('expiry')}</dt><dd class="tabular-nums">{date(session.expires_at)}</dd></div>
            <div><dt class="text-xs text-ink-2">{t('refreshExpiry')}</dt><dd class="tabular-nums">{date(session.refresh_expires_at)}</dd></div>
            <div><dt class="text-xs text-ink-2">{t('project')}</dt><dd class="font-mono break-all">{session.project_id || t('unknown')}</dd></div>
            <div><dt class="text-xs text-ink-2">{t('device')}</dt><dd>{session.device_type && session.device_type !== 'unknown' ? session.device_type : t('unknown')} · {session.os || t('unknown')}</dd></div>
            <div><dt class="text-xs text-ink-2">{t('method')}</dt><dd>{session.auth_method === 'password' ? t('password') : session.auth_method === 'federated' ? t('federated') : t('unknown')}</dd></div>
          </dl></Card>
        {/each}
      </div>
    </section>
  {/if}
  {#if ctrl.allowed && (ctrl.data || (ctrl.selectedUser && (ctrl.loading || ctrl.error)))}
    <section class="mt-6 space-y-3" aria-label={t('recent')}>
      <h2 class="text-sm font-semibold">{t('recent')}</h2><p class="text-sm text-ink-2">{t('recentNotice')}</p>
        <ObservationTable model={observationView0} loaded renderNoMatches={false}>
{#snippet children(tableView)}
<ResponsiveTable>
        {#snippet cards()}
          {#each tableView.rows as event}
            <CompactResourceCard>
              <p class="font-medium">{event.resource_type} · {event.action}</p>
              <time datetime={event.at}>{date(event.at)}</time>
              <p>{t('status')}: {event.status === 'success' ? t('success') : event.status === 'failed' ? t('failed') : event.status === 'started' ? t('startedStatus') : event.status}</p>
              {#snippet details()}<dl class="space-y-2"><div><dt>{t('project')}</dt><dd class="font-mono break-all">{event.project_id}</dd></div><div><dt>{t('method')}</dt><dd>{event.auth_method === 'password' ? t('password') : event.auth_method === 'federated' ? t('federated') : t('unknown')}</dd></div></dl>{/snippet}
            </CompactResourceCard>
          {:else}
            {@render historyPlaceholder()}
          {/each}
        {/snippet}
        <TableShell><table><thead><tr><TableColumnHeader view={tableView} columnKey="time" /><TableColumnHeader view={tableView} columnKey="action" /><TableColumnHeader view={tableView} columnKey="status" /><TableColumnHeader view={tableView} columnKey="project" /><TableColumnHeader view={tableView} columnKey="method" /></tr></thead><tbody>
        {#each tableView.rows as event}<tr><td class="tabular-nums">{date(event.at)}</td><td>{event.resource_type} · {event.action}</td><td>{event.status === 'success' ? t('success') : event.status === 'failed' ? t('failed') : event.status === 'started' ? t('startedStatus') : event.status}</td><td class="font-mono">{event.project_id}</td><td>{event.auth_method === 'password' ? t('password') : event.auth_method === 'federated' ? t('federated') : t('unknown')}</td></tr>{/each}
        {#if !tableView.rows.length}<TablePlaceholderRow colspan={5}>{@render historyPlaceholder()}</TablePlaceholderRow>{/if}
      </tbody></table></TableShell></ResponsiveTable>
{/snippet}
</ObservationTable>
    </section>
  {/if}
</PageShell>

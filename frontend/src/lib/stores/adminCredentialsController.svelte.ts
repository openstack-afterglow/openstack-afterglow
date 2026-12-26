import { credentialRequest } from '$lib/api/adminCredentials';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/admin-identity';
import { t as dt } from '$lib/i18n/ns/domain-admin';
import { isRetiredRole } from '$lib/utils/roleCatalog';
import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState, type ExperienceContext } from '$lib/utils/experience';
import type {
  ApplicationCredential, ApplicationCredentialIssued, ApplicationCredentialInput,
  UserCredential, UserCredentialDetail, UserCredentialInput, CredentialAuthority,
  CredentialCreationContext, CredentialFailure, CredentialOwner, CredentialOwners, CredentialPage,
} from '$lib/types/adminCredential';

type Row = ApplicationCredential | UserCredential;
const AUTHORITY_KEYS = ['sessionId', 'token', 'userId', 'projectId', 'admin', 'ready'] as const;
const scopeDenied = () => new ApiError(403, 'credential_scope_denied', 'credential_scope_denied');

/** The exact owner of a row. A missing domain claims that the owner was deleted; the server checks it. */
function ownerQuery(row: CredentialOwner): string {
  const params = new URLSearchParams({ user_id: row.user_id });
  if (row.user_domain_id) params.set('user_domain_id', row.user_domain_id);
  if (row.project_id) params.set('project_id', row.project_id);
  if (row.project_id && row.project_domain_id) params.set('project_domain_id', row.project_domain_id);
  return params.toString();
}

/** Every credential of every domain. The rows arrive in batches and stay marked incomplete until the last one. */
export function createAdminCredentialsController(kind: 'application' | 'user') {
  let authority = $state<CredentialAuthority>({ admin: false, ready: false });
  let deniedToken: string | undefined;
  let epoch = 0, listTicket = 0, modalTicket = 0;
  let disposed = $state(false);
  let items = $state.raw<Row[]>([]);
  let failures = $state.raw<CredentialFailure[]>([]);
  let managed = $state.raw<Record<string, number>>({});
  let progress = $state.raw<{ scanned: number; total: number } | null>(null);
  let loaded = $state(false), loading = $state(false), error = $state('');
  let busy = $state(false), modalError = $state('');
  let mode = $state<'create' | 'detail' | 'edit' | 'delete' | 'issued' | null>(null);
  let detail = $state<ApplicationCredential | UserCredentialDetail | null>(null);
  let issued = $state<ApplicationCredentialIssued | null>(null);
  let created = $state<UserCredential | null>(null);
  let context = $state<CredentialCreationContext | null>(null);
  let owners = $state.raw<CredentialOwners | null>(null);
  let draft = $state({ name: '', description: '', role_ids: [] as string[], expires_at: '', user_id: '', project_id: '', type: '', blob: '' });
  const base = `/api/v1/admin/${kind}-credentials/all`;
  const allowed = () => !disposed && authority.admin && authority.ready && !!authority.token && !!authority.userId && !!authority.projectId;
  const capture = () => { const e = epoch, a = { ...authority }; return { a, owns: () => allowed() && e === epoch }; };
  // An owner that could not be checked cannot be named exactly, so the server would refuse the change.
  const canManageCredential = (item: Row) => allowed() && item.user_state !== 'unknown' && item.project_state !== 'unknown';
  const itemPath = (item: Row, extra = '') => `${base}/${encodeURIComponent(item.id)}?${ownerQuery(item)}${extra}`;
  function assertSame(result: Row, item: Row) {
    if (result.id !== item.id || result.user_id !== item.user_id || result.project_id !== item.project_id) throw scopeDenied();
  }
  const failure = (e: unknown) => {
    const code = e instanceof ApiError ? e.code : undefined;
    if (code === 'credential_native_denied') return t('credentials.denied');
    if (code === 'credential_admin_denied') {
      deniedToken = authority.token;
      setAuthority({ ...authority, admin: false });
      return t('credentials.denied');
    }
    if (code === 'credential_scope_denied') return t('credentials.scopeDenied');
    if (code === 'credential_project_required') return t('credentials.projectRequired');
    if (code === 'credential_managed') return t('credentials.managedDenied');
    if (code === 'credential_not_found') return t('credentials.notFound');
    if (code === 'credential_conflict') return t('credentials.conflict');
    if (code === 'credential_invalid_input' || code === 'credential_native_invalid') return t('credentials.invalid');
    if (code === 'credential_rollback_failed') return dt('credentials.rollbackFailed');
    return t('credentials.unavailable');
  };

  function close() {
    ++modalTicket;
    mode = null; detail = null; issued = null; context = null; owners = null; busy = false; modalError = '';
    draft = { name: '', description: '', role_ids: [], expires_at: '', user_id: '', project_id: '', type: '', blob: '' };
  }
  function clearList() {
    ++listTicket;
    items = []; failures = []; managed = {}; progress = null; loaded = false; loading = false; error = '';
  }
  function setAuthority(next: CredentialAuthority) {
    if (next.token && next.token === deniedToken) next = { ...next, admin: false };
    if (AUTHORITY_KEYS.every(key => next[key] === authority[key])) return;
    const ownerChanged = AUTHORITY_KEYS.some(key => key !== 'token' && next[key] !== authority[key]);
    authority = { ...next };
    // Fence old requests and secret-bearing dialogs. A renewed bearer of the same owner keeps settled rows.
    ++epoch; close();
    if (ownerChanged) { clearList(); created = null; }
    if (allowed() && (ownerChanged || loading || !loaded)) void loadAttempt();
  }
  function load() {
    return loadAttempt(beginExperienceAction('admin', 'refresh', 'resource.list'), true);
  }
  async function loadAttempt(parentExperience?: ExperienceContext, refresh = false) {
    if (!allowed()) return;
    const { a, owns } = capture(), ticket = ++listTicket;
    const experience = parentExperience ?? beginExperienceLoad('admin', 'resource.list');
    const current = () => owns() && ticket === listTicket;
    loading = true; error = ''; progress = null;
    experienceState(experience, 'loading');
    // A first visit shows each batch as it arrives; a reload keeps the old rows until the new list is whole.
    const keep = loaded, rows = new Map<string, Row>(), missing: CredentialFailure[] = [], counts: Record<string, number> = {};
    const publish = () => { items = [...rows.values()]; failures = [...missing]; managed = { ...counts }; };
    if (!keep) publish();
    try {
      let after: string | null = null;
      do {
        const query = new URLSearchParams();
        if (after) query.set('after', after);
        if (refresh) query.set('refresh', 'true');
        const page: CredentialPage<Row> = await credentialRequest(`${base}${query.size ? `?${query}` : ''}`, a, 'GET', undefined, experience);
        if (!current()) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
        for (const item of page.items) rows.set(item.id, item);
        missing.push(...page.failures);
        for (const [type, count] of Object.entries(page.managed)) counts[type] = (counts[type] ?? 0) + count;
        progress = page.total === undefined ? null : { scanned: page.scanned ?? 0, total: page.total };
        // The cursor is a user ID in ascending order; anything else would repeat or skip users.
        if (page.next && after && page.next <= after) throw new Error('Inventory pagination stalled');
        after = page.next;
        if (!keep) publish();
      } while (after);
      publish(); loaded = true;
      experienceState(experience, items.length ? 'ready' : 'empty');
      void experienceApplied(experience, {}, current);
    } catch (e) {
      if (!current()) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
      const message = failure(e);
      // A denial may have revoked this authority and cleared the list; do not write over that.
      if (allowed()) error = message;
      experienceState(experience, 'error'); void experienceApplied(experience, {}, current);
    }
    finally { if (owns() && ticket === listTicket) loading = false; }
  }
  async function open(next: 'create' | 'detail' | 'delete', item?: Row) {
    if (!allowed() || (next !== 'create' && !item) || (next === 'delete' && item && !canManageCredential(item))) return;
    close(); mode = next; detail = item ?? null;
    if (kind === 'user' && next === 'create') created = null;
    if (next === 'delete') return;
    const { a, owns } = capture(), ticket = modalTicket;
    const experience = beginExperienceAction('admin', next === 'detail' ? 'inspect' : 'open', 'resource.detail');
    const current = () => owns() && ticket === modalTicket;
    busy = true;
    experienceState(experience, 'loading');
    try {
      if (next === 'detail') {
        // The row already carries the names; the answer replaces everything else.
        const result = await credentialRequest<Row>(itemPath(item!), a, 'GET', undefined, experience);
        if (!current()) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
        assertSame(result, item!);
        detail = { ...item!, ...result } as Row;
      } else if (kind === 'application') {
        const result = await credentialRequest<CredentialCreationContext>(`${base}/context`, a, 'GET', undefined, experience);
        if (!current()) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
        if (result.user_id !== a.userId || result.project_id !== a.projectId) throw scopeDenied();
        context = { ...result, roles: result.roles.filter(role => !isRetiredRole(role)) };
      } else {
        const result = await credentialRequest<CredentialOwners>(`${base}/owners`, a, 'GET', undefined, experience);
        if (!current()) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
        owners = result;
      }
      experienceState(experience, 'ready');
      void experienceApplied(experience, {}, current);
    } catch (e) {
      if (current()) { modalError = failure(e); experienceState(experience, 'error'); void experienceApplied(experience, {}, current); }
      else experienceDiscarded(experience, disposed ? 'unmounted' : 'stale');
    }
    finally { if (owns() && ticket === modalTicket) busy = false; }
  }
  async function reveal(edit = false) {
    if (!allowed() || kind !== 'user' || !detail || busy || !canManageCredential(detail)) return;
    const { a, owns } = capture(), ticket = ++modalTicket, item = detail as UserCredential;
    const experience = beginExperienceAction('admin', 'inspect', 'resource.detail');
    const current = () => owns() && ticket === modalTicket;
    busy = true; modalError = '';
    experienceState(experience, 'loading');
    try {
      // The form can move the credential to another owner, so it needs the same choices as creation.
      const [result, choices] = await Promise.all([
        credentialRequest<UserCredentialDetail>(itemPath(item, '&sensitive=true'), a, 'GET', undefined, experience),
        edit ? credentialRequest<CredentialOwners>(`${base}/owners`, a, 'GET', undefined, experience) : null,
      ]);
      if (!current()) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
      assertSame(result, item);
      detail = { ...item, ...result };
      if (edit) {
        owners = choices; mode = 'edit'; draft.user_id = result.user_id; draft.project_id = result.project_id ?? ''; draft.type = result.type; draft.blob = result.blob ?? '';
      }
      // Only lifecycle metadata is collected: credential detail and issued material never enter replay.
      experienceState(experience, 'ready');
      void experienceApplied(experience, {}, current);
    } catch (e) {
      if (current()) { modalError = failure(e); experienceState(experience, 'error'); void experienceApplied(experience, {}, current); }
      else experienceDiscarded(experience, disposed ? 'unmounted' : 'stale');
    }
    finally { if (owns() && ticket === modalTicket) busy = false; }
  }
  /** Names for a row that this page just created, taken from what the server offered for the choice. */
  function named(result: Row, source: CredentialCreationContext | CredentialOwners | null): Row {
    if (source && 'roles' in source) return {
      ...result,
      user_name: source.user_name, user_domain_id: source.domain_id, user_domain_name: source.domain_name, user_state: 'ok',
      project_name: source.project_name, project_domain_id: source.project_domain_id, project_domain_name: source.project_domain_name, project_state: 'ok',
    };
    const user = source?.users.find(row => row.id === result.user_id), project = source?.projects.find(row => row.id === result.project_id);
    return {
      ...result,
      user_name: user?.name, user_domain_name: user?.domain_name, user_state: 'ok',
      project_name: project?.name, project_domain_name: project?.domain_name, project_state: result.project_id ? 'ok' : null,
    };
  }
  async function submit() {
    // Any create attempt invalidates the previous tutorial anchor; it is set again only from this attempt's verified result.
    if (kind === 'user' && mode === 'create') created = null;
    if (!allowed() || busy || (mode !== 'create' && mode !== 'edit' && mode !== 'delete')) return;
    if (kind === 'application' && mode === 'edit') return;
    if (mode !== 'create' && (!detail || !canManageCredential(detail))) return;
    const { a, owns } = capture(), ticket = modalTicket, action = mode, item = detail;
    if (kind === 'application' && action === 'create' && (!context || !draft.role_ids.length || draft.role_ids.some(id => !context!.roles.some(role => role.id === id)))) { modalError = t('credentials.chooseRoles'); return; }
    if (kind === 'user' && action === 'create' && !draft.user_id) { modalError = t('credentials.chooseOwner'); return; }
    busy = true; modalError = '';
    const experience = beginExperienceAction('admin', action === 'edit' ? 'update' : action, 'resource.detail');
    experienceState(experience, 'loading');
    try {
      let result: ApplicationCredentialIssued | UserCredential | undefined;
      if (action === 'delete') await credentialRequest(itemPath(item!), a, 'DELETE', undefined, experience);
      else {
        const body: ApplicationCredentialInput | UserCredentialInput = kind === 'application'
          ? { name: draft.name, description: draft.description, role_ids: draft.role_ids, ...(draft.expires_at ? { expires_at: new Date(draft.expires_at).toISOString() } : {}) }
          : { user_id: draft.user_id, project_id: draft.project_id || null, type: draft.type, blob: draft.blob };
        result = await credentialRequest(action === 'edit' ? itemPath(item!) : base, a, action === 'edit' ? 'PATCH' : 'POST', body, experience);
      }
      if (!owns() || ticket !== modalTicket) { experienceDiscarded(experience, disposed ? 'unmounted' : 'stale'); return; }
      if (result) {
        const userId = kind === 'application' ? a.userId : draft.user_id;
        // An empty project on edit keeps the project that the credential has.
        const projectId = kind === 'application' ? a.projectId : draft.project_id || (action === 'edit' ? item!.project_id : null);
        if (result.user_id !== userId || result.project_id !== projectId || (action === 'edit' && result.id !== item!.id)) throw scopeDenied();
      }
      const source = context ?? owners;
      close();
      if (kind === 'application' && action === 'create') { issued = result as ApplicationCredentialIssued; mode = 'issued'; }
      if (kind === 'user' && action === 'create') created = result as UserCredential;
      else if (kind === 'user' && action === 'delete' && created?.id === item!.id) created = null;
      // Show the verified change at once. The whole list is long for application credentials, so it is not read again.
      if (action === 'delete') items = items.filter(row => row.id !== item!.id);
      else if (action === 'create' && result) {
        const row = { ...result } as Row & { secret?: string };
        delete row.secret;
        items = [named(row, source), ...items.filter(existing => existing.id !== row.id)];
      }
      const settledTicket = modalTicket;
      experienceState(experience, 'ready');
      void experienceApplied(experience, {}, () => owns() && settledTicket === modalTicket);
      // A list that was still loading was read before this change; start it again.
      if (kind === 'user' || loading) void loadAttempt(experience);
    } catch (e) {
      if (owns() && ticket === modalTicket) {
        modalError = failure(e);
        experienceState(experience, 'error');
        void experienceApplied(experience, {}, () => owns() && ticket === modalTicket);
        if (e instanceof ApiError && e.code === 'credential_rollback_failed') void loadAttempt(experience);
      } else experienceDiscarded(experience, disposed ? 'unmounted' : 'stale');
    }
    finally { if (owns() && ticket === modalTicket) busy = false; }
  }
  function dispose() { disposed = true; ++epoch; close(); clearList(); created = null; }
  return {
    get items() { return items; }, get failures() { return failures; }, get managed() { return managed; }, get progress() { return progress; },
    /** True only when every batch was read and no part is missing. */
    get complete() { return loaded && !error && failures.length === 0; },
    get loaded() { return loaded; }, get loading() { return loading; }, get error() { return error; },
    get busy() { return busy; }, get modalError() { return modalError; }, get mode() { return mode; }, get detail() { return detail; },
    get issued() { return issued; }, get created() { return created; }, get context() { return context; }, get owners() { return owners; }, get draft() { return draft; },
    get allowed() { return allowed(); }, get canCreate() { return allowed(); },
    canManageCredential, close, setAuthority, load, open, reveal, submit, dispose,
  };
}

/** Public surface of the admin credential controller; consumers import this name instead of inferring it. */
export type AdminCredentialsController = ReturnType<typeof createAdminCredentialsController>;

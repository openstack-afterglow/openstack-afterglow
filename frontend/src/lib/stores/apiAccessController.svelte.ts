import { credentialRequest } from '$lib/api/adminCredentials';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/account';
import type { CredentialAuthority } from '$lib/types/adminCredential';
import type { AccessRule, ApiAccessOptions, IssuedAccessKey, IssuedApplication, OwnAccessKey, OwnApplication } from '$lib/types/apiAccess';

const BASE = '/api/v1/profile/credentials';
const PATHS = { application: `${BASE}/applications`, key: `${BASE}/access-keys` } as const;
const DAY_MS = 86_400_000;

export type ApiAccessKind = keyof typeof PATHS;
export type Lifetime = '30' | '90' | '180' | '365' | 'date' | 'never';
/** What the person has to prove before the server issues something. */
export type Proof = 'none' | 'password' | 'code' | 'sign_in';
export type IssuedAccess = { kind: 'application'; row: IssuedApplication } | { kind: 'key'; row: IssuedAccessKey };
type Rows = { application: OwnApplication[]; key: OwnAccessKey[] };

const ERRORS = {
	credential_issuing_disabled: 'apiAccess.error.disabled',
	credential_project_required: 'apiAccess.error.project',
	credential_delegated_sign_in: 'apiAccess.error.delegated',
	credential_sign_in_refused: 'apiAccess.error.refused',
	credential_roles_not_assigned: 'apiAccess.error.rolesNotAssigned',
	credential_scope_denied: 'apiAccess.error.scope',
	credential_conflict: 'apiAccess.error.conflict',
	credential_limit_reached: 'apiAccess.error.limit',
	credential_provider_limit: 'apiAccess.error.providerLimit',
	credential_too_many_attempts: 'apiAccess.error.tooMany',
	credential_issuing_busy: 'apiAccess.error.busy',
	credential_confirmation_required: 'apiAccess.error.passwordRequired',
	credential_code_required: 'apiAccess.error.codeRequired',
	credential_confirmation_failed: 'apiAccess.error.confirmationFailed',
	credential_sign_in_again: 'apiAccess.error.signInAgain',
	credential_sign_in_expired: 'apiAccess.error.expired',
	credential_not_found: 'apiAccess.error.notFound',
	credential_key_in_use: 'apiAccess.error.keyInUse',
	credential_invalid_input: 'apiAccess.error.invalid',
	credential_native_invalid: 'apiAccess.error.invalid',
	credential_outcome_unknown: 'apiAccess.error.unknownOutcome',
	credential_rollback_failed: 'apiAccess.error.rollback',
} as const;

export function apiAccessMessage(error: unknown): string {
	const code = error instanceof ApiError ? error.code : undefined;
	if (code && Object.hasOwn(ERRORS, code)) return t(ERRORS[code as keyof typeof ERRORS]);
	if (error instanceof ApiError && error.status === 429) return t('apiAccess.error.tooMany');
	return t('apiAccess.error.unavailable');
}

const emptyDraft = () => ({
	name: '', description: '', role_ids: [] as string[], lifetime: '90' as Lifetime, date: '',
	unrestricted: false, rules: [] as AccessRule[], password: '', code: '',
});

/** The person's own API access in the current project. A secret lives only in `issued`, until it is closed. */
export function createApiAccessController() {
	let authority: CredentialAuthority = { admin: false, ready: false };
	let owner = '', epoch = 0, ticket = 0;
	let ready = $state(false);
	let options = $state.raw<ApiAccessOptions | null>(null);
	let optionsError = $state('');
	let rows = $state.raw<Partial<Rows>>({});
	let listErrors = $state.raw<Partial<Record<ApiAccessKind, string>>>({});
	let creating = $state<ApiAccessKind | null>(null);
	let draft = $state(emptyDraft());
	let proof = $state<Proof>('none');
	let busy = $state(false), formError = $state('');
	let issued = $state.raw<IssuedAccess | null>(null);
	let viewed = $state.raw<OwnApplication | null>(null);
	let deleting = $state<string | null>(null), actionError = $state('');

	const capture = () => { const e = epoch, a = { ...authority }; return { a, owns: () => ready && e === epoch }; };

	function close() {
		++ticket;
		creating = null; issued = null; viewed = null; busy = false; formError = ''; proof = 'none';
		draft = emptyDraft();
	}
	/** `key` names the account and project. A renewed token of the same owner keeps the page as it is. */
	function setAuthority(next: CredentialAuthority, key: string) {
		authority = { ...next };
		if (next.ready === ready && key === owner) return;
		// A short verification pause must not take away a secret that cannot be shown again.
		const held = key === owner ? issued : null;
		owner = key; ++epoch; close(); issued = held;
		ready = next.ready; options = null; optionsError = ''; rows = {}; listErrors = {}; deleting = null; actionError = '';
		if (ready) void load();
	}
	async function loadOptions() {
		const { a, owns } = capture();
		try {
			const value = await credentialRequest<ApiAccessOptions>(`${BASE}/options`, a);
			if (owns()) { options = value; optionsError = ''; }
		} catch (error) { if (owns()) { options = null; optionsError = apiAccessMessage(error); } }
	}
	async function loadRows(kind: ApiAccessKind) {
		const { a, owns } = capture();
		try {
			const { items } = await credentialRequest<{ items: Rows[typeof kind] }>(PATHS[kind], a);
			if (owns()) { rows = { ...rows, [kind]: items }; listErrors = { ...listErrors, [kind]: '' }; }
		} catch (error) { if (owns()) listErrors = { ...listErrors, [kind]: apiAccessMessage(error) }; }
	}
	async function load() {
		if (!ready) return;
		await Promise.all([loadOptions(), loadRows('application'), loadRows('key')]);
	}
	/** Why issuing is not possible now, for the text beside the button. */
	function refusal(kind: ApiAccessKind): string {
		if (!options) return '';
		if (options.blocked) return apiAccessMessage(new ApiError(403, options.blocked, options.blocked));
		if (!options.enabled[kind === 'application' ? 'applications' : 'access_keys']) return t('apiAccess.error.disabled');
		return '';
	}
	const canCreate = (kind: ApiAccessKind) => ready && !!options?.context && !refusal(kind);

	async function open(kind: ApiAccessKind) {
		if (!canCreate(kind) || busy) return;
		close();
		const current = ++ticket;
		creating = kind; busy = true;
		const held = options!.context!.roles;
		// The smallest useful choice: never preselect an administrator role.
		const start = held.find(role => role.name === 'member') ?? held.find(role => role.name === 'reader');
		draft.role_ids = start ? [start.id] : [];
		draft.lifetime = String(options!.limits.default_days) as Lifetime;
		await loadOptions(); // The recent sign-in may have ended since the page was opened.
		if (current !== ticket) return;
		busy = false;
		if (!canCreate(kind)) { const reason = refusal(kind) || optionsError; close(); actionError = reason; return; }
		const { recent, method, code_required } = options!.confirmation;
		proof = recent ? 'none' : method === 'sign_in' ? 'sign_in' : code_required ? 'code' : 'password';
	}
	function expiry(): { never_expires: true } | { expires_at: string } | null {
		if (draft.lifetime === 'never') return { never_expires: true };
		const at = draft.lifetime === 'date' ? Date.parse(draft.date) : Date.now() + Number(draft.lifetime) * DAY_MS;
		return Number.isFinite(at) && at > Date.now() ? { expires_at: new Date(at).toISOString() } : null;
	}
	async function submit() {
		const kind = creating;
		if (!kind || busy || proof === 'sign_in' || !canCreate(kind)) return;
		const name = draft.name.trim();
		if (!name) { formError = t('apiAccess.error.name'); return; }
		let body: Record<string, unknown> = { name };
		if (kind === 'application') {
			const life = expiry();
			if (!draft.role_ids.length) { formError = t('apiAccess.error.roles'); return; }
			if (!life) { formError = t('apiAccess.error.date'); return; }
			const rules = draft.unrestricted ? [] : draft.rules.map(rule => ({ ...rule, path: rule.path.trim() }));
			if (rules.some(rule => !rule.service || !rule.path.startsWith('/'))) { formError = t('apiAccess.error.rule'); return; }
			body = { name, description: draft.description, role_ids: [...draft.role_ids], ...life, unrestricted: draft.unrestricted, access_rules: rules };
		}
		if (proof !== 'none') {
			if (!draft.password || (proof === 'code' && !draft.code.trim())) { formError = t(proof === 'code' ? 'apiAccess.error.codeRequired' : 'apiAccess.error.passwordRequired'); return; }
			body.confirmation = { password: draft.password, ...(proof === 'code' ? { code: draft.code.trim() } : {}) };
		}
		const { a, owns } = capture(), current = ticket;
		const mine = () => owns() && current === ticket;
		busy = true; formError = ''; actionError = '';
		try {
			const row = await credentialRequest<IssuedApplication & IssuedAccessKey>(PATHS[kind], a, 'POST', body);
			if (mine()) { close(); issued = { kind, row }; }
			if (owns()) void loadRows(kind);
		} catch (error) {
			if (!mine()) return;
			const code = error instanceof ApiError ? error.code : '';
			if (code === 'credential_confirmation_required') proof = 'password';
			else if (code === 'credential_code_required') proof = 'code';
			else if (code === 'credential_sign_in_again') proof = 'sign_in';
			else if (code === 'credential_confirmation_failed') draft.password = '';
			draft.code = '';
			formError = apiAccessMessage(error);
			busy = false;
			// The server may have made it although the answer was lost; the list tells.
			if (code === 'credential_outcome_unknown' || code === 'credential_rollback_failed' || code === 'credential_unavailable') void loadRows(kind);
		}
	}
	async function view(item: OwnApplication) {
		if (!ready) return;
		close();
		const { a, owns } = capture(), current = ticket;
		actionError = '';
		try {
			const row = await credentialRequest<OwnApplication>(`${PATHS.application}/${encodeURIComponent(item.id)}`, a);
			if (owns() && current === ticket) viewed = row;
		} catch (error) { if (owns() && current === ticket) actionError = apiAccessMessage(error); }
	}
	async function remove(kind: ApiAccessKind, id: string) {
		if (!ready || deleting) return;
		const { a, owns } = capture();
		deleting = id; actionError = '';
		try {
			await credentialRequest(`${PATHS[kind]}/${encodeURIComponent(id)}`, a, 'DELETE');
			if (owns()) rows = { ...rows, [kind]: (rows[kind] ?? []).filter(row => row.id !== id) };
		} catch (error) {
			if (owns()) { actionError = apiAccessMessage(error); void loadRows(kind); }
		} finally { if (owns()) deleting = null; }
	}
	function dispose() { ready = false; owner = ''; ++epoch; close(); rows = {}; options = null; }

	return {
		get ready() { return ready; }, get options() { return options; }, get optionsError() { return optionsError; },
		get rows() { return rows; }, get listErrors() { return listErrors; },
		get creating() { return creating; }, get draft() { return draft; }, get proof() { return proof; },
		get busy() { return busy; }, get formError() { return formError; },
		get issued() { return issued; }, get viewed() { return viewed; },
		get deleting() { return deleting; }, get actionError() { return actionError; },
		setAuthority, load, refusal, canCreate, open, submit, view, remove, close, dispose,
	};
}

export type ApiAccessController = ReturnType<typeof createApiAccessController>;

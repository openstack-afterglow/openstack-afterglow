<script lang="ts">
	import { isSystemAccount } from '$lib/utils/systemAccount';
	import SystemAccountNotice from '$lib/components/identity/SystemAccountNotice.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { onMount, onDestroy, untrack } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import { domainIam, type IamGrade, type IamSession, type IamUser } from '$lib/api/domainIam';
	import { t } from '$lib/i18n/ns/domain-iam';
	import { iamErrorMessage } from './iamError';
	import { t as tc } from '$lib/i18n/ns/common';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import TableLoadingRow from '$lib/components/ui/TableLoadingRow.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	let { session, blocked = false, onDenied }: { session: IamSession; blocked?: boolean; onDenied: () => void } = $props();
	const client = untrack(() => domainIam(session));
	let live = true;
	let sequence = 0;
	let users = $state<IamUser[]>([]);
	let loading = $state(true);
	let error = $state('');
	let notice = $state('');
	let open = $state(false);
	let editing = $state<IamUser | null>(null);
	let name = $state('');
	let email = $state('');
	let enabled = $state(true);
	let password = $state('');
	let busy = $state(false);
	let evictionUncertain = $state(false);
	let owner = $state({ id: null as string | null, mine: false, required: false });
	const gradeOptions: IamGrade[] = ['reader', 'member', 'manager'];
	let form = $state<HTMLFormElement>();
	const uid = $props.id();
	function ownerError(code: string) {
		switch (code) {
			case 'domain_owner_required': return t('errorOwnerRequired');
			case 'domain_owner_transfer_required': return t('errorOwnerTransferRequired');
			case 'domain_owner_target_must_be_manager': return t('errorOwnerTargetManager');
			case 'domain_owner_already': return t('errorOwnerAlready');
			case 'domain_grade_not_direct': return t('errorGradeNotDirect');
			default: return '';
		}
	}
	function fail(cause: unknown) {
		if (!live) return;
		const known = cause instanceof ApiError ? ownerError(cause.message) : '';
		if (known) { error = known; return; }
		error = iamErrorMessage(cause, t('saveFailed'));
		if (cause instanceof ApiError && cause.status === 403) onDenied();
	}
	async function load() {
		const pending = ++sequence; loading = true; error = '';
		try { const result = await client.users(); if (live && pending === sequence) { users = result.items; owner = { id: result.owner_user_id, mine: result.caller_is_owner, required: result.owner_required }; evictionUncertain = false; } }
		catch (cause) { if (pending === sequence) fail(cause); }
		finally { if (live && pending === sequence) loading = false; }
	}
	function gradeLabel(grade: IamGrade | null | undefined) { return grade === 'manager' ? t('gradeManager') : grade === 'member' ? t('gradeMember') : grade === 'reader' ? t('gradeReader') : '—'; }
	function gradeLocked(user: IamUser) { return blocked || loading || busy || !user.grade_editable || !!user.is_owner || (user.grade === 'manager' && !owner.mine); }
	async function setGrade(user: IamUser, grade: IamGrade, select: HTMLSelectElement) {
		const revert = () => { select.value = user.grade ?? ''; };
		if (!live || !session.isCurrent() || !session.canSubmit() || gradeLocked(user) || grade === user.grade || !gradeOptions.includes(grade) || (grade === 'manager' && (!owner.mine || owner.required))) { revert(); return; }
		if ((grade === 'manager' || user.grade === 'manager') && !await confirmDialog(t('gradeConfirmManager', { user: user.name, grade: gradeLabel(grade) }), { confirmLabel: t('gradeChange') })) { revert(); return; }
		if (!live || !session.isCurrent() || !session.canSubmit() || gradeLocked(user)) { revert(); return; }
		busy = true; error = ''; notice = '';
		try { await client.setGrade(user.id, grade); if (live) { notice = t('gradeSaved'); await load(); } }
		catch (cause) { revert(); fail(cause); }
		finally { if (live) busy = false; }
	}
	async function transfer(user: IamUser) {
		const allowed = () => live && session.isCurrent() && session.canSubmit() && !blocked && !busy && !loading && owner.mine && user.grade === 'manager' && !user.is_owner && user.id !== session.userId;
		if (!allowed()) return;
		if (!await confirmDialog(t('ownershipConfirm', { user: user.name, id: user.id }), { confirmLabel: t('ownershipAction') }) || !allowed()) return;
		busy = true; error = ''; notice = '';
		try { await client.transferOwnership(user.id); if (live) { notice = t('ownershipDone'); await load(); } }
		catch (cause) { fail(cause); }
		finally { if (live) busy = false; }
	}
	function close() { open = false; editing = null; name = ''; email = ''; password = ''; enabled = true; }
	function edit(user: IamUser) {
		if (busy || blocked || loading || isSystemAccount(user) || user.protected || user.domain_id !== session.domainId) return;
		editing = user; name = user.name; email = user.email; enabled = user.enabled; password = ''; error = ''; open = true;
	}
	async function save() {
		if (!live || !session.canSubmit() || blocked || busy || loading || !editing || isSystemAccount(editing) || editing.protected || editing.domain_id !== session.domainId || !form?.reportValidity()) return;
		const body = { name: name.trim(), email: email.trim(), enabled, ...(password ? { password } : {}) };
		password = ''; busy = true; error = ''; notice = '';
		try {
			await client.updateUser(editing.id, body);
			if (live) { close(); notice = t('saved'); await load(); }
		} catch (cause) { fail(cause); }
		finally { if (live) busy = false; }
	}
	async function remove(user: IamUser) {
		if (!live || !session.isCurrent() || !session.canSubmit() || blocked || busy || loading || isSystemAccount(user) || evictionUncertain || user.id === session.userId || user.domain_id === session.domainId) return;
		const pending = sequence;
		if (!await confirmDialog(`${t('evictionConfirm', { user: user.name, id: user.id })}\n\n${t('evictionReadmission')}`, { confirmLabel: t('evictionAction') })) return;
		if (!live || !session.isCurrent() || !session.canSubmit() || blocked || busy || loading || isSystemAccount(user) || sequence !== pending || !users.includes(user)) return;
		busy = true; error = ''; notice = '';
		try { await client.removeUser(user.id); if (live && session.isCurrent()) { notice = t('evictionRemoved'); await load(); } }
		catch (cause) {
			if (!live || !session.isCurrent()) return;
			if (cause instanceof ApiError && cause.status === 403 && !cause.message.startsWith('domain_eviction_')) { onDenied(); return; }
			evictionUncertain = !(cause instanceof ApiError) || cause.status >= 500;
			error = cause instanceof ApiError && cause.message.startsWith('domain_eviction_')
				? t(cause.message === 'domain_eviction_uncertain' ? 'evictionUncertain' : 'evictionBlocked')
				: iamErrorMessage(cause, t('saveFailed'));
		}
		finally { if (live) busy = false; }
	}
	onMount(() => { void load(); });
	onDestroy(() => { live = false; sequence++; password = ''; users = []; });
	const tableSearchId = `${uid}-search`;
	let tableSearch = $state('');
	const tableView = createTableView<(typeof users)[number]>({ rows: () => users, locale: () => intlLocale(), search: () => tableSearch, searchable: row => [row.name, row.email, row.id], columns: () => [{ key: 'name', label: t('name'), value: row => row.name }, { key: 'email', label: t('email'), value: row => row.email }, { key: 'grade', label: t('grade'), value: row => row.grade ?? '', format: (_, row) => gradeLabel(row.grade) }, { key: 'status', label: t('status'), value: row => row.enabled, format: (_, row) => t(row.enabled ? 'enabled' : 'disabled') }] });
</script>

<div class="space-y-4">
	<div class="flex flex-wrap gap-2"><Button variant="secondary" disabled={blocked || loading || busy} onclick={load}>{t('refresh')}</Button></div>
	<Alert tone="info">{t('evictionHelp')}<p class="mt-2">{t('evictionReadmission')}</p></Alert>
	<Alert tone="info">{t('gradeHelp')}</Alert>
	{#if owner.required}<Alert tone="warning">{t('ownerRequired')}</Alert>{/if}
	{#if loading && users.length > 0}<LoadingState variant="inline" label={t('loading')} />{/if}
	{#if error && !open}<Alert tone="danger">{error}</Alert>{/if}
	{#if notice}<Alert tone="success">{notice}</Alert>{/if}
	<RegexSearch id={tableSearchId} bind:value={tableSearch} /><TableViewControls view={tableView} />
	{#snippet gradeCell(user: IamUser)}
		{#if user.is_owner}<span class="block text-sm">{gradeLabel(user.grade)}</span><span class="block text-xs text-ink-2">{t('ownerBadge')}</span>
		{:else if user.grade}
			<SelectInput ariaLabel={t('gradeFor', { user: user.name })} value={user.grade} disabled={gradeLocked(user)} onchange={(event) => { const select = event.currentTarget as HTMLSelectElement; void setGrade(user, select.value as IamGrade, select); }}>
				{#each gradeOptions as option (option)}<option value={option} disabled={option === 'manager' && option !== user.grade && (!owner.mine || owner.required)}>{gradeLabel(option)}</option>{/each}
			</SelectInput>
		{:else}—{/if}
	{/snippet}
	{#snippet ownerAction(user: IamUser)}
		{#if owner.mine && user.grade === 'manager' && !user.is_owner && user.id !== session.userId}<Button variant="secondary" size="sm" disabled={blocked || loading || busy} onclick={() => transfer(user)}>{t('ownershipAction')}</Button>{/if}
	{/snippet}
<ResponsiveTable>
		{#snippet cards()}
			{#if loading && !users.length}<LoadingState variant="surface" label={t('loading')} />{/if}
			{#each tableView.rows as user (user.id)}<CompactResourceCard>
				<div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-medium">{user.name}</h3><span class="text-xs">{user.enabled ? t('enabled') : t('disabled')}</span></div>
				<p class="text-sm break-all">{user.email || '—'}</p>
				<div class="text-sm">{@render gradeCell(user)}</div>
				<SystemAccountNotice identity={user} />
				{#if user.protected}<p class="text-xs text-ink-2">{t('protected')}</p>{/if}
				{#snippet details()}{#if user.domain_id !== session.domainId}<p class="text-xs text-ink-2">{t('foreignIdentity')}</p>{/if}{/snippet}
				{#snippet actions()}<Button variant="secondary" size="sm" disabled={blocked || loading || busy || isSystemAccount(user) || user.protected || user.domain_id !== session.domainId} onclick={() => edit(user)}>{t('editUser')}</Button>{@render ownerAction(user)}<Button variant="danger-outline" size="sm" disabled={blocked || loading || busy || isSystemAccount(user) || user.is_owner || evictionUncertain || user.id === session.userId || user.domain_id === session.domainId} onclick={() => remove(user)}>{t('evictionAction')}</Button>{/snippet}
			</CompactResourceCard>{/each}
			{#if !loading && !error && !users.length}<p class="text-sm text-ink-2">{t('emptyUsers')}</p>{/if}
		{/snippet}
	<TableShell><table>
		<thead><tr><TableColumnHeader view={tableView} columnKey="name" /><TableColumnHeader view={tableView} columnKey="email" /><TableColumnHeader view={tableView} columnKey="grade" /><TableColumnHeader view={tableView} columnKey="status" /><th>{t('actions')}</th></tr></thead>
		<tbody>
			{#each tableView.rows as user (user.id)}<tr><td>{user.name}<SystemAccountNotice identity={user} /></td><td>{user.email || '—'}</td><td>{@render gradeCell(user)}</td><td>{user.enabled ? t('enabled') : t('disabled')}{#if user.protected}<span class="block text-xs text-ink-2">{t('protected')}</span>{/if}{#if user.domain_id !== session.domainId}<span class="block text-xs text-ink-2">{t('foreignIdentity')}</span>{/if}</td><td><div class="flex flex-wrap gap-2"><Button variant="secondary" size="sm" disabled={blocked || loading || busy || isSystemAccount(user) || user.protected || user.domain_id !== session.domainId} onclick={() => edit(user)}>{t('editUser')}</Button>{@render ownerAction(user)}<Button variant="danger-outline" size="sm" disabled={blocked || loading || busy || isSystemAccount(user) || user.is_owner || evictionUncertain || user.id === session.userId || user.domain_id === session.domainId} onclick={() => remove(user)}>{t('evictionAction')}</Button></div></td></tr>{/each}
			{#if loading && !users.length}<TableLoadingRow colspan={5} label={t('loading')} />{/if}
			{#if !loading && !error && !users.length}<tr><td colspan="5">{t('emptyUsers')}</td></tr>{/if}
		</tbody>
	</table></TableShell>
	</ResponsiveTable>
</div>
{#if open}
	<FormModal bind:open title={t('editUser')} submitting={busy} onClose={close} onSubmit={save} submitLabel={t('save')}>
		<form bind:this={form} class="space-y-4" onsubmit={(event) => { event.preventDefault(); void save(); }}>
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			<Field label={t('name')} for={`${uid}-name`} required><TextInput id={`${uid}-name`} bind:value={name} required disabled={busy} autocomplete="off" /></Field>
			<Field label={t('email')} for={`${uid}-email`} required><TextInput id={`${uid}-email`} type="email" bind:value={email} required disabled={busy} autocomplete="off" /></Field>
			<Field label={t('newPassword')} help={t('passwordHelp')} for={`${uid}-password`}><TextInput id={`${uid}-password`} type="password" bind:value={password} disabled={busy} autocomplete="new-password" /></Field>
			<label class="flex min-h-11 items-center gap-3 text-sm text-ink-1"><input type="checkbox" bind:checked={enabled} disabled={busy} />{t('enabled')}</label>
		</form>
		{#snippet actions()}
			<Button variant="secondary" disabled={busy} onclick={close}>{tc('actions.cancel')}</Button>
			<Button variant="primary" disabled={busy || blocked} onclick={save}>{t('save')}</Button>
		{/snippet}
	</FormModal>
{/if}

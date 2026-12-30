<script lang="ts">
	import { isSystemAccount } from '$lib/utils/systemAccount';
	import SystemAccountNotice from '$lib/components/identity/SystemAccountNotice.svelte';
	import { onMount, onDestroy, untrack } from 'svelte';
	import { domainIam, type IamGroup, type IamGroupMember, type IamSession, type IamUser } from '$lib/api/domainIam';
	import { t } from '$lib/i18n/ns/domain-iam-groups';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { groupAuthorityLost, groupErrorMessage } from './groupError';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import TableLoadingRow from '$lib/components/ui/TableLoadingRow.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';

	let { session, group, blocked = false, onDenied, onChanged }: { session: IamSession; group: IamGroup; blocked?: boolean; onDenied: () => void; onChanged: () => void } = $props();
	const client = untrack(() => domainIam(session));
	const uid = $props.id();
	let live = true;
	let revision = 0;
	let directoryRevision = 0;
	let members = $state<IamGroupMember[]>([]);
	let users = $state<IamUser[]>([]);
	let selected = $state('');
	let loading = $state(true);
	let directoryLoading = $state(true);
	let membersCurrent = $state(false);
	let directoryCurrent = $state(false);
	let directoryError = $state('');
	let busy = $state(false);
	let error = $state('');
	// Candidates are the fresh domain directory; the server rechecks joined/enabled/privileged state.
	const candidates = $derived(users.filter(user => user.enabled && !isSystemAccount(user) && !members.some(member => member.id === user.id)));
	const disabled = $derived(blocked || busy || loading || !membersCurrent || group.protected || !session.canSubmit());

	function fail(cause: unknown, fallback: string) {
		if (!live || !session.isCurrent()) return;
		if (groupAuthorityLost(cause)) onDenied();
		error = groupErrorMessage(cause, fallback);
	}
	async function loadMembers() {
		const pending = ++revision;
		const current = () => live && session.isCurrent() && pending === revision;
		loading = true; error = '';
		try {
			const rows = await client.groupMembers(group.id);
			if (!current()) return;
			members = rows.items;
			membersCurrent = true;
		} catch (cause) {
			if (!current()) return;
			membersCurrent = false;
			if (groupAuthorityLost(cause)) members = [];
			fail(cause, t('loadFailed'));
		} finally { if (current()) loading = false; }
	}
	async function loadDirectory() {
		const pending = ++directoryRevision;
		const current = () => live && session.isCurrent() && pending === directoryRevision;
		directoryLoading = true; directoryError = '';
		try {
			const directory = await client.users();
			if (!current()) return;
			users = directory.items;
			directoryCurrent = true;
		} catch (cause) {
			if (!current()) return;
			directoryCurrent = false;
			if (groupAuthorityLost(cause)) { users = []; onDenied(); }
			directoryError = groupErrorMessage(cause, t('loadFailed'));
		} finally { if (current()) directoryLoading = false; }
	}
	const addDisabled = $derived(disabled || directoryLoading || !directoryCurrent);
	async function change(send: () => Promise<unknown>) {
		busy = true; error = '';
		try {
			await send();
			if (!live || !session.isCurrent()) return;
			selected = '';
			onChanged();
			await loadMembers();
		} catch (cause) { fail(cause, t('errorSaveFailed')); }
		finally { if (live) busy = false; }
	}
	async function add() {
		const user = selected;
		if (!addDisabled && candidates.some(candidate => candidate.id === user)) await change(() => client.addGroupMember(group.id, user));
	}
	async function remove(member: IamGroupMember) {
		if (disabled || isSystemAccount(member) || member.protected) return;
		if (!await confirmDialog(t('removeConfirm', { user: member.name, group: group.name }), { confirmLabel: t('remove') })) return;
		if (live && session.isCurrent() && !disabled && !isSystemAccount(member) && members.includes(member)) await change(() => client.removeGroupMember(group.id, member.id));
	}
	onMount(() => { void loadMembers(); if (!group.protected) void loadDirectory(); });
	onDestroy(() => { live = false; revision++; members = []; users = []; });
</script>

<div class="space-y-4">
	{#if group.protected}<Alert tone="warning">{t('protectedHelp')}</Alert>{/if}
	<p class="text-xs text-ink-2">{t('roleNote')}</p>
	{#if !group.protected}
		<div class="flex flex-wrap items-end gap-2">
			<Field class="min-w-0 flex-1 basis-60" label={t('user')} for="{uid}-user">
				<SelectInput id="{uid}-user" bind:value={selected} disabled={addDisabled || !candidates.length}>
					<option value="">{candidates.length ? t('selectUser') : t('noCandidates')}</option>
					{#each candidates as user (user.id)}<option value={user.id}>{user.name}{user.email ? ` (${user.email})` : ''}</option>{/each}
				</SelectInput>
			</Field>
			<Button variant="accent" disabled={addDisabled || !selected || !candidates.some(user => user.id === selected)} ariaBusy={busy} onclick={add}>{t('add')}</Button>
		</div>
		{#if directoryLoading}<LoadingState variant="inline" label={t('loading')} />{/if}
		{#if directoryError}<Alert tone="danger">{directoryError}</Alert>{/if}
	{/if}
	{#if loading && members.length}<LoadingState variant="inline" label={t('loading')} />{/if}
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
	<TableShell density="compact" class="iam-member-table"><table>
		<thead><tr><th>{t('user')}</th><th>{t('email')}</th><th>{t('actions')}</th></tr></thead>
		<tbody>
			{#each members as member (member.id)}<tr>
				<td><span class="font-medium">{member.name}</span>
					<SystemAccountNotice identity={member} />
					{#if member.protected}<span class="ml-2"><Pill tone="warning" size="xs">{t('memberProtected')}</Pill></span>{/if}
					{#if member.identity_read_only}<span class="ml-2"><Pill tone="neutral" size="xs">{t('memberJoined')}</Pill></span>{/if}
				</td>
				<td class="[overflow-wrap:anywhere]">{member.email || '—'}</td>
				<td><Button variant="danger-outline" size="sm" class="w-full !whitespace-normal [overflow-wrap:anywhere]" disabled={disabled || member.protected || isSystemAccount(member)} onclick={() => remove(member)}>{t('remove')}</Button></td>
			</tr>{/each}
			{#if loading && !members.length}<TableLoadingRow colspan={3} label={t('loading')} />{/if}
			{#if !loading && !error && !members.length}<tr><td colspan="3">{t('noMembers')}</td></tr>{/if}
		</tbody>
	</table></TableShell>
</div>

<style>
	:global(.iam-member-table) table { min-width: 0; table-layout: fixed; overflow-wrap: anywhere; }
</style>

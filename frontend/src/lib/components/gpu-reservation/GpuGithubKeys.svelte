<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Field, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { auth } from '$lib/stores/auth';
	import type { GpuGithubAccount, GpuGithubKeys } from '$lib/types/gpuReservation';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { isValidGithubUsername } from '$lib/utils/instanceCreate';
	import { GPU_GITHUB_PATH } from './gpuSshKeys';

	interface Props {
		id: string;
		username?: string;
		/** Save and remove accounts instead of choosing one for a booking. */
		manage?: boolean;
		/** False inside of another form, which must not wait for this field. */
		required?: boolean;
		disabled?: boolean;
	}

	let { id, username = $bindable(''), manage = false, required = !manage, disabled = false }: Props = $props();
	let accounts = $state<GpuGithubAccount[]>([]);
	let found = $state<GpuGithubKeys | null>(null);
	let error = $state('');
	let loadFailed = $state(false);
	let busy = $state(false);
	let destroyed = false;
	onDestroy(() => { destroyed = true; });

	const same = (left: string, right: string) => left.trim().toLowerCase() === right.trim().toLowerCase();
	const invalid = $derived(Boolean(username.trim()) && !isValidGithubUsername(username));
	const shown = $derived(found && same(found.login, username) ? found : null);
	const blocked = $derived(disabled || busy);

	$effect(() => {
		username;
		error = '';
	});

	onMount(() => {
		const { token, projectId } = $auth;
		if (!token || !projectId) return;
		void api.get<{ accounts: GpuGithubAccount[] }>(GPU_GITHUB_PATH, token, projectId, { refresh: true })
			.then((result) => { accounts = result.accounts; })
			.catch(() => { loadFailed = true; });
	});

	async function run<T>(work: (token: string, projectId: string) => Promise<T>, done: (result: T) => void): Promise<void> {
		const { token, projectId, userId } = $auth;
		if (!token || !projectId || blocked) return;
		const asked = username;
		busy = true;
		error = '';
		try {
			const result = await work(token, projectId);
			if (!destroyed && $auth.userId === userId) done(result);
		} catch (caught) {
			if (!destroyed && $auth.userId === userId && same(asked, username)) error = reservationErrorText(caught, t('error.generic'));
		} finally {
			busy = false;
		}
	}

	function lookup(): void {
		const asked = username.trim();
		if (!isValidGithubUsername(asked)) return;
		void run((token, projectId) => api.post<GpuGithubKeys>(GPU_GITHUB_PATH, { username: asked }, token, projectId), (result) => {
			found = result;
			if (result.saved) {
				const { id: accountId, login } = result;
				accounts = [{ id: accountId, login, verified_at: new Date().toISOString() }, ...accounts.filter((entry) => entry.id !== accountId)];
			} else if (manage) {
				error = t('error.gpu_reservation_storage_unavailable');
			}
		});
	}

	function remove(account: GpuGithubAccount): void {
		void run((token, projectId) => api.delete(`${GPU_GITHUB_PATH}/${account.id}`, token, projectId), () => {
			accounts = accounts.filter((entry) => entry.id !== account.id);
			if (found?.id === account.id) found = null;
		});
	}

	function onkeydown(event: KeyboardEvent): void {
		if (event.key !== 'Enter' || event.isComposing) return;
		// Look at the keys first instead of sending the form around this field.
		event.preventDefault();
		lookup();
	}
</script>

<div class="space-y-2" aria-busy={busy}>
	<Field label={ti('gpuReservation.github')} for={id} {required} help={t(manage ? 'github.manageHint' : 'github.hint')} error={invalid ? t('github.usernameInvalid') : undefined}>
		<div class="flex items-center gap-2">
			<TextInput {id} bind:value={username} class="min-w-0 flex-1" maxlength={39} {required} {disabled} placeholder="octocat" autocomplete="off" spellcheck={false} ariaInvalid={invalid} {onkeydown} />
			<Button variant="secondary" disabled={blocked || invalid || !username.trim()} ariaBusy={busy} onclick={lookup}>{t(manage ? 'github.save' : 'github.check')}</Button>
		</div>
	</Field>
	{#if accounts.length}
		<ul class="flex flex-wrap items-center gap-1.5" aria-label={t('github.accounts')}>
			{#each accounts as account (account.id)}
				<li class="flex items-center">
					<Button size="sm" variant={same(account.login, username) ? 'secondary' : 'subtle'} ariaPressed={same(account.login, username)} disabled={blocked}
						onclick={() => { username = account.login; lookup(); }}>@{account.login}</Button>
					{#if manage}
						<Button size="sm" variant="danger-outline" ariaLabel={t('github.removeNamed', { login: account.login })} disabled={blocked} onclick={() => remove(account)}>{t('keys.remove')}</Button>
					{/if}
				</li>
			{/each}
		</ul>
	{:else if manage && loadFailed}
		<Alert tone="warning">{t('keys.loadFailed')}</Alert>
	{/if}
	<div aria-live="polite">
		{#if shown}
			<p class="text-sm text-ink-1">{t('github.found', { login: shown.login, count: shown.keys.length })}</p>
			<ul class="mt-1 max-h-48 divide-y divide-line overflow-auto rounded-md border border-line px-3">
				{#each shown.keys as key (key.fingerprint)}
					<li class="break-all py-2 text-sm text-ink-1"><code class="font-mono text-xs">{key.key_type} {key.fingerprint}</code>{#if key.comment}{' '}· {key.comment}{/if}</li>
				{/each}
			</ul>
			{#if shown.skipped.length}<p class="mt-1 text-xs text-ink-2">{t('github.skipped', { types: shown.skipped.join(', ') })}</p>{/if}
		{/if}
	</div>
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
</div>

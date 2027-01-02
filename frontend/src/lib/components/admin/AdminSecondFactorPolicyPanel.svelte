<script lang="ts">
	import { onMount } from 'svelte';
	import { derived } from 'svelte/store';
	import { api, ApiError } from '$lib/api/client';
	import { Alert, Button, Card, Field, FormModal, LoadingState, SelectInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/admin-system';
	import { t as tc } from '$lib/i18n/ns/common';
	import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';

	const path = '/api/v1/admin/second-factor-policy';
	const options = { cache: 'no-store', replayOnUnauthorized: false } as const;
	const scopes = ['none', 'admins', 'all'] as const;
	type Scope = typeof scopes[number];
	interface Policy { scope: Scope; revision: number; enabled: boolean }
	type Owner = { key: string; token: string; projectId: string | undefined };
	type Problem = 'loadFailed' | 'saveFailed' | 'conflict' | 'setupFirst';
	const uid = $props.id();

	let owner = $state.raw<Owner | null>(null);
	let policy = $state.raw<Policy | null>(null);
	let draft = $state<Scope>('none');
	let loading = $state(false);
	let saving = $state(false);
	let confirming = $state(false);
	let reloadRequired = $state(false);
	let saved = $state(false);
	let problem = $state<Problem | null>(null);
	const editable = $derived(policy?.enabled && !loading && !saving && !reloadRequired);

	onMount(() => {
		const session = derived([auth, authReady, projectSwitching, logoutInProgress], ([$auth, ready, switching, loggingOut]): Owner | null => {
			if (!ready || switching || loggingOut || !$auth.isSystemAdmin || !$auth.userId || !$auth.token) return null;
			return { key: JSON.stringify([sessionScopeKey($auth), $auth.token]), token: $auth.token, projectId: $auth.projectId ?? undefined };
		});
		const unsubscribe = session.subscribe((next) => {
			if (next?.key === owner?.key) return;
			owner = next;
			policy = null; draft = 'none'; loading = false; saving = false; confirming = false;
			reloadRequired = false; saved = false; problem = null;
			if (next) void load();
		});
		return () => { unsubscribe(); owner = null; };
	});

	async function load() {
		const requestOwner = owner;
		if (!requestOwner || loading || saving) return;
		loading = true; problem = null; saved = false;
		try {
			const result = await api.get<Policy>(path, requestOwner.token, requestOwner.projectId, { ...options, refresh: true });
			if (owner !== requestOwner) return;
			policy = result; draft = result.scope; reloadRequired = false;
		} catch {
			if (owner === requestOwner) problem = 'loadFailed';
		} finally {
			if (owner === requestOwner) loading = false;
		}
	}

	function submit(event: SubmitEvent) {
		event.preventDefault();
		if (!owner || !editable || !policy || draft === policy.scope) return;
		if (scopes.indexOf(draft) > scopes.indexOf(policy.scope)) confirming = true;
		else void save();
	}

	async function save() {
		const requestOwner = owner;
		if (!requestOwner || !policy || !editable || draft === policy.scope) return;
		confirming = false; saving = true; problem = null; saved = false;
		try {
			const result = await api.put<Policy>(path, { scope: draft, revision: policy.revision }, requestOwner.token, requestOwner.projectId, options);
			if (owner !== requestOwner) return;
			policy = result; draft = result.scope; saved = true;
		} catch (cause) {
			if (owner !== requestOwner) return;
			const code = cause instanceof ApiError ? cause.code ?? cause.message : undefined;
			if (code === 'second_factor_policy_enrolment_required') problem = 'setupFirst';
			else if (code === 'second_factor_disabled') policy = { ...policy, enabled: false };
			else {
				problem = code === 'second_factor_policy_revision_conflict' ? 'conflict' : 'saveFailed';
				reloadRequired = true;
			}
		} finally {
			if (owner === requestOwner) saving = false;
		}
	}
</script>

{#if owner}
	<Card>
		<section aria-labelledby={`${uid}-title`} class="panel">
			<h2 id={`${uid}-title`}>{t('secondFactorPolicy.title')}</h2>
			<p>{t('secondFactorPolicy.nextLogin')}</p>
			{#if loading}<LoadingState variant="section" />{/if}
			{#if problem}<Alert tone="danger">{t(`secondFactorPolicy.${problem}`)}</Alert>{/if}
			{#if saved}<Alert tone="success">{t('secondFactorPolicy.saved')}</Alert>{/if}
			{#if policy && !policy.enabled}<Alert tone="info">{t('secondFactorPolicy.disabled')}</Alert>{/if}
			{#if policy}
				<form class="panel" onsubmit={submit}>
					<Field for={`${uid}-scope`} label={t('secondFactorPolicy.scope')}>
						<SelectInput id={`${uid}-scope`} bind:value={draft} disabled={!editable || confirming} ariaDescribedBy={`${uid}-options`}>
							{#each scopes as scope (scope)}
								<option value={scope}>{t(`secondFactorPolicy.scope.${scope}`)}</option>
							{/each}
						</SelectInput>
					</Field>
					<ul id={`${uid}-options`}>
						{#each scopes as scope (scope)}
							<li><strong>{t(`secondFactorPolicy.scope.${scope}`)}:</strong> {t(`secondFactorPolicy.help.${scope}`)}</li>
						{/each}
					</ul>
					<div class="actions">
						<Button type="submit" variant="primary" disabled={!editable || confirming || draft === policy.scope} ariaBusy={saving}>{t('policies.save')}</Button>
						{#if saving}<LoadingState variant="inline" label={tc('state.processing')} />{/if}
					</div>
				</form>
			{/if}
			{#if reloadRequired || problem === 'loadFailed'}
				<div class="actions"><Button variant="secondary" disabled={loading || saving} onclick={load}>{t('secondFactorPolicy.reload')}</Button></div>
			{/if}
		</section>
	</Card>
	<FormModal bind:open={confirming} title={t('secondFactorPolicy.confirmTitle')} onSubmit={save} submitLabel={t('policies.save')}>
		<p>{t('secondFactorPolicy.confirmRaise', { scope: t(`secondFactorPolicy.scope.${draft}`) })}</p>
	</FormModal>
{/if}

<style>
	.panel { display: grid; gap: 0.875rem; min-width: 0; }
	h2 { margin: 0; font-size: 1rem; font-weight: 600; color: var(--color-ink-0); }
	p, ul { margin: 0; font-size: 0.875rem; line-height: 1.6; color: var(--color-ink-2); }
	ul { list-style: disc; padding-inline-start: 1.25rem; }
	.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem; }
</style>

<script module lang="ts">
	import { t } from '$lib/i18n/ns/shared';
	import { httpErrorKind, type HttpErrorKind } from '$lib/utils/httpErrorPresentation';

	type HttpErrorKey = Parameters<typeof t>[0];

	const COPY: Record<HttpErrorKind, { title: HttpErrorKey; body: HttpErrorKey }> = {
		badRequest: { title: 'httpError.badRequest.title', body: 'httpError.badRequest.body' },
		unauthorized: { title: 'httpError.unauthorized.title', body: 'httpError.unauthorized.body' },
		forbidden: { title: 'httpError.forbidden.title', body: 'httpError.forbidden.body' },
		notFound: { title: 'httpError.notFound.title', body: 'httpError.notFound.body' },
		timeout: { title: 'httpError.timeout.title', body: 'httpError.timeout.body' },
		tooManyRequests: { title: 'httpError.tooManyRequests.title', body: 'httpError.tooManyRequests.body' },
		client: { title: 'httpError.client.title', body: 'httpError.client.body' },
		server: { title: 'httpError.server.title', body: 'httpError.server.body' },
		badGateway: { title: 'httpError.badGateway.title', body: 'httpError.badGateway.body' },
		unavailable: { title: 'httpError.unavailable.title', body: 'httpError.unavailable.body' },
		gatewayTimeout: { title: 'httpError.gatewayTimeout.title', body: 'httpError.gatewayTimeout.body' },
	};

	/** Localized page title for an error status; call it at render time like any `t()` lookup. */
	export function httpErrorTitle(status: number): string {
		return t(COPY[httpErrorKind(status)].title);
	}
</script>

<script lang="ts">
	import AssetGlyph from './AssetGlyph.svelte';
	import Button from './Button.svelte';
	import { httpErrorPresentation } from '$lib/utils/httpErrorPresentation';

	interface Props {
		status: number;
		/** Server/client reference for an unexpected failure; absent for expected errors. */
		errorId?: string | null;
		homeHref: string;
		loginHref?: string;
		/** `page` owns the viewport and the `main` landmark; `embedded` fills an existing console `main`. */
		layout?: 'page' | 'embedded';
	}

	let { status, errorId = null, homeHref, loginHref = '/login', layout = 'page' }: Props = $props();

	const presentation = $derived(httpErrorPresentation(status));
	const copy = $derived(COPY[presentation.kind]);

	function goBack() {
		if (history.length > 1) history.back();
		else location.assign(homeHref);
	}
</script>

{#snippet content()}
	<div class="http-error__content motion-enter">
		<div class="http-error__art"><AssetGlyph variant={presentation.glyph} /></div>
		<h1 class="http-error__title">{t(copy.title)}</h1>
		<p class="http-error__body">{t(copy.body)}</p>
		<dl class="http-error__facts">
			<div class="http-error__fact">
				<dt>{t('httpError.statusLabel')}</dt>
				<dd>{status}</dd>
			</div>
			{#if errorId}
				<div class="http-error__fact">
					<dt>{t('httpError.referenceLabel')}</dt>
					<dd>{errorId}</dd>
				</div>
			{/if}
		</dl>
		{#if errorId}<p class="http-error__help">{t('httpError.referenceHelp')}</p>{/if}
		<div class="http-error__actions">
			{#if presentation.recovery === 'login'}
				<Button href={loginHref} class="http-error__action">{t('httpError.action.login')}</Button>
				<Button href={homeHref} variant="secondary" class="http-error__action">{t('httpError.action.home')}</Button>
			{:else if presentation.recovery === 'retry'}
				<Button onclick={() => location.reload()} class="http-error__action">{t('httpError.action.retry')}</Button>
				<Button href={homeHref} variant="secondary" class="http-error__action">{t('httpError.action.home')}</Button>
			{:else}
				<Button href={homeHref} class="http-error__action">{t('httpError.action.home')}</Button>
				<Button onclick={goBack} variant="secondary" class="http-error__action">{t('httpError.action.back')}</Button>
			{/if}
		</div>
	</div>
{/snippet}

{#if layout === 'page'}
	<main id="main-content" class="http-error http-error--page">{@render content()}</main>
{:else}
	<div class="http-error http-error--embedded">{@render content()}</div>
{/if}

<style>
	.http-error {
		display: grid;
		place-items: center;
		box-sizing: border-box;
		min-width: 0;
		padding: 2.5rem 1rem;
	}
	.http-error--page {
		min-height: 100dvh;
		/* The console header is fixed; keep the centered block clear of it. */
		padding-top: calc(var(--app-header-height) + 2.5rem);
	}
	.http-error--embedded {
		min-height: calc(100dvh - var(--app-header-height));
	}
	.http-error__content {
		display: flex;
		flex-direction: column;
		align-items: center;
		width: 100%;
		max-width: 34rem;
		text-align: center;
	}
	.http-error__art {
		max-width: 100%;
		margin-bottom: 1.75rem;
	}
	.http-error__title {
		margin: 0 0 0.625rem;
		color: var(--color-ink-0);
		font-size: var(--type-console-title);
		font-weight: 600;
		line-height: 1.3;
		text-wrap: balance;
		word-break: keep-all;
		overflow-wrap: anywhere;
	}
	:global(html:lang(ja)) .http-error__title,
	:global(html:lang(zh-CN)) .http-error__title {
		word-break: normal;
	}
	.http-error__body {
		margin: 0;
		max-width: 65ch;
		color: var(--color-ink-1);
		font-size: var(--type-body);
		line-height: 1.6;
		text-wrap: pretty;
	}
	.http-error__facts {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 0.375rem 1.25rem;
		margin: 1.5rem 0 0;
		color: var(--color-ink-2);
		font-size: var(--type-support);
	}
	.http-error__fact {
		display: flex;
		align-items: baseline;
		gap: 0.5rem;
	}
	.http-error__fact dd {
		margin: 0;
		color: var(--color-ink-1);
		font-family: var(--font-mono);
		font-size: var(--type-identifier);
		font-variant-numeric: tabular-nums;
		user-select: all;
	}
	.http-error__help {
		margin: 0.5rem 0 0;
		color: var(--color-ink-2);
		font-size: var(--type-support);
		line-height: 1.5;
	}
	.http-error__actions {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 0.75rem;
		margin-top: 2rem;
	}
	@media (max-width: 767px) {
		.http-error__actions { width: 100%; flex-direction: column; }
		.http-error__actions :global(.http-error__action) { width: 100%; min-height: var(--control-touch-height); }
	}
</style>

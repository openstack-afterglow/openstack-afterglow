<script lang="ts">
	import { isSeparatedSpace } from '$lib/stores/separatedSpace';
	import { onDestroy, onMount, untrack } from 'svelte';
	import { afterNavigate, beforeNavigate, goto, onNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import { derived, get } from 'svelte/store';
	import { createBookingNotices, provideBookingNotices, type BookingNotice } from '$lib/stores/bookingNotices';
	import BookingNoticeBadge from '$lib/components/gpu-reservation/BookingNoticeBadge.svelte';
	import { auth, authReady, authRecovery, authRestoring, AUTH_SERVICE_FAILURE_LIMIT, isLoggedIn, isAdmin, logoutInProgress, enterMockAuth, exitMockAuth, getMockupProfile, isMockAuthActive } from '$lib/stores/auth';
	import { toast } from '$lib/stores/toast';
	import { createAuthVerificationController } from '$lib/utils/authVerification';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { installInteractionAudit, type InteractionAuditController } from '$lib/utils/interactionAudit';
	import { installExperienceCollector, type ExperienceCollectorController } from '$lib/utils/experience';
	import { EXPERIENCE_CATALOG_REVISION } from '$lib/i18n/experienceCatalogRevision';
	import { isTourActive, onTourActivityChange } from '$lib/tutorial/engine';
	import { resolvedTheme } from '$lib/stores/theme';
	import { secondFactorResultPending } from '$lib/stores/secondFactorResult';
	import { api, getBaseUrl, refreshSession, restoreBrowserSession } from '$lib/api/client';
	import { startLogout } from '$lib/utils/logout';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import ProjectSelector from '$lib/components/ProjectSelector.svelte';
	import { createUsageScheduleBell } from '$lib/stores/usageScheduleBell.svelte';
	import { siteConfig, initSiteConfig, qualifyBackendAssetPaths, replaceSiteConfig } from '$lib/config/site';
	import { resolveFaviconPath } from '$lib/config/brandAssets';
	import type { PublicSiteConfig } from '$lib/types/siteConfig';
	import type { UnreadCountResponse } from '$lib/types/announcements';
	import { startSessionRefreshLifecycle } from '$lib/utils/sessionRefreshLifecycle';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import { sidebarOpen } from '$lib/stores/sidebar';
	import Toast from '$lib/components/ui/Toast.svelte';
	import ConsoleEntryTransition from '$lib/components/auth/ConsoleEntryTransition.svelte';
	import { runRouteScene } from '$lib/utils/routeScene';
	import OperationDock from '$lib/components/operations/OperationDock.svelte';
	import CmdPalette from '$lib/components/CmdPalette.svelte';
	import { palette } from '$lib/stores/palette';
	import ConfirmDialog from '$lib/components/ui/ConfirmDialog.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import MockupBanner from '$lib/components/mockup/MockupBanner.svelte';
	import TutorialController from '$lib/tutorial/TutorialController.svelte';
	import { clearMockupReturn, rememberMockupReturn } from '$lib/mockup/returnPath';
	import { buildMockAuth } from '$lib/mockup/auth';
	import { MOCKUP_QUERY_KEY, MOCKUP_SESSION_KEY, MOCKUP_SERVICE_OVERRIDES, isMockupProfileId, isMockupPathAllowed, getMockupHomePath } from '$lib/mockup/contracts';
	import type { MockupProfileId } from '$lib/mockup/contracts';
	import { t } from '$lib/i18n/ns/shell';
	import { t as tn } from '$lib/i18n/ns/nav';
	import { getLocale, initLocale, restoreKeyDebugMode, setLocale } from '$lib/i18n/runtime.svelte';
	import LocaleSelect from '$lib/i18n/LocaleSelect.svelte';
	import { rememberLocale } from '$lib/api/userLocale';
	import HeaderAccountControls from '$lib/components/HeaderAccountControls.svelte';
	import { isReadingPath } from '$lib/docs/paths';
	import { isProjectAgnosticPath } from '$lib/config/routes';
	import { lumenSourceLoginPath } from '$lib/utils/lumenSourceNavigation';
	import { storeLumenSourceContinuation } from '$lib/utils/mcpConsent';
	import { beginBootGate, criticalBootPending } from '$lib/utils/bootDeferral';
	import './layout.css';

	let { children, data } = $props();
	// Must run before any child renders: SSR and hydration both translate with the request locale.
	initLocale(untrack(() => data.locale));
	$effect.pre(() => { setLocale(data.locale); });
	const initialSiteConfig = untrack(() => data.siteConfig);
	const initialMockup = untrack(() => data.mockup);
	let themeReady = $state(false);
	let unreadAnnouncementCount = $state(0);
	let mockupClientReady = $state(false);
	let clientMockProfile = $state<MockupProfileId | null>(null);
	let enteredMockProfile: MockupProfileId | null = null;
	let previousMockupActive = initialMockup.active;
	let explicitMockupOff = false;
	let brandRefreshSerial = 0;
	const faviconPath = $derived(resolveFaviconPath($siteConfig));
	const mockup = $derived(data.mockup);
	const mockupAdminActive = $derived(mockup.active && mockup.profile === 'admin');
	const publicRoutes = ['/', '/login', '/logout', '/signup', '/recover', '/auth/callback', '/oauth/claude/authorize', '/oauth/mcp/authorize'];
	const isDocumentationRoute = $derived(isReadingPath(page.url.pathname));
	const authVerification = createAuthVerificationController();
	let unreadFetchSerial = 0;
	let unreadOwnerRevision = $state(0);
	let recoveryBusy = $state(false);
	let recoveryClock = $state(Date.now());
	const authenticationUnavailable = $derived(
		!$secondFactorResultPending && !!$auth.token && $authRecovery?.token === $auth.token
		&& !mockup.active && !isMockAuthActive() && !isDocumentationRoute && !publicRoutes.includes(page.url.pathname),
	);
	const recoveryWait = $derived(Math.max(0, Math.ceil((($authRecovery?.retryAt ?? 0) - recoveryClock) / 1000)));
	$effect(() => {
		if (!authenticationUnavailable) return;
		recoveryClock = Date.now();
		const timer = window.setInterval(() => { recoveryClock = Date.now(); }, 1000);
		return () => window.clearInterval(timer);
	});
	// Unlimited retries would keep an unreachable session alive and block a fresh sign-in.
	// After the limit this device signs out locally; other tabs own their own sessions.
	$effect(() => {
		if (!authenticationUnavailable || $logoutInProgress || ($authRecovery?.failures ?? 0) < AUTH_SERVICE_FAILURE_LIMIT) return;
		toast.warning(t('authRecovery.forcedLogout', { count: AUTH_SERVICE_FAILURE_LIMIT }));
		void startLogout({ broadcast: false });
	});
	/** The recovery dialog already blocks the console; a confirmation would open beneath it. */
	function logoutFromRecovery() {
		if (!$logoutInProgress) void startLogout();
	}

	async function retryAuthentication() {
		if (recoveryBusy || $logoutInProgress || recoveryWait > 0) return;
		recoveryBusy = true;
		try {
			await refreshSession();
		} catch {
			// The coordinator keeps the recovery screen and updates its cooldown.
		} finally {
			recoveryBusy = false;
		}
	}

	replaceSiteConfig(initialSiteConfig);

	// Install before child setup/effects so their first real requests can capture a context.
	// Read only the existing mock selector here; its normal bootstrap remains one-shot on mount.
	let experienceCollector: ExperienceCollectorController | undefined;
	let experienceBootstrapSuppressed = false;
	if (typeof window !== 'undefined') {
		const requested = location.pathname === '/logout' ? 'off' : page.url.searchParams.get(MOCKUP_QUERY_KEY);
		experienceBootstrapSuppressed = isMockupProfileId(requested);
		if (!experienceBootstrapSuppressed && requested !== 'off') {
			try { experienceBootstrapSuppressed = isMockupProfileId(sessionStorage.getItem(MOCKUP_SESSION_KEY)); }
			catch { experienceBootstrapSuppressed = true; }
		}
		experienceCollector = installExperienceCollector({
			frontendBuild: __APP_VERSION__,
			catalogRevision: EXPERIENCE_CATALOG_REVISION,
			getOwner: () => get(auth),
			getRoute: () => page.route.id,
			getBaseUrl,
			isSuppressed: () => experienceBootstrapSuppressed || mockup.active || isMockAuthActive() || isTourActive(),
			isEnabled: () => get(siteConfig).experience_enabled === true,
			subscribeOwner: (changed) => {
				const stopAuth = auth.subscribe(changed);
				const stopSite = siteConfig.subscribe(changed);
				const stopTour = onTourActivityChange(changed);
				return () => { stopAuth(); stopSite(); stopTour(); };
			},
		});
	}

	async function refreshPublicSiteConfig() {
		const serial = ++brandRefreshSerial;
		try {
			const config = await api.get<Partial<PublicSiteConfig>>('/api/v1/site-config');
			if (serial !== brandRefreshSerial || mockup.active) return;
			initSiteConfig(qualifyBackendAssetPaths(config, getBaseUrl()));
		} catch {
			// Branding refresh is best effort; the server-provided config remains visible.
		}
	}

	async function refreshUnreadAnnouncementCount() {
		const bootWait = criticalBootPending();
		if (bootWait) await bootWait;
		const state = get(auth);
		const { token, projectId } = state;
		const owner = sessionScopeKey(state);
		const serial = ++unreadFetchSerial;
		if (isDocumentationRoute || mockup.active || isMockAuthActive() || !get(authReady) || !token) {
			unreadAnnouncementCount = 0;
			return;
		}
		try {
			const res = await api.get<UnreadCountResponse>('/api/v1/announcements/unread-count', token, projectId ?? undefined);
			if (serial !== unreadFetchSerial || sessionScopeKey(get(auth)) !== owner || !get(auth).token || !get(authReady)) return;
			unreadAnnouncementCount = res.unread_count;
		} catch {
			// 표시는 best-effort다. 기존 미읽음 상태는 일시적인 조회 실패로 지우지 않는다.
		}
	}

	// Mail is written on the server, which cannot read this browser's language cookie.
	$effect(() => {
		const locale = getLocale();
		const { token, userId, projectId } = $auth;
		if (isDocumentationRoute || mockup.active || isMockAuthActive() || !$authReady || !token || !userId) return;
		untrack(() => void rememberLocale(locale, { token, userId, project: projectId ?? undefined }));
	});

	const usageBell = createUsageScheduleBell({ enabled: () => !isDocumentationRoute && !mockup.active && !isMockAuthActive() });
	// Fence same-tick scope/logout ABA before effects can batch it away. Token
	// rotation keeps display state and already pending display reads.
	let previousAnnouncementOwner = '';
	const unsubscribeAnnouncementOwner = auth.subscribe(state => {
		const owner = JSON.stringify([!!state.token, sessionScopeKey(state)]);
		if (owner === previousAnnouncementOwner) return;
		previousAnnouncementOwner = owner;
		unreadOwnerRevision++;
		unreadFetchSerial++;
		unreadAnnouncementCount = 0;
	});
	onDestroy(unsubscribeAnnouncementOwner);
	const unsubscribeAnnouncementReady = authReady.subscribe(ready => {
		if (ready) return;
		unreadOwnerRevision++;
		unreadFetchSerial++;
		unreadAnnouncementCount = 0;
	});
	onDestroy(unsubscribeAnnouncementReady);

	const unreadDisplayOwner = $derived(JSON.stringify([unreadOwnerRevision, sessionScopeKey($auth), !!$auth.token, $authReady,
		isDocumentationRoute, mockup.active, isMockAuthActive()]));
	$effect(() => {
		unreadDisplayOwner;
		untrack(() => void refreshUnreadAnnouncementCount());
	});
	createAutoRefresh(() => refreshUnreadAnnouncementCount(), {
		storageKey: 'announcement-unread-count', defaultInterval: 60, invokeOnMount: false,
	});


	$effect.pre(() => {
		const active = mockup.active;
		if (active) {
			brandRefreshSerial += 1;
			initSiteConfig({ services: MOCKUP_SERVICE_OVERRIDES });
			if (mockupClientReady && mockup.profile && clientMockProfile === mockup.profile && enteredMockProfile !== mockup.profile) {
				if (!isMockAuthActive() || getMockupProfile() !== mockup.profile || !get(auth).token) {
					enterMockAuth(buildMockAuth(mockup.profile, page.url.pathname), mockup.profile);
				}
				enteredMockProfile = mockup.profile;
			}
		} else if (explicitMockupOff) {
			clearMockupReturn();
			if (isMockAuthActive()) {
				exitMockAuth();
				void restoreBrowserSession();
			}
			void refreshPublicSiteConfig();
			enteredMockProfile = null;
			explicitMockupOff = false;
		} else if (
			page.url.pathname !== '/logout' &&
			mockupClientReady &&
			clientMockProfile &&
			isMockAuthActive() &&
			page.url.searchParams.get(MOCKUP_QUERY_KEY) !== clientMockProfile
		) {
			const path = page.url.pathname;
			const nextPath =
				(path.startsWith('/dashboard') || path.startsWith('/admin') || isReadingPath(path)) &&
				isMockupPathAllowed(clientMockProfile, path)
					? path
					: getMockupHomePath(clientMockProfile);
			const next = new URL(nextPath === path ? page.url.href : nextPath, page.url.origin);
			next.searchParams.set(MOCKUP_QUERY_KEY, clientMockProfile);
			void goto(`${next.pathname}${next.search}${next.hash}`, { replaceState: true });
		}
		previousMockupActive = active;
	});
	beforeNavigate(({ to, cancel }) => {
		if (typeof window === 'undefined' || !to?.url || to.url.origin !== location.origin) return;
		const requested = to.url.searchParams.get(MOCKUP_QUERY_KEY);
		if (requested === 'off') {
			sessionStorage.removeItem(MOCKUP_SESSION_KEY);
			clientMockProfile = null;
			explicitMockupOff = true;
			return;
		}
		if (isMockupProfileId(requested)) {
			sessionStorage.setItem(MOCKUP_SESSION_KEY, requested);
			clientMockProfile = requested;
			return;
		}
		const profile = clientMockProfile;
		if (!profile || to.url.pathname === '/logout') return;
		const next = new URL(to.url);
		next.searchParams.set(MOCKUP_QUERY_KEY, profile);
		cancel();
		void goto(`${next.pathname}${next.search}${next.hash}`);
	});



	// Domain review requires verified current-domain manager authority; admin exemption remains system-only.
	const projectAgnostic = $derived(isProjectAgnosticPath(page.url.pathname, $isAdmin,
		$authReady && $auth.isDomainManager === true && !!$auth.domainId));

	// Token-bearing onboarding links are public and render without console chrome.
	const isOnboardingRoute = $derived(page.url.pathname.startsWith('/invitations/') || page.url.pathname.startsWith('/registrations/') || page.url.pathname.startsWith('/recover/'));
	const shelllessRoutes = ['/', '/login', '/logout', '/signup', '/recover', '/auth/callback', '/select-project', '/select-domain', '/oauth/claude/authorize', '/oauth/mcp/authorize'];
	const showAppChrome = $derived($isLoggedIn && !$logoutInProgress && !isDocumentationRoute && !shelllessRoutes.includes(page.url.pathname) && !isOnboardingRoute);
	const bookingNotices = provideBookingNotices(createBookingNotices(async signal => {
		const bootWait = criticalBootPending();
		if (bootWait) await bootWait;
		signal.throwIfAborted();
		const { token, projectId } = get(auth);
		return api.get<{ items: BookingNotice[] }>('/api/v1/gpu-reservations/mine', token ?? undefined, projectId ?? undefined, {
			signal, cache: 'no-store', suppressAuthRedirect: true,
		});
	}));
	const bookingOwner = derived([auth, authReady], ([state, ready]) =>
		ready && !isSeparatedSpace(state) && state.token && state.userId && state.projectId && state.domainId
			? { user: state.userId, session: state.sessionId, project: state.projectId, domain: state.domainId } : null);
	$effect(() => {
		if (!showAppChrome || mockup.active || isMockAuthActive()) return;
		const stopPolling = bookingNotices.start();
		const unsubscribe = bookingOwner.subscribe(bookingNotices.setOwner);
		return () => { unsubscribe(); stopPolling(); };
	});

	$effect(() => {
		page.url.pathname;
		sidebarOpen.close();
	});

	$effect(() => {
		if (!mockupClientReady || $authRestoring || $secondFactorResultPending) return;
		if (!$logoutInProgress && !$isLoggedIn && !isDocumentationRoute && !publicRoutes.includes(page.url.pathname) && !isOnboardingRoute) {
			goto(lumenSourceLoginPath(page.url.pathname), { replaceState: true });
		}
	});

	$effect(() => {
		if (!$secondFactorResultPending && !$logoutInProgress && page.url.pathname !== '/logout' && $authReady && $isLoggedIn && !$auth.projectId && !isDocumentationRoute && !projectAgnostic && !isOnboardingRoute) {
			storeLumenSourceContinuation(page.url.pathname);
			goto('/select-project');
		}
	});

	// Only restored/unverified sessions need /me; fresh mapped logins are ready.
	$effect(() => {
		authVerification.setEnabled(!$secondFactorResultPending && page.url.pathname !== '/logout' && !isDocumentationRoute && !mockup.active);
	});

	// Landing ↔ login only; every other navigation returns undefined and proceeds untouched.
	onNavigate((navigation) => runRouteScene(navigation));
	let interactionAudit: InteractionAuditController | undefined;
	beforeNavigate(({ from, willUnload }) => {
		interactionAudit?.prepareNavigation();
		if (willUnload) interactionAudit?.navigate(from?.route.id ?? null, 'external');
	});
	afterNavigate(({ from, to }) => {
		if (isMockupProfileId(to?.url.searchParams.get(MOCKUP_QUERY_KEY))) {
			rememberMockupReturn(from?.url ?? null, document.referrer, location.origin);
		}
		if (from) interactionAudit?.navigate(from.route.id, to?.route.id ?? null);
		if (from) experienceCollector?.navigate(to?.route.id ?? null);
	});

	onMount(() => {
		themeReady = true;
		restoreKeyDebugMode();
		const requested = location.pathname === '/logout' ? 'off' : page.url.searchParams.get(MOCKUP_QUERY_KEY);
		let bootstrapUrl: string | null = null;
		if (isMockupProfileId(requested)) {
			clientMockProfile = requested;
			sessionStorage.setItem(MOCKUP_SESSION_KEY, requested);
			if ((location.pathname.startsWith('/dashboard') || location.pathname.startsWith('/admin')) && !isMockupPathAllowed(requested, location.pathname)) {
				bootstrapUrl = `${getMockupHomePath(requested)}?${MOCKUP_QUERY_KEY}=${requested}`;
			}
		} else if (requested === 'off') {
			sessionStorage.removeItem(MOCKUP_SESSION_KEY);
			clientMockProfile = null;
			explicitMockupOff = true;
		} else {
			const stored = sessionStorage.getItem(MOCKUP_SESSION_KEY);
			if (isMockupProfileId(stored)) {
				clientMockProfile = stored;
				const nextPath = (location.pathname.startsWith('/dashboard') || location.pathname.startsWith('/admin') || isReadingPath(location.pathname)) && isMockupPathAllowed(stored, location.pathname)
					? location.pathname
					: getMockupHomePath(stored);
				const next = new URL(nextPath === location.pathname ? location.href : nextPath, location.origin);
				next.searchParams.set(MOCKUP_QUERY_KEY, stored);
				bootstrapUrl = `${next.pathname}${next.search}${next.hash}`;
			}
		}
		if (clientMockProfile && !isMockAuthActive()) {
			enterMockAuth(buildMockAuth(clientMockProfile, page.url.pathname), clientMockProfile);
			enteredMockProfile = clientMockProfile;
		}
		// A console-log popup may lack the SSR marker while its opener still holds a live session.
		const allowPeerWithoutMarker = /^\/dashboard\/compute\/instances\/[^/]+\/console-log$/.test(location.pathname);
		if (!clientMockProfile) {
			// Chrome reads wait for this page's first authority read (bounded); see bootDeferral.
			beginBootGate();
			// The provider callback establishes a new session itself. Restoring the previous one there
			// would race its refresh cookie against the one the code exchange sets.
			if (location.pathname !== '/auth/callback') void restoreBrowserSession({ allowPeerWithoutMarker });
		}
		mockupClientReady = true;
		experienceBootstrapSuppressed = false;
		experienceCollector?.syncOwner();
		experienceCollector?.navigate(page.route.id);
		interactionAudit = installInteractionAudit({
			getOwner: () => get(auth),
			getRoute: () => page.route.id,
			getBaseUrl,
			isSuppressed: () => mockup.active || isMockAuthActive() || isTourActive(),
			subscribeOwner: (changed) => {
				const stopAuth = auth.subscribe(changed);
				const stopTour = onTourActivityChange(changed);
				return () => { stopAuth(); stopTour(); };
			},
		});
		interactionAudit.navigate(page.route.id);
		if (bootstrapUrl) void goto(bootstrapUrl, { replaceState: true });
		if (!mockup.active && !bootstrapUrl) void refreshPublicSiteConfig();

		const stopSessionRefresh = startSessionRefreshLifecycle({
			getSession: () => ({
				token: isReadingPath(location.pathname) ? null : $auth.token,
				accessExpiresAt: $auth.accessExpiresAt,
				isMock: mockup.active || isMockAuthActive(),
				isLoggingOut: $logoutInProgress,
			}),
			refreshSession,
		});


		return () => {
			stopSessionRefresh();
			interactionAudit?.destroy();
			interactionAudit = undefined;
		};
	});

	onDestroy(() => {
		experienceCollector?.destroy();
		experienceCollector = undefined;
		authVerification.dispose();
	});

	// 테마 변경 시 <html> 클래스 업데이트
	$effect(() => {
		if (typeof document === 'undefined') return;
		document.documentElement.classList.toggle('light', themeReady && $resolvedTheme === 'light');
	});

	let logoutConfirming = false;
	async function logout() {
		if ($logoutInProgress || logoutConfirming) return;
		const owner = sessionScopeKey(get(auth));
		logoutConfirming = true;
		try {
			if (!await confirmDialog(t('logout.confirm'))) return;
			if ($logoutInProgress || sessionScopeKey(get(auth)) !== owner) return;
			void startLogout();
		} finally {
			logoutConfirming = false;
		}
	}
</script>

<svelte:head><link rel="icon" href={faviconPath} /></svelte:head>

{#if showAppChrome}
	<a
		href="#main-content"
		class="fixed left-3 top-3 z-[calc(var(--z-command)+2)] -translate-y-20 rounded-md bg-surface-raised px-3 py-2 text-sm font-medium text-ink-0 shadow-lg transition-transform focus:translate-y-0"
	>{t('skipToContent')}</a>
	<header class="console-header fixed top-0 left-0 right-0 z-[var(--z-header)] h-[var(--app-header-height)] flex items-center gap-1 sm:gap-3 border-b border-line px-2 sm:px-3 md:px-6">
		<div class="material-chrome pointer-events-none absolute inset-0 -z-10" aria-hidden="true"></div>
		<div class="header-context flex min-w-0 items-center gap-2 sm:gap-3">
			<button
				id="app-sidebar-trigger"
				onclick={() => sidebarOpen.toggle()}
				class="-ml-2 flex size-11 shrink-0 items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-surface-sunken hover:text-ink-0 focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)] lg:size-8"
				aria-label={tn('accessibility.openAllMenu')}
				aria-expanded={$sidebarOpen}
				aria-controls="app-navigation-menu"
			>
				<svg class="size-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 6h16M4 12h16M4 18h16" /></svg>
			</button>
			<a href={page.url.pathname.startsWith('/admin') ? '/admin' : '/dashboard'} class="flex min-w-0 items-center gap-2.5 text-[15px] font-semibold tracking-tight text-ink-0 transition-colors hover:text-ink-1" title={$siteConfig.site_name}>
				<img src="/afterglow-symbol.svg" alt="" width="24" height="24" class="shrink-0" />
				<span class="hidden max-w-36 truncate sm:block">{$siteConfig.site_name}</span>
			</a>
			{#if page.url.pathname !== '/admin' && !page.url.pathname.startsWith('/admin/')}
				<div class="hidden min-w-0 md:block md:w-36 xl:w-44"><ProjectSelector /></div>
			{/if}
		</div>

		<!-- 검색 입력 (⌘K 트리거) -->
		<button
			onclick={() => palette.open()}
			class="header-search hidden min-w-0 cursor-text items-center gap-2 rounded-md border border-line-2 bg-surface-sunken py-1.5 pl-3 pr-2 text-[13px] text-ink-2 transition-colors hover:bg-surface-selected xl:flex"
			aria-label={t('search.label')}
		>
			<svg class="size-3.5 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-4.35-4.35M17 11A6 6 0 115 11a6 6 0 0112 0z"/></svg>
			<span class="min-w-0 flex-1 truncate text-left">{t('search.placeholder')}</span>
			<kbd class="shrink-0 rounded border border-line px-1.5 py-0.5 font-mono text-xs text-ink-2">⌘K</kbd>
		</button>

		<!-- 우측 컨트롤 -->
		<div class="ml-auto flex shrink-0 items-center gap-0 sm:gap-1 md:gap-2">
			<button onclick={() => palette.open()} aria-label={t('search.label')} class="hidden size-11 shrink-0 items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-surface-sunken hover:text-ink-0 focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)] md:flex xl:hidden">
				<svg class="size-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="m21 21-4.35-4.35M17 11a6 6 0 1 1-12 0 6 6 0 0 1 12 0" /></svg>
			</button>

			{#if $isAdmin && !mockupAdminActive}
				{#if page.url.pathname.startsWith('/admin')}
					<a href="/dashboard"
						aria-label={t('mode.adminCurrent')}
						title={t('mode.switchToUser')}
						class="hidden lg:flex items-center gap-1.5 px-3 h-8 rounded-lg border text-xs font-semibold transition-colors bg-action-warm/15 border-action-warm/50 text-warm-text hover:bg-action-warm-hover/25">
						<svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 2l8 4v6c0 5-3.5 9-8 10-4.5-1-8-5-8-10V6l8-4z"/></svg>
						{t('mode.admin')}
					</a>
				{:else}
					<a href="/admin"
						aria-label={t('mode.userCurrent')}
						title={t('mode.switchToAdmin')}
						class="hidden lg:flex items-center gap-1.5 px-3 h-8 rounded-lg border text-xs font-semibold transition-colors bg-surface-base border-line-2 text-ink-1 hover:border-line-2 hover:text-ink-0">
						<svg class="w-3.5 h-3.5 text-ink-2" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"/></svg>
						{t('mode.user')}
					</a>
				{/if}
			{/if}

			<LocaleSelect id="app-header-locale" />
			<BookingNoticeBadge />
			<HeaderAccountControls
				username={$auth.username ?? ''}
				title={$auth.domainName ? `${$auth.username ?? ''} @ ${$auth.domainName}` : ($auth.username ?? '')}
				unread={unreadAnnouncementCount > 0 || (usageBell.count ?? 0) > 0 || usageBell.failed}
				logoutDisabled={$logoutInProgress}
				onlogout={() => void logout()}
				allowPath={mockup.active && mockup.profile ? (href) => isMockupPathAllowed(mockup.profile!, href) : undefined}
			/>
		</div>
	</header>
	{#if !mockup.active || mockupAdminActive}
		<CmdPalette />
	{/if}
{/if}


{#if $isLoggedIn}
	<ConfirmDialog />
{/if}
{#if mockup.active && !isDocumentationRoute}
	<MockupBanner profile={mockup.profile} />
{/if}
{#if $isLoggedIn && !$logoutInProgress && page.url.pathname !== '/logout' && !isDocumentationRoute}
	<TutorialController />
{/if}
<Toast />
<ConsoleEntryTransition />
<OperationDock uploads={showAppChrome && !mockup.active} />

<!-- Console and standalone auth flows retain state across locale changes.
     Remounting an entry page can replay a consumed inspection or discard an
     in-memory provider/consent ticket. Their translated markup is reactive. -->
<div class="min-h-[100dvh] bg-surface-canvas text-ink-1 {mockup.active ? 'mockup-active' : ''}">
	{#if page.url.pathname === '/dashboard' || page.url.pathname.startsWith('/dashboard/') || page.url.pathname === '/admin' || page.url.pathname.startsWith('/admin/') || page.url.pathname.startsWith('/palimpsest/') || isOnboardingRoute || (shelllessRoutes.includes(page.url.pathname) && page.url.pathname !== '/')}
		{@render children()}
	{:else}
		{#key getLocale()}
			{@render children()}
		{/key}
	{/if}
</div>

{#if authenticationUnavailable}
<div class="fixed inset-0 z-[calc(var(--z-command)+2)]">
<Modal open={authenticationUnavailable} dismissible={false} labelledBy="auth-recovery-title">
	<div class="w-[min(28rem,calc(100vw-2rem))]">
		<Card surface="modal" padding="lg">
			<div class="space-y-4">
				<h2 id="auth-recovery-title" class="text-lg font-semibold text-ink-0">{t('authRecovery.title')}</h2>
				<p role="alert" class="text-sm leading-relaxed text-ink-1">{t('authRecovery.body')}</p>
				<p class="text-xs text-ink-2">{t('authRecovery.hint')}</p>
				<div class="flex flex-wrap justify-end gap-3">
					<Button variant="secondary" disabled={$logoutInProgress} onclick={logoutFromRecovery}>{t('logout.action')}</Button>
					<Button disabled={recoveryBusy || $logoutInProgress || recoveryWait > 0} onclick={retryAuthentication}>
						{#if recoveryBusy}<LoadingState variant="control" label={t('authRecovery.checking')} />{:else}{recoveryWait > 0 ? t('authRecovery.retryIn', { seconds: recoveryWait }) : t('authRecovery.retry')}{/if}
					</Button>
				</div>
			</div>
		</Card>
	</div>
</Modal>
</div>
{/if}

<style>
	.header-context {
		flex-shrink: 0;
	}

	.header-search {
		flex: 1 1 0%;
		max-width: 24rem;
		margin-inline: auto;
	}
</style>

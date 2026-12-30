<script lang="ts">
	import { t as tl } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import NoticeText from '$lib/components/notifications/NoticeText.svelte';
	import { getLocale } from '$lib/i18n/runtime.svelte';
	import UsageScheduleReminders from '$lib/components/instance/UsageScheduleReminders.svelte';
	import { Alert, Card, EmptyState, PageHeader, PageShell } from '$lib/components/ui';
	import { formatIsoDateTime } from '$lib/utils/format';
	import { prefersReducedMotion } from '$lib/utils/motion';
	import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState, type ExperienceContext } from '$lib/utils/experience';
	import type { AnnouncementUser, AnnouncementSeverity } from '$lib/types/announcements';
	import type { DashboardAlert, DashboardOverviewQuotas } from '$lib/types/quotas';

	let announcements = $state<AnnouncementUser[]>([]);
	let quotaAlerts = $state<DashboardAlert[]>([]);
	let loading = $state(true);
	let quotaLoading = $state(true);
	let loadGeneration = 0;
	let loadedProject = $state<string | undefined | null>(null);
	let quotaLoadedProject = $state<string | undefined | null>(null);
	let error = $state('');
	let expandedId = $state<number | null>(null);
	let initialized = false;
	let reloadedForFocus: string | null = null;

	function toggleExpanded(id: number) {
		const experience = beginExperienceAction('activity', expandedId === id ? 'close' : 'open', 'resource.detail');
		expandedId = expandedId === id ? null : id;
		void experienceApplied(experience);
	}

	// 대시보드 카드/종 드롭다운에서 특정 공지로 딥링크(?focus=<id>) 진입 시 자동 펼침 + 스크롤.
	// $derived 문자열은 동일 id 재탐색 시 동등성 때문에 $effect를 깨우지 못하므로,
	// 최초 마운트와 같은 라우트 내 재탐색 모두에서 호출되는 afterNavigate로 처리한다.
	async function applyFocus(experience: ExperienceContext | undefined) {
		const raw = page.url.searchParams.get('focus');
		if (!raw) return;
		const id = Number(raw);
		if (!Number.isInteger(id)) return;
		if (!announcements.some((a) => a.id === id)) {
			// 페이지가 열린 뒤 발행된 공지로 딥링크된 경우 목록이 스테일할 수 있다 — 1회만 재조회
			if (reloadedForFocus === raw) return;
			reloadedForFocus = raw;
			await load(experience);
			if (!announcements.some((a) => a.id === id)) return;
		}
		expandedId = id;
		void experienceApplied(experience);
		requestAnimationFrame(() => {
			document.getElementById(`announcement-${id}`)?.scrollIntoView({
				block: 'center',
				behavior: prefersReducedMotion() ? 'auto' : 'smooth',
			});
		});
	}

	afterNavigate(() => {
		void (async () => {
			const experience = beginExperienceLoad('activity', 'page');
			if (!initialized) {
				initialized = true;
				await load(experience);
			}
			await applyFocus(experience);
		})();
	});

	function severityDotColor(severity: AnnouncementSeverity | DashboardAlert['severity']): string {
		if (severity === 'danger') return 'var(--color-state-danger)';
		if (severity === 'warning') return 'var(--color-state-warning)';
		return 'var(--color-accent)';
	}

	/** A service signs with its own name; only a person is an administrator. */
	function senderName(notice: AnnouncementUser): string {
		return notice.locales?.length ? notice.created_by_username : t('notifications.senderName', { name: notice.created_by_username });
	}

	async function load(experience = beginExperienceLoad('activity', 'resource.list')) {
		const generation = ++loadGeneration;
		loading = loadedProject !== ($auth.projectId ?? undefined);
		quotaLoading = true;
		error = '';
		const token = $auth.token ?? undefined;
		const projectId = $auth.projectId ?? undefined;
		const quotaExperience = beginExperienceLoad('activity', 'resource.detail');
		if (loading) experienceState(experience, 'loading');
		if (quotaLoadedProject !== projectId) experienceState(quotaExperience, 'loading');
		const quotaPromise = api.withExperience(quotaExperience)
			.get<DashboardOverviewQuotas>('/api/v1/dashboard/quotas?view=overview', token, projectId)
			.then((quotas) => {
				if (generation === loadGeneration && ($auth.projectId ?? undefined) === projectId) {
					quotaAlerts = quotas.alerts ?? [];
					quotaLoadedProject = projectId;
				}
				else experienceDiscarded(quotaExperience, 'stale');
			})
			.catch(() => {
				if (generation === loadGeneration && ($auth.projectId ?? undefined) === projectId) quotaAlerts = [];
				else experienceDiscarded(quotaExperience, 'stale');
			})
			.finally(() => {
				if (generation === loadGeneration && ($auth.projectId ?? undefined) === projectId) {
					quotaLoading = false;
					experienceState(quotaExperience, quotaLoadedProject !== projectId ? 'error' : quotaAlerts.length === 0 ? 'empty' : 'ready');
					void experienceApplied(quotaExperience);
				}
			});
		try {
			const items = await api.withExperience(experience).get<AnnouncementUser[]>(`/api/v1/announcements?locale=${getLocale()}`, token, projectId);
			if (generation !== loadGeneration || ($auth.projectId ?? undefined) !== projectId) { experienceDiscarded(experience, 'stale'); return; }
			loadedProject = projectId;
			const unread = items.filter((announcement) => !announcement.is_read);
			announcements = items.map((announcement) => (
				unread.some((item) => item.id === announcement.id)
					? { ...announcement, is_read: true }
					: announcement
			));
			if (unread.length > 0) {
				void Promise.allSettled(
					unread.map((announcement) =>
						api.withExperience(experience).post(`/api/v1/announcements/${announcement.id}/read`, {}, token, projectId)
					),
				);
			}
		} catch (e) {
			if (generation === loadGeneration && ($auth.projectId ?? undefined) === projectId) {
				error = e instanceof ApiError ? e.message : t('notifications.loadFailed');
			}
			else experienceDiscarded(experience, 'stale');
		} finally {
			if (generation === loadGeneration && ($auth.projectId ?? undefined) === projectId) {
				loading = false;
				experienceState(experience, error ? 'error' : announcements.length === 0 ? 'empty' : 'ready');
				void experienceApplied(experience);
			}
		}
		void quotaPromise;
	}

</script>

<PageShell>
	<div class="flex items-center gap-3 mb-4">
		<a
			href="/dashboard"
			class="inline-flex items-center gap-1.5 text-xs text-[var(--color-ink-2)] hover:text-[var(--color-ink-0)] transition-colors px-2.5 py-1.5 rounded-md hover:bg-[var(--color-surface-sunken)]"
		>
			<svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7"></path></svg>
			{t('notifications.back')}
		</a>
	</div>

	<PageHeader breadcrumb="" title={t('notifications.title')} subtitle={t('notifications.subtitle')} />

	<UsageScheduleReminders class="mb-4" />

	{#if error}
		<Alert tone="danger" class="mb-4">{error}</Alert>
	{/if}

	{#if quotaLoading && quotaLoadedProject !== ($auth.projectId ?? undefined)}
		<Card padding="lg" class="mb-4">
			<LoadingState variant="section" label={t('notifications.loadingQuota')}  />
		</Card>
	{:else if quotaAlerts.length > 0}
		<Card padding="lg" class="mb-4">
			<p class="text-xs uppercase tracking-wide text-[var(--color-ink-2)] mb-3">{t('notifications.quotaWarnings')}</p>
			<ul class="flex flex-col gap-2">
				{#each quotaAlerts as alert}
					<li class="flex items-start gap-2.5 text-sm">
						<span class="mt-1.5 w-2 h-2 rounded-full flex-shrink-0" style="background: {severityDotColor(alert.severity)};"></span>
						<span class="flex-1 text-[var(--color-ink-0)] text-xs leading-snug">{alert.message}</span>
						{#if alert.count > 1}
							<span class="text-xs text-[var(--color-ink-3)] tabular-nums flex-shrink-0">×{alert.count}</span>
						{/if}
					</li>
				{/each}
			</ul>
		</Card>
	{/if}

	{#if loading}
		<LoadingState variant="surface" label={tl('state.loadingNamed', { name: t('notifications.title') })} />
	{:else}

		<Card padding="lg">
			<p class="text-xs uppercase tracking-wide text-[var(--color-ink-2)] mb-3">{t('notifications.history')}</p>
			{#if announcements.length === 0}
				<EmptyState headline={t('notifications.empty')} description={t('notifications.emptyHelp')} />
			{:else}
				<ul class="flex flex-col divide-y divide-[var(--color-line)]">
					{#each announcements as a (a.id)}
						<li id="announcement-{a.id}">
							<button
								onclick={() => toggleExpanded(a.id)}
								aria-expanded={expandedId === a.id}
								class="w-full text-left py-3.5 flex items-start gap-3 group {a.is_read && expandedId !== a.id ? 'opacity-70' : ''}"
							>
								<span class="mt-1.5 w-2 h-2 rounded-full flex-shrink-0" style="background: {severityDotColor(a.severity)};"></span>
								<span class="flex-1 min-w-0">
									<span class="flex items-center gap-2">
										<span class="text-sm font-medium text-[var(--color-ink-0)] group-hover:text-[var(--color-accent)] transition-colors">{a.title}</span>
										{#if !a.is_read}
											<span class="text-xs uppercase tracking-wide text-[var(--color-accent)] border border-[var(--color-accent)]/40 rounded px-1 py-0.5">{t('notifications.new')}</span>
										{/if}
									</span>
									<span class="block text-xs text-[var(--color-ink-2)] mt-1 tabular-nums">{formatIsoDateTime(a.created_at)} · {senderName(a)}</span>
								</span>
								<svg
									class="w-3.5 h-3.5 mt-1 flex-shrink-0 text-[var(--color-ink-3)] transition-transform {expandedId === a.id ? 'rotate-180' : ''}"
									fill="none" stroke="currentColor" viewBox="0 0 24 24"
								><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"/></svg>
							</button>
							{#if expandedId === a.id}
								<div class="motion-enter ml-5 mb-3.5 rounded-lg px-4 py-3" style="background: var(--color-surface-sunken);">
									<NoticeText notice={a} />
									<dl class="mt-3 pt-3 border-t border-[var(--color-line)] grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-xs">
										<dt class="text-[var(--color-ink-3)]">{t('notifications.sender')}</dt>
										<dd class="text-[var(--color-ink-1)]">{senderName(a)}</dd>
										<dt class="text-[var(--color-ink-3)]">{t('notifications.sentAt')}</dt>
										<dd class="text-[var(--color-ink-1)] tabular-nums">{formatIsoDateTime(a.created_at)}</dd>
										{#if a.starts_at}
											<dt class="text-[var(--color-ink-3)]">{t('notifications.startsAt')}</dt>
											<dd class="text-[var(--color-ink-1)] tabular-nums">{formatIsoDateTime(a.starts_at)}</dd>
										{/if}
										<dt class="text-[var(--color-ink-3)]">{t('notifications.endsAt')}</dt>
										<dd class="text-[var(--color-ink-1)] tabular-nums">{a.ends_at ? formatIsoDateTime(a.ends_at) : t('notifications.noExpiry')}</dd>
									</dl>
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		</Card>
	{/if}
</PageShell>

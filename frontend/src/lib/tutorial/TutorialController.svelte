<script lang="ts">
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/stores';
	import 'driver.js/dist/driver.css';
	import { auth, authReady } from '$lib/stores/auth';
	import { canOfferTour, isPracticeSession } from './access';
	import { clearPersistedTour, isTourActive, readPersistedTour, refreshTourAnchor, refreshTourMessages, startTour } from './engine';
	import { chooseTourMode, tourChoice } from './launch';
	import { beginRun, endRun, forgetSavedRun, hasSavedRun, restoreSummary } from './run';
	import TutorialModeDialog from './TutorialModeDialog.svelte';
	import TutorialModeSign from './TutorialModeSign.svelte';
	import TutorialSummary from './TutorialSummary.svelte';
	import { isTourId, TOUR_QUERY_KEY } from './tours';
	import { tutorialViewport } from './viewport';
	import { getLocale } from '$lib/i18n/runtime.svelte';

	let lastParam: string | null = null;
	let resumeChecked = false;

	$effect(() => {
		getLocale();
		refreshTourMessages();
	});

	/** Continues a guide after a reload in the mode it was started in; another session forgets it. */
	function resume(): boolean {
		const saved = readPersistedTour();
		if (!saved) { forgetSavedRun(); return false; }
		if (!saved.real) {
			if (isPracticeSession()) { void startTour(saved.tourId, saved.stepIndex); return true; }
			clearPersistedTour();
			return false;
		}
		if (isPracticeSession() || !hasSavedRun(saved.tourId)) {
			clearPersistedTour();
			forgetSavedRun();
			return false;
		}
		if (!tutorialViewport.current) {
			// No guide on a narrow window, but what it created is not forgotten.
			clearPersistedTour();
			beginRun(saved.tourId, true);
			endRun({ list: true, narrow: true });
			return true;
		}
		void startTour(saved.tourId, saved.stepIndex, true);
		return true;
	}

	/** Practice starts at once in its own tab; a real session chooses the mode first. */
	function open(param: string): void {
		if (!isTourId(param)) return;
		if (isPracticeSession()) { void startTour(param); return; }
		if (tutorialViewport.current && canOfferTour(param)) chooseTourMode(param);
		// The link has done its work: a reload must not ask again.
		const next = new URL($page.url);
		next.searchParams.delete(TOUR_QUERY_KEY);
		next.searchParams.delete('tutorial');
		void goto(`${next.pathname}${next.search}${next.hash}`, { replaceState: true, keepFocus: true, noScroll: true });
	}

	// ?tour=<id> 딥링크 시작 + 새로고침 재개 담당 (시작 버튼은 각 페이지에 있다)
	$effect(() => {
		const param = $page.url.searchParams.get(TOUR_QUERY_KEY);
		// A restored real session is unverified for a moment; permissions decide what may start.
		if (!isPracticeSession() && !($authReady && $auth.token)) return;
		if (!resumeChecked) {
			resumeChecked = true;
			restoreSummary();
			if (!isTourActive() && resume()) {
				lastParam = param;
				return;
			}
		}
		if (param === lastParam) return;
		lastParam = param;
		if (param) open(param);
	});

	// 라우트가 바뀌면 진행 중인 투어를 현재 화면에 다시 앵커링한다.
	afterNavigate(() => {
		if (isTourActive()) refreshTourAnchor();
	});
</script>

<TutorialModeSign />
{#if $tourChoice}<TutorialModeDialog />{/if}
<TutorialSummary />

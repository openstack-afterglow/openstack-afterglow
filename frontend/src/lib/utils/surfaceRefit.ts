import { get } from 'svelte/store';
import { sidebarExpanded } from '$lib/stores/sidebar';

/** 사이드바 접힘 애니메이션(580ms) 동안의 크기 변화까지 같은 원인으로 본다. */
export const REFIT_WINDOW_MS = 800;

/**
 * 그리는 면의 크기가 바뀐 원인이 창 크기 변경이나 사이드바 접기인지 알려 준다.
 * 이 두 경우에는 화면을 다시 맞추고, 그 밖의 크기 변화(상세 패널 등)에는 사용자의 확대·이동을 유지한다.
 * 패널이 자리를 만들려고 접는 것은 사용자의 선택(`chosen`)을 바꾸지 않으므로 여기에 걸리지 않는다.
 */
export function createRefitTrigger() {
	let until = 0;
	const arm = () => { until = performance.now() + REFIT_WINDOW_MS; };
	let shown = get(sidebarExpanded);
	let chosen = sidebarExpanded.chosen();
	const unsubscribe = sidebarExpanded.subscribe((value) => {
		// 1024px 아래에서는 패널이 사이드바를 접지 않으므로 보이는 상태의 변화가 곧 사용자의 조작이다.
		if (value !== shown && (chosen !== sidebarExpanded.chosen() || window.innerWidth < 1024)) arm();
		shown = value;
		chosen = sidebarExpanded.chosen();
	});
	window.addEventListener('resize', arm);
	return {
		get armed() { return performance.now() < until; },
		destroy() {
			window.removeEventListener('resize', arm);
			unsubscribe();
		},
	};
}

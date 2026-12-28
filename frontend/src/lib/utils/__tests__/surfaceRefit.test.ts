import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { sidebarExpanded } from '$lib/stores/sidebar';
import { REFIT_WINDOW_MS, createRefitTrigger } from '../surfaceRefit';

describe('createRefitTrigger', () => {
	let now = 0;
	beforeEach(() => {
		now = 1000;
		vi.spyOn(performance, 'now').mockImplementation(() => now);
		window.innerWidth = 1440;
	});
	afterEach(() => {
		sidebarExpanded.setPaneNeedsRoom(false);
		sidebarExpanded.open();
		vi.restoreAllMocks();
	});

	it('창 크기 변경 뒤 잠깐만 다시 맞춤을 요청한다', () => {
		const trigger = createRefitTrigger();
		expect(trigger.armed).toBe(false);
		window.dispatchEvent(new Event('resize'));
		expect(trigger.armed).toBe(true);
		now += REFIT_WINDOW_MS;
		expect(trigger.armed).toBe(false);
		trigger.destroy();
	});

	it('사용자의 사이드바 접기는 다시 맞추고, 패널이 자리를 만드는 접힘은 맞추지 않는다', () => {
		const trigger = createRefitTrigger();
		sidebarExpanded.setPaneNeedsRoom(true);
		sidebarExpanded.setPaneNeedsRoom(false);
		expect(trigger.armed).toBe(false);
		sidebarExpanded.toggle();
		expect(trigger.armed).toBe(true);
		trigger.destroy();
	});

	it('해제한 뒤에는 반응하지 않는다', () => {
		const trigger = createRefitTrigger();
		trigger.destroy();
		window.dispatchEvent(new Event('resize'));
		expect(trigger.armed).toBe(false);
	});
});

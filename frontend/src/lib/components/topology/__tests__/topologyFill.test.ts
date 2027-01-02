// 작업 영역을 채우는 토폴로지: 레인 폭 분배와 바닥글 범례 팝오버.
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import TopologyFrame from '../TopologyFrame.svelte';
import { LANE_MAX_W, LANE_W, SIDEBAR_W, fitLaneWidth } from '../topologyHelpers';

const snippet = (html: string) => createRawSnippet(() => ({ render: () => html }));

afterEach(cleanup);

describe('fitLaneWidth', () => {
	it('남는 폭을 레인에 나눠 주고 최소·최대 폭을 지킨다', () => {
		expect(fitLaneWidth(0, SIDEBAR_W, 5)).toBe(LANE_W);
		expect(fitLaneWidth(1896, SIDEBAR_W, 5)).toBe(300);
		expect(fitLaneWidth(800, SIDEBAR_W, 8)).toBe(LANE_W);
		expect(fitLaneWidth(3000, SIDEBAR_W, 2)).toBe(LANE_MAX_W);
	});
});

describe('TopologyFrame', () => {
	it('범례는 버튼으로 여닫고 Escape·바깥 누름으로 닫는다', async () => {
		const { container, getByRole } = render(TopologyFrame, {
			children: snippet('<p>surface</p>'),
			summary: snippet('<span>networks 3</span>'),
			legend: snippet('<span>legend body</span>'),
		});
		expect(container.querySelector('[data-topology-work]')?.textContent).toContain('surface');
		const popover = container.querySelector<HTMLElement>('.popover')!;
		const toggle = getByRole('button');
		expect(popover.hidden).toBe(true);
		await fireEvent.click(toggle);
		expect(popover.hidden).toBe(false);
		expect(toggle.getAttribute('aria-expanded')).toBe('true');
		await fireEvent.keyDown(window, { key: 'Escape' });
		expect(popover.hidden).toBe(true);
		expect(document.activeElement).toBe(toggle);
		await fireEvent.click(toggle);
		await fireEvent.pointerDown(document.body);
		expect(popover.hidden).toBe(true);
	});

	it('범례가 없으면 버튼을 만들지 않는다', () => {
		const { queryByRole } = render(TopologyFrame, { children: snippet('<p>surface</p>'), summary: snippet('<span>0</span>') });
		expect(queryByRole('button')).toBeNull();
	});
});

import { fireEvent, render, screen } from '@testing-library/svelte';
import { tick } from 'svelte';
import { writable } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { UploadJob } from '$lib/stores/uploadQueue';

const actions = vi.hoisted(() => ({ cancel: vi.fn(), remove: vi.fn() }));
const jobs = writable<UploadJob[]>([]);
vi.mock('$lib/stores/uploadQueue', () => ({
	uploadQueue: { subscribe: (run: (jobs: UploadJob[]) => void) => jobs.subscribe(run), ...actions }
}));
import OperationDock from '../OperationDock.svelte';

const job: UploadJob = {
	id: 'upload-1', name: 'report.csv', kind: 'object', containerName: 'bucket', prefix: '',
	status: 'uploading', loaded: 0, total: 100, startTime: Date.now()
};

beforeEach(() => {
	jobs.set([{ ...job }]);
	vi.clearAllMocks();
});

describe('upload card', () => {
	it('is indeterminate before bytes move and stops active motion on each terminal outcome', async () => {
		render(OperationDock);
		await tick();
		const track = screen.getByRole('progressbar', { name: 'report.csv 업로드 진행률' });
		expect(track.getAttribute('aria-valuenow')).toBeNull();
		expect(track.getAttribute('aria-valuetext')).toBe('업로드 준비 중');
		expect(screen.getByRole('status').textContent).toBe('1개 업로드 중');

		jobs.set([{ ...job, loaded: 40 }]);
		await tick();
		expect(track.getAttribute('aria-valuenow')).toBe('40');
		expect(track.getAttribute('data-active')).toBe('true');

		for (const [status, tone, label] of [['success', 'success', '완료'], ['error', 'danger', '오류'], ['canceled', 'neutral', '취소됨']] as const) {
			jobs.set([{ ...job, loaded: 40, status }]);
			await tick();
			expect(track.getAttribute('data-active')).toBeNull();
			expect(track.getAttribute('data-tone')).toBe(tone);
			expect(track.getAttribute('aria-valuetext')).toBe(label);
			expect(screen.queryByText('1개 업로드 중')).toBeNull();
		}
	});

	it('preserves job rows while collapsed and retains cancel/remove actions and unload protection', async () => {
		render(OperationDock);
		await tick();
		await fireEvent.click(screen.getByRole('button', { name: '접기' }));
		expect(screen.queryByRole('progressbar')).toBeNull();
		expect(screen.getByText(/report\.csv · 0 B/)).toBeTruthy();
		expect(screen.getByRole('status').textContent).toBe('1개 업로드 중');
		// A running upload can be cancelled but not put away.
		expect(screen.queryByRole('button', { name: /^닫기/ })).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '펼치기' }));
		await fireEvent.click(screen.getByRole('button', { name: 'report.csv 업로드 취소' }));
		expect(actions.cancel).toHaveBeenCalledWith('upload-1');
		const unloading = new Event('beforeunload', { cancelable: true });
		window.dispatchEvent(unloading);
		expect(unloading.defaultPrevented).toBe(true);
		jobs.set([{ ...job, status: 'success', loaded: 100 }]);
		await tick();
		await fireEvent.click(screen.getByRole('button', { name: 'report.csv 업로드 결과 닫기' }));
		expect(actions.remove).toHaveBeenCalledWith('upload-1');
		const completedUnload = new Event('beforeunload', { cancelable: true });
		window.dispatchEvent(completedUnload);
		expect(completedUnload.defaultPrevented).toBe(false);
	});

	it('shows nothing where uploads do not belong', async () => {
		const { container } = render(OperationDock, { uploads: false });
		await tick();
		expect(container.querySelector('article')).toBeNull();
	});

	it('puts several files into one card and closes the finished ones together', async () => {
		jobs.set([{ ...job, status: 'success', loaded: 100 }, { ...job, id: 'upload-2', name: 'second.csv', status: 'error', error: 'quota exceeded' }]);
		render(OperationDock);
		await tick();
		expect(screen.getAllByRole('article')).toHaveLength(1);
		expect(screen.getByText('quota exceeded')).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: /^닫기/ }));
		expect(actions.remove.mock.calls.map(([id]) => id)).toEqual(['upload-1', 'upload-2']);
	});
});

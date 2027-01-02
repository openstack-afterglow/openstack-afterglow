import { grantLumen, pendingLumen, refreshLumenAuth, setVerifiedLumenActor } from './lumenPermissionFixture';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { authReady, projectSwitching } from '$lib/stores/auth';
import { takeAudioTranscript } from '$lib/api/audioChatHandoff';
import type * as AudioModule from '$lib/api/audioStudio';
import AudioStudio from '../AudioStudio.svelte';
import { t } from '$lib/i18n/ns/chat-studio';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { tick } from 'svelte';
import * as experience from '$lib/utils/experience';
import { captureFlowExperience, type CapturedFlowExperience } from '$lib/stores/__tests__/experienceFlowHarness';

const calls = vi.hoisted(() => ({ models: vi.fn(), capabilities: vi.fn(), speech: vi.fn(), upload: vi.fn(), transcribe: vi.fn(), goto: vi.fn() }));
const realtime = vi.hoisted(() => ({ models: vi.fn(), capabilities: vi.fn(), createSession: vi.fn(), connect: vi.fn() }));
const location = vi.hoisted(() => ({ url: new URL('http://localhost/dashboard/chat/audio') }));
vi.mock('$app/navigation', () => ({ goto: calls.goto }));
vi.mock('$app/state', () => ({ page: { data: {}, state: {}, get url() { return location.url; } } }));
vi.mock('$lib/api/realtimeVoice', async (original) => ({ ...await original<typeof import('$lib/api/realtimeVoice')>(), realtimeVoiceApi: realtime }));
vi.mock('$lib/api/audioStudio', async (original) => ({ ...await original<typeof AudioModule>(), audioStudioApi: calls }));
const gate = (feature: 'audio_output' | 'audio_input', pricing_available = true) => ({ feature_gates: { [feature]: { available: true, mode: 'native', pricing_available, reason_code: null } } });
const model = (kind: 'tts' | 'stt', pricing = true) => ({ id: kind === 'tts' ? 17 : 19, model_kind: kind, model_name: kind, display_name: kind === 'tts' ? 'Speech model' : 'Transcription model', provider_api_key_configured: true, capabilities: gate(kind === 'tts' ? 'audio_output' : 'audio_input', pricing) });
const user = (projectId: string) => ({ token: 'token', accessExpiresAt: null, userId: 'owner', username: 'tester', projectId, projectName: projectId, availableProjects: [], roles: [], isSystemAdmin: false, federated: false, domainId: 'domain-1', domainName: 'Domain', identityDomainId: 'domain-1', identityDomainName: 'Domain', isDomainManager: false });
const capability = (kind: 'tts' | 'stt', id: number, timestamps = true) => ({
	model_id: id,
	model_kind: kind,
	model_capabilities: gate(kind === 'tts' ? 'audio_output' : 'audio_input'),
	...(kind === 'tts' ? { available_voices: ['alloy', 'nova'], available_formats: ['mp3', 'wav'] } : { available_timestamp_granularities: timestamps ? ['segment'] : [] })
});
const timed = { text: '인식된 문장 둘째 문장', segments: [{ start: 1.2, end: 3.8, text: '인식된 문장' }, { start: 4.1, end: 6.5, text: '둘째 문장' }] };
let created: Array<{ url: string; blob: Blob }> = [];
const blobAt = (url: string | null) => created.find((item) => item.url === url)?.blob as Blob;
const readBlob = (blob: Blob) => new Promise<string>((resolve, reject) => {
	const reader = new FileReader();
	reader.onload = () => resolve(String(reader.result));
	reader.onerror = () => reject(reader.error);
	reader.readAsText(blob);
});
// One picker lists every voice model; choosing a row opens the workspace of its kind.
async function pickModel(id: number) {
	const picker = screen.getByLabelText(t('audioStudio.voiceModel'));
	await waitFor(() => expect(picker.querySelector(`option[value="${id}"]`)).not.toBeNull());
	await fireEvent.change(picker, { target: { value: String(id) } });
}
async function openStt() {
	await pickModel(19);
	await screen.findByText('음성 인식 경로와 가격이 준비되었습니다.');
}
// Row IDs are unique across kinds, so the alternate row differs per kind.
const otherId = (kind: 'tts' | 'stt') => kind === 'tts' ? 29 : 31;
const withOther = async (requested: 'tts' | 'stt') => [model(requested), { ...model(requested), id: otherId(requested), display_name: 'Other audio model' }];
async function chooseAudio(file: File) {
	await fireEvent.change(screen.getByLabelText('음성 파일 선택'), { target: { files: [file] } });
	await screen.findByText('검사된 입력: voice.wav');
}

const readCases = [
	{ read: 'models', kind: 'tts', step: 0 },
	{ read: 'models', kind: 'stt', step: 1 },
	{ read: 'capabilities', kind: 'tts', step: 2 },
	{ read: 'capabilities', kind: 'stt', step: 3 }
] as const;
function deferRead(read: 'models' | 'capabilities', kind: 'tts' | 'stt') {
	const pending = Promise.withResolvers<never>();
	let deferred = false;
	if (read === 'models') calls.models.mockImplementation(async (requested: 'tts' | 'stt') => {
		if (requested === kind && !deferred) { deferred = true; return pending.promise; }
		return [model(requested)];
	});
	else calls.capabilities.mockImplementation(async (requested: 'tts' | 'stt', id: number) => {
		if (requested === kind && !deferred) { deferred = true; return pending.promise; }
		return capability(requested, id);
	});
	return pending;
}
function readContext(read: 'models' | 'capabilities', kind: 'tts' | 'stt') {
	const call = calls[read].mock.calls.find(([requested]) => requested === kind)!;
	return (call[read === 'models' ? 1 : 2] as AudioModule.AudioScope).experience!;
}
function spanEvents(captured: CapturedFlowExperience, context: experience.ExperienceContext) {
	return captured.events.filter((event) => 'span_id' in event && event.span_id === context.spanId);
}

beforeEach(() => {
	vi.clearAllMocks();
	created = [];
	setVerifiedLumenActor(user('project-1'));
	calls.models.mockImplementation(async (kind: 'tts' | 'stt') => [model(kind)]);
	calls.capabilities.mockImplementation(async (kind: 'tts' | 'stt', id: number) => capability(kind, id));
	calls.speech.mockResolvedValue(new Blob(['FAKE-AUDIO-BYTES'], { type: 'audio/mpeg' }));
	calls.upload.mockResolvedValue({ id: 'scanned-asset', name: 'voice.wav', mime_type: 'audio/wav' });
	calls.transcribe.mockResolvedValue(timed);
	location.url = new URL('http://localhost/dashboard/chat/audio');
	realtime.models.mockResolvedValue([{ id: 23, model_kind: 'realtime', model_name: 'gpt-realtime-2.1', display_name: 'gpt-realtime-2.1', provider_api_key_configured: true, capabilities: {} }]);
	realtime.capabilities.mockResolvedValue({ model_id: 23, model_kind: 'realtime', model_capabilities: {}, available_voices: ['alloy'], default_voice: 'alloy', input_sample_rate_hz: 24000, output_sample_rate_hz: 24000, max_duration_seconds: 900, realtime_kind: 'conversation' });
	vi.stubGlobal('URL', Object.assign(class extends URL {}, {
		createObjectURL: vi.fn((blob: Blob) => { const url = `blob:audio-${created.length + 1}`; created.push({ url, blob }); return url; }),
		revokeObjectURL: vi.fn()
	}));
	vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
});
// Unmount while media/URL stubs are active: teardown pauses players and revokes object URLs.
afterEach(() => { cleanup(); initLocale('ko'); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('Audio Studio', () => {
	it.each(readCases)('commits the mounted $kind $read error without serializing raw error or draft', async ({ read, kind, step }) => {
		const pending = deferRead(read, kind);
		const captured = captureFlowExperience('/dashboard/chat/audio', () => user('project-1'));
		const view = render(AudioStudio);
		try {
			await waitFor(() => expect(calls[read]).toHaveBeenCalledWith(kind, ...(read === 'models' ? [expect.anything()] : [expect.any(Number), expect.anything()])));
			const context = readContext(read, kind);
			await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'PRIVATE-AUDIO-DRAFT-CANARY' } });
			pending.reject(new Error('PRIVATE-AUDIO-READ-ERROR-CANARY'));
			await screen.findByText('PRIVATE-AUDIO-READ-ERROR-CANARY');
			await tick();
			await captured.flush();
			const events = spanEvents(captured, context);
			expect(events.map((event) => event.event_type)).toEqual(['view.state_changed', 'view.state_changed', 'result.applied', 'result.committed']);
			expect(events.map((event) => event.payload)).toEqual([{ state: 'loading', step }, { state: 'error', step }, { stage: 'state' }, { stage: 'dom' }]);
			expect(JSON.stringify(captured.events)).not.toMatch(/PRIVATE-AUDIO-(?:DRAFT|READ-ERROR)-CANARY/);
			expect(calls[read].mock.calls.filter(([requested]) => requested === kind)).toHaveLength(1);
			expect(calls.speech).not.toHaveBeenCalled();
			expect(calls.upload).not.toHaveBeenCalled();
			expect(calls.transcribe).not.toHaveBeenCalled();
		} finally { view.unmount(); captured.collector.destroy(); }
	});

	describe.each(readCases)('$kind $read error ownership', ({ read, kind }) => {
		it.each(['project', 'user', 'unmount'] as const)('ignores a failed response after %s', async (transition) => {
			const pending = deferRead(read, kind);
			// Keep the collector owner fixed: the component fence must reject the old read itself.
			const captured = captureFlowExperience('/dashboard/chat/audio', () => user('project-1'));
			const view = render(AudioStudio);
			try {
				await waitFor(() => expect(calls[read].mock.calls.some(([requested]) => requested === kind)).toBe(true));
				const context = readContext(read, kind);
				if (transition === 'unmount') view.unmount();
				else {
					setVerifiedLumenActor(transition === 'project' ? user('project-2') : { ...user('project-1'), userId: 'other-owner' });
					await tick();
				}
				pending.reject(new Error('PRIVATE-STALE-AUDIO-ERROR'));
				await tick();
				await tick();
				await captured.flush();
				expect(spanEvents(captured, context).map((event) => event.event_type)).toEqual(['view.state_changed']);
				expect(screen.queryByText('PRIVATE-STALE-AUDIO-ERROR')).toBeNull();
			} finally { if (transition !== 'unmount') view.unmount(); captured.collector.destroy(); }
		});

		it.each(['project', 'user', 'unmount'] as const)('does not commit an applied error when %s occurs before the DOM tick', async (transition) => {
			const pending = deferRead(read, kind);
			const captured = captureFlowExperience('/dashboard/chat/audio', () => user('project-1'));
			const view = render(AudioStudio);
			let unmounted = false;
			const apply = experience.experienceApplied;
			try {
				await waitFor(() => expect(calls[read].mock.calls.some(([requested]) => requested === kind)).toBe(true));
				const context = readContext(read, kind);
				vi.spyOn(experience, 'experienceApplied').mockImplementation((candidate, ...args) => {
					const result = apply(candidate, ...args);
					if (candidate === context) {
						if (transition === 'unmount') { view.unmount(); unmounted = true; }
						else setVerifiedLumenActor(transition === 'project' ? user('project-2') : { ...user('project-1'), userId: 'other-owner' });
					}
					return result;
				});
				pending.reject(new Error('PRIVATE-APPLIED-AUDIO-ERROR'));
				await tick();
				await tick();
				await captured.flush();
				const events = spanEvents(captured, context);
				expect(events.map((event) => event.event_type)).toEqual(['view.state_changed', 'view.state_changed', 'result.applied', 'result.discarded']);
				expect(events.at(-1)?.payload).toEqual({ stage: 'dom', reason: 'stale' });
			} finally { if (!unmounted) view.unmount(); captured.collector.destroy(); }
		});
	});

	it.each(['tts', 'stt'] as const)('does not apply an obsolete %s capability error after selecting another model', async (kind) => {
		const pending = deferRead('capabilities', kind);
		calls.models.mockImplementation(withOther);
		calls.capabilities.mockImplementation(async (requested: 'tts' | 'stt', id: number) => requested === kind && id !== otherId(kind) ? pending.promise : capability(requested, id));
		const captured = captureFlowExperience('/dashboard/chat/audio', () => user('project-1'));
		const view = render(AudioStudio);
		try {
			if (kind === 'stt') await pickModel(19);
			await waitFor(() => expect(calls.capabilities.mock.calls.some(([requested]) => requested === kind)).toBe(true));
			const context = readContext('capabilities', kind);
			await pickModel(otherId(kind));
			await waitFor(() => expect(calls.capabilities).toHaveBeenCalledWith(kind, otherId(kind), expect.anything()));
			pending.reject(new Error('PRIVATE-OBSOLETE-AUDIO-ERROR'));
			await tick();
			await tick();
			await captured.flush();
			expect(spanEvents(captured, context).map((event) => event.event_type)).toEqual(['view.state_changed']);
			expect(screen.queryByText('PRIVATE-OBSOLETE-AUDIO-ERROR')).toBeNull();
		} finally { view.unmount(); captured.collector.destroy(); }
	});

	it.each(['tts', 'stt'] as const)('rejects the first %s capability failure after A→B→A has committed the newer A read', async (kind) => {
		const pending = Promise.withResolvers<AudioModule.AudioCapabilities>();
		const firstModel = model(kind);
		calls.models.mockImplementation(withOther);
		let firstRead = true;
		calls.capabilities.mockImplementation(async (requested: 'tts' | 'stt', id: number) => {
			if (requested === kind && id === firstModel.id && firstRead) { firstRead = false; return pending.promise; }
			return capability(requested, id);
		});
		const captured = captureFlowExperience('/dashboard/chat/audio', () => user('project-1'));
		const view = render(AudioStudio);
		try {
			if (kind === 'stt') await pickModel(firstModel.id);
			await waitFor(() => expect(calls.capabilities).toHaveBeenCalledWith(kind, firstModel.id, expect.anything()));
			const staleContext = readContext('capabilities', kind);
			await pickModel(otherId(kind));
			await waitFor(() => expect(calls.capabilities).toHaveBeenCalledWith(kind, otherId(kind), expect.anything()));
			await pickModel(firstModel.id);
			await waitFor(() => expect(calls.capabilities.mock.calls.filter(([requested, id]) => requested === kind && id === firstModel.id)).toHaveLength(2));
			await screen.findByText(t(kind === 'tts' ? 'audioStudio.speechReady' : 'audioStudio.transcriptionReady'));
			await tick();
			const currentCall = calls.capabilities.mock.calls.filter(([requested, id]) => requested === kind && id === firstModel.id).at(-1)!;
			const currentContext = (currentCall[2] as AudioModule.AudioScope).experience!;
			pending.reject(new Error('PRIVATE-ABA-AUDIO-ERROR'));
			await tick();
			await tick();
			await captured.flush();
			expect(spanEvents(captured, currentContext).map((event) => event.event_type)).toEqual(['view.state_changed', 'view.state_changed', 'result.applied', 'result.committed']);
			expect(spanEvents(captured, staleContext).map((event) => event.event_type)).toEqual(['view.state_changed']);
			expect(screen.queryByText('PRIVATE-ABA-AUDIO-ERROR')).toBeNull();
			expect(screen.getByText(t(kind === 'tts' ? 'audioStudio.speechReady' : 'audioStudio.transcriptionReady'))).toBeTruthy();
		} finally { view.unmount(); captured.collector.destroy(); }
	});

	it('denies speech generation without the independent audio leaf', async () => {
		grantLumen('lumen-chat_user', 'lumen-images_user');
		render(AudioStudio);
		await fireEvent.click(screen.getByRole('button', { name: '음성 생성' }));
		expect(calls.speech).not.toHaveBeenCalled();
		expect(calls.models).not.toHaveBeenCalled();
	});
	it.each(['', 'permission lookup failed'])('preserves speech, scanned input and transcript across same-actor refresh (%s)', async (permissionError) => {
		render(AudioStudio);
		await screen.findByText(t('audioStudio.speechReady'));
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Keep my draft' } });
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.generateSpeech') }));
		const speechUrl = (await screen.findByRole('link', { name: t('audioStudio.downloadSpeech') })).getAttribute('href');
		await openStt();
		await chooseAudio(new File(['audio'], 'voice.wav', { type: 'audio/wav' }));
		const sourceUrl = screen.getByLabelText(t('audioStudio.previewSource', { name: 'voice.wav' })).getAttribute('src');
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		const transcriptUrl = (await screen.findByRole('link', { name: t('audioStudio.downloadText') })).getAttribute('href');
		pendingLumen(permissionError);
		refreshLumenAuth('refreshed-token');
		await waitFor(() => expect(screen.getByRole('button', { name: t('audioStudio.convertToText') }).hasAttribute('disabled')).toBe(true));
		expect(screen.getByLabelText(t('audioStudio.chooseFile')).hasAttribute('disabled')).toBe(true);
		expect(screen.queryByRole('link', { name: t('audioStudio.downloadText') })).toBeNull();
		expect(URL.revokeObjectURL).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		expect(calls.transcribe).toHaveBeenCalledTimes(1);
		grantLumen('lumen-audio_user', 'lumen-assets_editor', 'lumen-chat_user');
		expect((await screen.findByRole('link', { name: t('audioStudio.downloadText') })).getAttribute('href')).toBe(transcriptUrl);
		expect(screen.getByLabelText(t('audioStudio.previewSource', { name: 'voice.wav' })).getAttribute('src')).toBe(sourceUrl);
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		await waitFor(() => expect(calls.transcribe).toHaveBeenLastCalledWith(expect.anything(), { token: 'refreshed-token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal)));
		await pickModel(17);
		expect(screen.getByRole('link', { name: t('audioStudio.downloadSpeech') }).getAttribute('href')).toBe(speechUrl);
		expect((screen.getByRole('textbox', { name: /읽을 텍스트/ }) as HTMLTextAreaElement).value).toBe('Keep my draft');
		expect(calls.models).toHaveBeenCalledTimes(2);
		expect(calls.capabilities).toHaveBeenCalledTimes(2);
	});

	it('preserves an in-flight upload across refresh and does not publish a new speech response while pending', async () => {
		const upload = Promise.withResolvers<{ id: string; name: string }>();
		calls.upload.mockReturnValueOnce(upload.promise);
		render(AudioStudio);
		await openStt();
		await fireEvent.change(screen.getByLabelText(t('audioStudio.chooseFile')), { target: { files: [new File(['audio'], 'voice.wav', { type: 'audio/wav' })] } });
		const signal: AbortSignal = calls.upload.mock.calls[0][2];
		pendingLumen();
		refreshLumenAuth('refreshed-token');
		await waitFor(() => expect(screen.getByLabelText(t('audioStudio.chooseFile')).hasAttribute('disabled')).toBe(true));
		expect(signal.aborted).toBe(false);
		expect(URL.revokeObjectURL).not.toHaveBeenCalled();
		grantLumen('lumen-audio_user', 'lumen-assets_editor');
		upload.resolve({ id: 'scanned-asset', name: 'voice.wav' });
		await screen.findByText(t('audioStudio.scannedInput', { name: 'voice.wav' }));
		await pickModel(17);
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello' } });
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.generateSpeech') }));
		const original = (await screen.findByRole('link', { name: t('audioStudio.downloadSpeech') })).getAttribute('href');
		const speech = Promise.withResolvers<Blob>();
		calls.speech.mockReturnValueOnce(speech.promise);
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.generateSpeech') }));
		pendingLumen();
		speech.resolve(new Blob(['unpublished']));
		await speech.promise;
		await waitFor(() => expect(screen.queryByRole('link', { name: t('audioStudio.downloadSpeech') })).toBeNull());
		grantLumen('lumen-audio_user', 'lumen-assets_editor');
		expect((await screen.findByRole('link', { name: t('audioStudio.downloadSpeech') })).getAttribute('href')).toBe(original);
		expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(original);
	});

	it.each(['revocation', 'project', 'user', 'logout', 'switching'] as const)('releases generated speech immediately on %s', async (transition) => {
		render(AudioStudio);
		await screen.findByText(t('audioStudio.speechReady'));
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello' } });
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.generateSpeech') }));
		const url = (await screen.findByRole('link', { name: t('audioStudio.downloadSpeech') })).getAttribute('href');
		if (transition === 'revocation') grantLumen('lumen-assets_editor', 'lumen-chat_user');
		else if (transition === 'project') setVerifiedLumenActor(user('project-2'));
		else if (transition === 'user') setVerifiedLumenActor({ ...user('project-1'), userId: 'another-user' });
		else if (transition === 'logout') authReady.set(false);
		else projectSwitching.set(true);
		await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith(url));
		expect(screen.queryByRole('link', { name: t('audioStudio.downloadSpeech') })).toBeNull();
	});

	it('releases scanned input and transcript on assets revocation without discarding generated speech', async () => {
		render(AudioStudio);
		await screen.findByText(t('audioStudio.speechReady'));
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello' } });
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.generateSpeech') }));
		const speech = (await screen.findByRole('link', { name: t('audioStudio.downloadSpeech') })).getAttribute('href');
		await openStt();
		await chooseAudio(new File(['audio'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		const transcript = (await screen.findByRole('link', { name: t('audioStudio.downloadText') })).getAttribute('href');
		grantLumen('lumen-audio_user', 'lumen-chat_user');
		await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith(transcript));
		expect(screen.queryByRole('link', { name: t('audioStudio.downloadText') })).toBeNull();
		await pickModel(17);
		expect(screen.getByRole('link', { name: t('audioStudio.downloadSpeech') }).getAttribute('href')).toBe(speech);
		expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(speech);
	});

	it.each(['restore', 'revoke'] as const)('keeps recording and local stop reachable while pending, then %s', async (resolution) => {
		const track = { stop: vi.fn() };
		vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { mediaDevices: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [track] }) } }));
		vi.stubGlobal('MediaRecorder', class {
			static isTypeSupported = () => true;
			mimeType = 'audio/webm';
			state = 'inactive';
			ondataavailable: ((event: { data: Blob }) => void) | null = null;
			onstop: (() => void) | null = null;
			start() { this.state = 'recording'; }
			stop() { this.ondataavailable?.({ data: new Blob(['recorded bytes']) }); this.state = 'inactive'; this.onstop?.(); }
		});
		render(AudioStudio);
		await openStt();
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.recordMicrophone') }));
		await screen.findByText(t('audioStudio.recordingStatus'));
		pendingLumen();
		refreshLumenAuth('refreshed-token');
		const stop = await screen.findByRole('button', { name: t('audioStudio.stopRecording') });
		expect(stop.hasAttribute('disabled')).toBe(false);
		expect(track.stop).not.toHaveBeenCalled();
		if (resolution === 'restore') {
			await fireEvent.click(stop);
			expect(track.stop).toHaveBeenCalled();
			expect(calls.upload).not.toHaveBeenCalled();
			grantLumen('lumen-audio_user', 'lumen-assets_editor');
			await waitFor(() => expect(calls.upload).toHaveBeenCalledWith(expect.any(File), { token: 'refreshed-token', projectId: 'project-1' }, expect.any(AbortSignal)));
			expect((calls.upload.mock.calls[0][0] as File).size).toBe(14);
		} else {
			grantLumen('lumen-audio_user');
			await waitFor(() => expect(track.stop).toHaveBeenCalled());
			expect(calls.upload).not.toHaveBeenCalled();
			expect(screen.queryByRole('button', { name: t('audioStudio.stopRecording') })).toBeNull();
		}
	});
	it('retains the existing transcript but refuses a response settled during pending permissions, then clears source results on project change', async () => {
		render(AudioStudio);
		await openStt();
		await chooseAudio(new File(['audio'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		const url = (await screen.findByRole('link', { name: t('audioStudio.downloadText') })).getAttribute('href');
		const pending = Promise.withResolvers<typeof timed>();
		calls.transcribe.mockReturnValueOnce(pending.promise);
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		pendingLumen();
		pending.resolve({ text: 'unpublished transcript', segments: [] });
		await pending.promise;
		await screen.findByRole('button', { name: t('audioStudio.convertToText') });
		await waitFor(() => expect(screen.queryByRole('link', { name: t('audioStudio.downloadText') })).toBeNull());
		expect(screen.queryByText('unpublished transcript')).toBeNull();
		expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(url);
		grantLumen('lumen-audio_user', 'lumen-assets_editor');
		expect((await screen.findByRole('link', { name: t('audioStudio.downloadText') })).getAttribute('href')).toBe(url);
		expect(screen.queryByText('unpublished transcript')).toBeNull();
		expect(await readBlob(blobAt(url))).toContain('둘째 문장');
		expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(url);
		setVerifiedLumenActor(user('project-2'));
		await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith(url));
		expect(screen.queryByText('둘째 문장')).toBeNull();
		expect(screen.queryByLabelText(t('audioStudio.previewSource', { name: 'voice.wav' }))).toBeNull();
	});

	it('aborts and releases an in-flight transcription immediately when its source assets leaf is revoked', async () => {
		const pending = Promise.withResolvers<typeof timed>();
		calls.transcribe.mockReturnValueOnce(pending.promise);
		render(AudioStudio);
		await openStt();
		await chooseAudio(new File(['audio'], 'voice.wav', { type: 'audio/wav' }));
		const source = screen.getByLabelText(t('audioStudio.previewSource', { name: 'voice.wav' })).getAttribute('src');
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		const signal: AbortSignal = calls.transcribe.mock.calls[0][3];
		grantLumen('lumen-audio_user');
		await waitFor(() => expect(signal.aborted).toBe(true));
		expect(URL.revokeObjectURL).toHaveBeenCalledWith(source);
		expect(screen.queryByText(t('audioStudio.processingAudio'))).toBeNull();
		pending.resolve(timed);
		await pending.promise;
		expect(screen.queryByRole('link', { name: t('audioStudio.downloadText') })).toBeNull();
	});
	it('translates the active audio flow without changing language, native model IDs or transcript handoff', async () => {
		render(AudioStudio);
		await openStt();
		await chooseAudio(new File(['FAKE-WAV'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.input(screen.getByLabelText(t('audioStudio.languageCode')), { target: { value: 'ja' } });
		initLocale('en');
		await screen.findByLabelText(t('audioStudio.voiceModel'));
		expect((screen.getByLabelText(t('audioStudio.languageCode')) as HTMLInputElement).value).toBe('ja');
		expect((screen.getByRole('switch', { name: t('audioStudio.timestamps') }) as HTMLInputElement).checked).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.convertToText') }));
		await screen.findByText('둘째 문장');
		expect(calls.transcribe.mock.calls[0][0]).toEqual({ model_id: '19', model_row_id: 19, input_asset_id: 'scanned-asset', language: 'ja', timestamp_granularities: ['segment'] });
		const srt = screen.getByRole('link', { name: t('audioStudio.downloadSrt') });
		expect(await readBlob(blobAt(srt.getAttribute('href')))).toContain('00:00:01,200 --> 00:00:03,800\n인식된 문장');
		await fireEvent.click(screen.getByRole('button', { name: t('audioStudio.insertIntoChat') }));
		expect(takeAudioTranscript('owner', 'project-1')).toBe(timed.text);
	});

	it('announces speech generation only while the request is in flight', async () => {
		const pending = Promise.withResolvers<Blob>();
		calls.speech.mockReturnValueOnce(pending.promise);
		render(AudioStudio);
		await screen.findByText('음성 생성 경로와 가격이 준비되었습니다.');
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello' } });
		await fireEvent.click(screen.getByRole('button', { name: '음성 생성' }));
		expect(screen.getAllByRole('status').some((status) => status.textContent?.trim() === t('audioStudio.speechGenerating'))).toBe(true);
		pending.resolve(new Blob(['audio'], { type: 'audio/mpeg' }));
		await screen.findByRole('link', { name: '음성 다운로드' });
		expect(screen.getAllByRole('status').some((status) => status.textContent?.trim() === t('audioStudio.speechGenerating'))).toBe(false);
	});

	it('plays real Blob bytes, keeps them across mode switches, reuses an ambiguous speech intent and revokes playback on owner switch', async () => {
		calls.speech.mockRejectedValueOnce(new Error('lost response'));
		const view = render(AudioStudio);
		await screen.findByText('음성 생성 경로와 가격이 준비되었습니다.');
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello world' } });
		await fireEvent.click(screen.getByRole('radio', { name: 'nova' }));
		await fireEvent.change(screen.getByLabelText('출력 형식'), { target: { value: 'wav' } });
		await fireEvent.click(screen.getByRole('button', { name: '음성 생성' }));
		await screen.findByText('lost response');
		await fireEvent.click(screen.getByRole('button', { name: '음성 생성' }));
		const link = await screen.findByRole('link', { name: '음성 다운로드' });
		const speechUrl = link.getAttribute('href');
		expect(blobAt(speechUrl).size).toBe(16);
		expect(link.getAttribute('download')).toBe('speech.wav');
		expect(screen.getByLabelText('생성된 음성').getAttribute('src')).toBe(speechUrl);
		expect(calls.speech.mock.calls[0][0]).toMatchObject({ model_id: '17', model_row_id: 17, input: 'Hello world', voice: 'nova', response_format: 'wav' });
		expect(calls.speech.mock.calls[1][2]).toBe(calls.speech.mock.calls[0][2]);
		expect(calls.speech.mock.calls[1][2]).toMatch(/^[0-9a-f-]{36}$/);
		await pickModel(19);
		expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
		expect(screen.queryByRole('link', { name: '음성 다운로드' })).toBeNull();
		await pickModel(17);
		expect(screen.getByRole('link', { name: '음성 다운로드' }).getAttribute('href')).toBe(speechUrl);
		expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(speechUrl);
		setVerifiedLumenActor(user('project-2'));
		await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith(speechUrl));
		expect(screen.queryByRole('link', { name: '음성 다운로드' })).toBeNull();
		view.unmount();
	});

	it('uses the selected Gemini model voice and WAV-only format from capabilities', async () => {
		calls.models.mockImplementation(async (kind: 'tts' | 'stt') => kind === 'tts'
			? [{ ...model('tts'), provider_id: 1, provider: 'OpenAI' }, { ...model('tts'), id: 18, provider_id: 2, provider: 'Gemini' }]
			: [model('stt')]);
		calls.capabilities.mockImplementation(async (kind: 'tts' | 'stt', id: number) => kind === 'tts' && id === 18 ? { ...capability(kind, id), available_voices: ['Puck', 'Zephyr'], available_formats: ['wav'] } : capability(kind, id));
		render(AudioStudio);
		await screen.findByText('음성 생성 경로와 가격이 준비되었습니다.');
		await fireEvent.change(screen.getByRole('combobox', { name: t('modelPicker.providers') }), { target: { value: '2' } });
		expect(screen.getByLabelText('음성 모델')).toHaveProperty('value', '');
		expect(screen.queryByRole('radio', { name: 'alloy' })).toBeNull();
		await fireEvent.change(screen.getByLabelText('음성 모델'), { target: { value: '18' } });
		await waitFor(() => expect((screen.getByRole('radio', { name: 'Puck' }) as HTMLInputElement).checked).toBe(true));
		expect(screen.queryByRole('radio', { name: 'alloy' })).toBeNull();
		expect((screen.getByLabelText('출력 형식') as HTMLSelectElement).value).toBe('wav');
		expect(screen.getByRole('radio', { name: 'Zephyr' })).toBeTruthy();
		expect(screen.queryByRole('option', { name: 'MP3' })).toBeNull();
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello Gemini' } });
		await fireEvent.click(screen.getByRole('button', { name: '음성 생성' }));
		await waitFor(() => expect(calls.speech).toHaveBeenCalledWith({ model_id: '18', model_row_id: 18, input: 'Hello Gemini', voice: 'Puck', response_format: 'wav' }, { token: 'token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal)));
	});

	it('keeps an uploaded source and submits the exact STT row after switching providers', async () => {
		calls.models.mockImplementation(async (kind: 'tts' | 'stt') => kind === 'stt'
			? [{ ...model('stt'), provider_id: 1, provider: 'OpenAI' }, { ...model('stt'), id: 29, provider_id: 2, provider: 'Second OpenAI account' }]
			: [{ ...model('tts'), provider_id: 1, provider: 'OpenAI' }]);
		render(AudioStudio);
		await openStt();
		await chooseAudio(new File(['FAKE-WAV'], 'voice.wav', { type: 'audio/wav' }));
		const convert = screen.getByRole('button', { name: t('audioStudio.convertToText') });
		await fireEvent.change(screen.getByRole('combobox', { name: t('modelPicker.providers') }), { target: { value: '2' } });
		expect(convert).toHaveProperty('disabled', true);
		await pickModel(29);
		await screen.findByText(t('audioStudio.transcriptionReady'));
		await fireEvent.click(convert);
		expect(calls.transcribe).toHaveBeenCalledWith({ model_id: '29', model_row_id: 29, input_asset_id: 'scanned-asset', timestamp_granularities: ['segment'] }, { token: 'token', projectId: 'project-1' }, expect.any(String), expect.any(AbortSignal));
	});

	it('example text only fills an empty draft', async () => {
		render(AudioStudio);
		await screen.findByText('음성 생성 경로와 가격이 준비되었습니다.');
		const draft = screen.getByRole('textbox', { name: /읽을 텍스트/ }) as HTMLTextAreaElement;
		await fireEvent.click(screen.getByRole('button', { name: '차분한 안내' }));
		expect(draft.value).toContain('회의를 시작하겠습니다');
		await fireEvent.input(draft, { target: { value: '내 원고' } });
		expect(screen.queryByRole('button', { name: '따뜻한 인사말' })).toBeNull();
		expect(draft.value).toBe('내 원고');
	});

	it('previews scanned audio, requests advertised segment timestamps, shows provider ranges and exports TXT/SRT', async () => {
		const writeText = vi.fn().mockResolvedValue(undefined);
		vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { clipboard: { writeText } }));
		render(AudioStudio);
		await openStt();
		const file = new File(['FAKE-WAV'], '회의 샘플.final.wav', { type: 'audio/wav' });
		await chooseAudio(file);
		expect(calls.upload).toHaveBeenCalledWith(file, { token: 'token', projectId: 'project-1' }, expect.any(AbortSignal));
		const previewUrl = created.find((item) => item.blob === file)?.url;
		expect(screen.getByLabelText('선택한 음성 미리 듣기: 회의 샘플.final.wav').getAttribute('src')).toBe(previewUrl);
		expect((screen.getByRole('switch', { name: '타임스탬프' }) as HTMLInputElement).checked).toBe(true);
		await fireEvent.input(screen.getByLabelText('언어 코드 (선택)'), { target: { value: 'ko' } });
		calls.transcribe.mockRejectedValueOnce(new Error('lost transcription'));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		await screen.findByText('lost transcription');
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		await screen.findByText('둘째 문장');
		expect(calls.transcribe.mock.calls[0][0]).toEqual({ model_id: '19', model_row_id: 19, input_asset_id: 'scanned-asset', language: 'ko', timestamp_granularities: ['segment'] });
		expect(calls.transcribe.mock.calls[1][2]).toBe(calls.transcribe.mock.calls[0][2]);
		expect(calls.transcribe.mock.calls[1][2]).toMatch(/^[0-9a-f-]{36}$/);
		const first = within(screen.getAllByRole('row')[1]);
		expect(first.getByText('00:00:01.200')).toBeTruthy();
		expect(first.getByText('00:00:03.800')).toBeTruthy();
		expect(first.getByText('인식된 문장')).toBeTruthy();
		const txt = screen.getByRole('link', { name: '텍스트 다운로드' });
		const srt = screen.getByRole('link', { name: 'SRT 다운로드' });
		expect(txt.getAttribute('download')).toBe('회의_샘플.final.txt');
		expect(srt.getAttribute('download')).toBe('회의_샘플.final.srt');
		expect(blobAt(txt.getAttribute('href')).type).toBe('text/plain;charset=utf-8');
		const txtBody = await readBlob(blobAt(txt.getAttribute('href')));
		expect(txtBody).toContain('00:00:04.100');
		expect(txtBody).toContain('둘째 문장');
		const srtBody = await readBlob(blobAt(srt.getAttribute('href')));
		expect(srtBody).toContain('1\n00:00:01,200 --> 00:00:03,800\n인식된 문장');
		expect(srtBody).toContain('2\n00:00:04,100 --> 00:00:06,500\n둘째 문장');
		await fireEvent.click(screen.getByRole('button', { name: '텍스트 복사' }));
		expect(writeText).toHaveBeenCalledWith('인식된 문장 둘째 문장');
		await fireEvent.click(screen.getByRole('button', { name: '채팅 입력에 넣기' }));
		expect(calls.goto).toHaveBeenCalledWith('/dashboard/chat');
		expect(takeAudioTranscript('owner', 'project-1')).toBe('인식된 문장 둘째 문장');
		await fireEvent.click(screen.getByRole('button', { name: '선택한 음성 제거' }));
		for (const url of [previewUrl, txt.getAttribute('href'), srt.getAttribute('href')]) expect(URL.revokeObjectURL).toHaveBeenCalledWith(url);
		expect(screen.queryByRole('link', { name: 'SRT 다운로드' })).toBeNull();
		expect(screen.getByRole('button', { name: '텍스트로 변환' }).hasAttribute('disabled')).toBe(true);
	});

	it('treats timestamp choice as part of the transcription intent', async () => {
		calls.transcribe.mockRejectedValueOnce(new Error('lost transcription')).mockResolvedValueOnce({ text: '평문 결과', segments: [] });
		render(AudioStudio);
		await openStt();
		await chooseAudio(new File(['FAKE-WAV'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		await screen.findByText('lost transcription');
		await fireEvent.click(screen.getByRole('switch', { name: '타임스탬프' }));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		await screen.findByText('평문 결과');
		expect(calls.transcribe.mock.calls[0][0]).toHaveProperty('timestamp_granularities', ['segment']);
		expect(calls.transcribe.mock.calls[1][0]).not.toHaveProperty('timestamp_granularities');
		expect(calls.transcribe.mock.calls[1][2]).not.toBe(calls.transcribe.mock.calls[0][2]);
		expect(screen.queryByRole('link', { name: 'SRT 다운로드' })).toBeNull();
	});

	it('keeps models without timestamp support text-only with TXT export and no SRT', async () => {
		calls.capabilities.mockImplementation(async (kind: 'tts' | 'stt', id: number) => capability(kind, id, false));
		calls.transcribe.mockResolvedValueOnce({ text: '평문 결과', segments: [] });
		render(AudioStudio);
		await openStt();
		const toggle = screen.getByRole('switch', { name: '타임스탬프' }) as HTMLInputElement;
		expect(toggle.disabled).toBe(true);
		expect(toggle.checked).toBe(false);
		expect(screen.getByText(/구간 타임스탬프를 제공하지 않습니다/)).toBeTruthy();
		await chooseAudio(new File(['FAKE-WAV'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		await screen.findByText('평문 결과');
		expect(calls.transcribe.mock.calls[0][0]).toEqual({ model_id: '19', model_row_id: 19, input_asset_id: 'scanned-asset' });
		const txt = screen.getByRole('link', { name: '텍스트 다운로드' });
		expect(txt.getAttribute('download')).toBe('voice.txt');
		expect(await readBlob(blobAt(txt.getAttribute('href')))).toBe('평문 결과');
		expect(screen.queryByRole('link', { name: 'SRT 다운로드' })).toBeNull();
		expect(screen.queryByRole('table')).toBeNull();
	});

	it('reports microphone denial without uploading or recording automatically', async () => {
		const getUserMedia = vi.fn().mockRejectedValue(new DOMException('denied', 'NotAllowedError'));
		vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { mediaDevices: { getUserMedia } }));
		vi.stubGlobal('MediaRecorder', class {});
		render(AudioStudio);
		await openStt();
		expect(getUserMedia).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: '마이크 녹음' }));
		await screen.findByText('마이크 권한이 거부되었습니다. 브라우저 권한을 확인하거나 파일을 선택하세요.');
		expect(calls.upload).not.toHaveBeenCalled();
	});

	it('records only after permission, holds the STT mode while capturing, and uploads recorded bytes as a scanned asset', async () => {
		const stop = vi.fn();
		const getUserMedia = vi.fn().mockResolvedValue({ getTracks: () => [{ stop }] });
		vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { mediaDevices: { getUserMedia } }));
		class Recorder {
			static isTypeSupported = (mime: string) => mime === 'audio/webm';
			mimeType = 'audio/webm;codecs=opus';
			state = 'inactive';
			ondataavailable: ((event: { data: Blob }) => void) | null = null;
			onstop: (() => void) | null = null;
			onerror: (() => void) | null = null;
			start() { this.state = 'recording'; }
			stop() { this.ondataavailable?.({ data: new Blob(['recorded bytes']) }); this.state = 'inactive'; this.onstop?.(); }
		}
		vi.stubGlobal('MediaRecorder', Recorder);
		render(AudioStudio);
		await openStt();
		await fireEvent.click(screen.getByRole('button', { name: '마이크 녹음' }));
		await screen.findByText('녹음 중 · 종료하면 업로드합니다.');
		const picker = screen.getByLabelText(t('audioStudio.voiceModel'));
		expect(picker.hasAttribute('disabled')).toBe(true);
		expect(screen.getByText(t('audioStudio.modelLocked'))).toBeTruthy();
		await pickModel(17);
		expect(screen.getByRole('button', { name: '녹음 종료' })).toBeTruthy();
		expect(document.getElementById('audio-panel-stt')!.hidden).toBe(false);
		await fireEvent.click(screen.getByRole('button', { name: '녹음 종료' }));
		await waitFor(() => expect(calls.upload).toHaveBeenCalled());
		const file: File = calls.upload.mock.calls[0][0];
		expect(file.type).toBe('audio/webm');
		expect(file.size).toBe(14);
		expect(file.name).toBe('recording.webm');
		expect(stop).toHaveBeenCalled();
		expect(screen.getByLabelText(t('audioStudio.voiceModel')).hasAttribute('disabled')).toBe(false);
	});

	it('releases the microphone without uploading and revokes every object URL on unmount', async () => {
		const stop = vi.fn();
		vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { mediaDevices: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop }] }) } }));
		vi.stubGlobal('MediaRecorder', class {
			static isTypeSupported = () => true;
			mimeType = 'audio/webm';
			state = 'inactive';
			ondataavailable: ((event: { data: Blob }) => void) | null = null;
			onstop: (() => void) | null = null;
			start() { this.state = 'recording'; }
			stop() { this.ondataavailable?.({ data: new Blob(['late bytes']) }); this.state = 'inactive'; this.onstop?.(); }
		});
		const view = render(AudioStudio);
		await screen.findByText('음성 생성 경로와 가격이 준비되었습니다.');
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'Hello' } });
		await fireEvent.click(screen.getByRole('button', { name: '음성 생성' }));
		await screen.findByRole('link', { name: '음성 다운로드' });
		await openStt();
		await chooseAudio(new File(['FAKE-WAV'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		await screen.findByRole('link', { name: 'SRT 다운로드' });
		await fireEvent.click(screen.getByRole('button', { name: '마이크 녹음' }));
		await screen.findByText('녹음 중 · 종료하면 업로드합니다.');
		const uploads = calls.upload.mock.calls.length;
		view.unmount();
		expect(stop).toHaveBeenCalled();
		expect(calls.upload).toHaveBeenCalledTimes(uploads);
		expect(created).toHaveLength(4);
		for (const { url } of created) expect(URL.revokeObjectURL).toHaveBeenCalledWith(url);
	});

	it('refuses unpriced and unsupported routes, and drops stale asset and transcription responses on project change', async () => {
		calls.models.mockImplementation(async (kind: 'tts' | 'stt') => [model(kind, false)]);
		render(AudioStudio);
		await screen.findAllByText(t('mediaReadiness.price'));
		await fireEvent.input(screen.getByRole('textbox', { name: /읽을 텍스트/ }), { target: { value: 'not charged' } });
		expect(screen.getByRole('button', { name: '음성 생성' }).hasAttribute('disabled')).toBe(true);
		expect(calls.speech).not.toHaveBeenCalled();
		await pickModel(19);
		await screen.findAllByText(t('mediaReadiness.price'));
		const { promise, resolve } = Promise.withResolvers<{ id: string; name: string }>();
		calls.upload.mockImplementationOnce(() => promise);
		await fireEvent.change(screen.getByLabelText('음성 파일 선택'), { target: { files: [new File(['abc'], 'first.wav', { type: 'audio/wav' })] } });
		expect(screen.getAllByRole('status').some((status) => status.textContent?.trim() === '업로드하고 검사하는 중…')).toBe(true);
		setVerifiedLumenActor(user('project-2'));
		resolve({ id: 'old-asset', name: 'first.wav' });
		await waitFor(() => expect(calls.models).toHaveBeenCalledWith('stt', { token: 'token', projectId: 'project-2' }));
		expect(screen.queryByText('검사된 입력: first.wav')).toBeNull();
		expect(screen.queryByText('first.wav')).toBeNull();
		expect(screen.queryByText('업로드하고 검사하는 중…')).toBeNull();
	});

	it('ignores a transcription that resolves after the project changes', async () => {
		const pending = Promise.withResolvers<typeof timed>();
		calls.transcribe.mockImplementationOnce(() => pending.promise);
		render(AudioStudio);
		await openStt();
		await chooseAudio(new File(['FAKE-WAV'], 'voice.wav', { type: 'audio/wav' }));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트로 변환' }));
		expect(screen.getAllByRole('status').some((status) => status.textContent?.trim() === '음성 처리 중…')).toBe(true);
		const signal: AbortSignal = calls.transcribe.mock.calls[0][3];
		setVerifiedLumenActor(user('project-2'));
		await waitFor(() => expect(signal.aborted).toBe(true));
		pending.resolve(timed);
		await waitFor(() => expect(calls.models).toHaveBeenCalledWith('stt', { token: 'token', projectId: 'project-2' }));
		expect(screen.queryByText('둘째 문장')).toBeNull();
		expect(screen.queryByRole('link', { name: '텍스트 다운로드' })).toBeNull();
		expect(screen.getAllByRole('status').some((status) => status.textContent?.trim() === '음성 처리 중…')).toBe(false);
	});

	it('lists TTS, STT and realtime models in one picker and opens the workspace of the chosen kind', async () => {
		render(AudioStudio);
		expect(screen.queryByRole('tab')).toBeNull();
		expect(screen.queryByRole('link', { name: /실시간 음성/ })).toBeNull();
		await screen.findByRole('option', { name: `gpt-realtime-2.1 · ${t('audioStudio.realtime')}` });
		expect(screen.getByRole('option', { name: `Speech model · ${t('audioStudio.textToSpeech')}` })).toBeTruthy();
		expect(screen.getByRole('option', { name: `Transcription model · ${t('audioStudio.speechToText')}` })).toBeTruthy();
		const panel = document.getElementById('audio-panel-realtime')!;
		expect(panel.hidden).toBe(true);
		await pickModel(23);
		expect(panel.hidden).toBe(false);
		expect(document.getElementById('audio-panel-tts')!.hidden).toBe(true);
		await within(panel).findByRole('button', { name: t('realtimeVoice.startSession') });
		await waitFor(() => expect(realtime.capabilities).toHaveBeenCalledWith(23, expect.anything()));
		expect(screen.getByText(t('audioStudio.realtimeDescription'))).toBeTruthy();
		expect((screen.getByLabelText(t('audioStudio.voiceModel')) as HTMLSelectElement).value).toBe('23');
	});

	it('preselects the realtime model from the legacy realtime route query', async () => {
		location.url = new URL('http://localhost/dashboard/chat/audio?mode=realtime');
		render(AudioStudio);
		expect(document.getElementById('audio-panel-realtime')!.hidden).toBe(false);
		await waitFor(() => expect((screen.getByLabelText(t('audioStudio.voiceModel')) as HTMLSelectElement).value).toBe('23'));
	});

	it('opens the first kind that has models when no speech model is registered', async () => {
		calls.models.mockImplementation(async (kind: 'tts' | 'stt') => kind === 'tts' ? [] : [model(kind)]);
		render(AudioStudio);
		await waitFor(() => expect(document.getElementById('audio-panel-stt')!.hidden).toBe(false));
		expect(document.getElementById('audio-panel-tts')!.hidden).toBe(true);
		expect((screen.getByLabelText(t('audioStudio.voiceModel')) as HTMLSelectElement).value).toBe('19');
	});
});

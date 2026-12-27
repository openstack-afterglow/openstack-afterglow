import { get } from 'svelte/store';
import { api } from '$lib/api/client';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-external';
import { auth } from '$lib/stores/auth';
import type { ServerSetup } from '$lib/types/gpuReservation';
import { reservationErrorText } from '$lib/utils/gpuReservationErrors';

export const SERVER_SETUPS = '/api/v1/gpu-reservations/server-setups';
const POLL_MS = 2500;

export interface ServerSetupOptions {
	projectId: () => string;
	/** What the command is made for. Null while something is missing. */
	body: () => Record<string, unknown> | null;
	signal: AbortSignal;
	/** The server was registered; what follows does not change that. */
	onregistered?: (residentId: string) => void;
}

/**
 * One command for one server, and how far that server is. The command belongs to exactly what was entered: another
 * address, account or permission withdraws it. Nothing here says that a script worked; only its stages do.
 */
export function createServerSetup(options: ServerSetupOptions) {
	let setup = $state.raw<ServerSetup | null>(null);
	let command = $state('');
	let download = $state('');
	let working = $state(false);
	let error = $state('');
	let now = $state(Date.now());
	let madeFor: string | null = null;
	let poll: ReturnType<typeof setTimeout> | null = null;
	let clock: ReturnType<typeof setInterval> | null = null;
	let project = '';
	let request = 0;
	let registered = '';

	const secondsLeft = $derived(setup ? Math.max(0, Math.ceil(setup.expires_at - now / 1000)) : 0);
	/** From the first report on, what was entered may no longer change. */
	const locked = $derived(setup?.state === 'checking' || setup?.state === 'done');
	const open = $derived(setup !== null && ['waiting', 'checking', 'failed'].includes(setup.state));

	function stop(): void {
		if (poll) clearTimeout(poll);
		if (clock) clearInterval(clock);
		poll = clock = null;
	}

	function accept(next: ServerSetup): void {
		setup = next;
		now = Date.now();
		if (next.resident_id && next.resident_id !== registered) {
			registered = next.resident_id;
			options.onregistered?.(next.resident_id);
		}
		if (!open) stop();
	}

	function follow(mine: number): void {
		poll = setTimeout(async () => {
			const { token } = get(auth);
			if (mine !== request || !setup || options.signal.aborted) return;
			try {
				const next = await api.get<ServerSetup>(`${SERVER_SETUPS}/${setup.id}`, token ?? undefined, project, { signal: options.signal, cache: 'no-store', replayOnUnauthorized: true });
				if (mine !== request) return;
				accept(next);
			} catch (caught) {
				if (mine !== request || options.signal.aborted) return;
				if (caught instanceof ApiError && caught.status === 404) {
					clear();
					error = t('error.setup_not_found');
					return;
				}
				// The server goes on without this page; the next answer shows where it is.
			}
			if (mine === request && open) follow(mine);
		}, POLL_MS);
	}

	function clear(): void {
		request += 1;
		stop();
		setup = null;
		command = download = '';
		madeFor = null;
	}

	/** The code of a command that nobody needs any more ends now and not in half an hour. */
	function withdraw(): void {
		const { token } = get(auth);
		if (setup && token && ['waiting', 'failed'].includes(setup.state)) {
			void api.delete(`${SERVER_SETUPS}/${setup.id}`, token, project).catch(() => undefined);
		}
		clear();
	}

	return {
		get setup() { return setup; },
		get command() { return command; },
		get downloadCommand() { return download; },
		get working() { return working; },
		get error() { return error; },
		get secondsLeft() { return secondsLeft; },
		get usable() { return setup !== null && secondsLeft > 0 && (setup.state === 'waiting' || setup.state === 'failed'); },
		get expired() { return setup !== null && (setup.state === 'expired' || (secondsLeft === 0 && setup.state === 'waiting')); },
		get locked() { return locked; },
		get done() { return setup?.state === 'done'; },
		get canCreate() { return options.body() !== null && !working && !locked; },
		async create(): Promise<void> {
			const { token } = get(auth);
			const body = options.body();
			if (!body || !token || working || locked) return;
			withdraw();
			const mine = request;
			project = options.projectId();
			working = true;
			error = '';
			try {
				const made = await api.post<ServerSetup & { command: string; download_command: string }>(SERVER_SETUPS, body, token, project, { signal: options.signal });
				if (mine !== request) {
					void api.delete(`${SERVER_SETUPS}/${made.id}`, token, project).catch(() => undefined);
					return;
				}
				madeFor = JSON.stringify(body);
				command = made.command;
				download = made.download_command;
				accept(made);
				clock = setInterval(() => { now = Date.now(); }, 1000);
				follow(mine);
			} catch (caught) {
				if (mine === request && !options.signal.aborted) error = reservationErrorText(caught, t('error.other'));
			} finally {
				working = false;
			}
		},
		/** For an effect: runs again whenever something that was entered, or the command itself, has changed. */
		sync(): void {
			// Both are read every time. An effect only follows what it has read.
			const body = JSON.stringify(options.body());
			const fixed = locked;
			if (madeFor !== null && !fixed && body !== madeFor) withdraw();
		},
		reset(): void {
			withdraw();
			error = '';
			registered = '';
		},
		/** A command that a server has already fetched keeps working after the page is closed. */
		destroy(): void {
			if (setup && !setup.fetched) withdraw();
			else clear();
		},
	};
}

export type ServerSetupStore = ReturnType<typeof createServerSetup>;

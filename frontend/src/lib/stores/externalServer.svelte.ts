import { get } from 'svelte/store';
import { api } from '$lib/api/client';
import { t } from '$lib/i18n/ns/gpu-external';
import { auth } from '$lib/stores/auth';
import type { ExternalServerFacts, ExternalServerKey } from '$lib/types/gpuReservation';
import { reservationErrorCodeText, reservationErrorText } from '$lib/utils/gpuReservationErrors';

export const EXTERNAL_SERVERS = '/api/v1/gpu-reservations/external-servers';
/** Prints every host key of the server, so the one that Afterglow saw can be found whatever its type is. */
export const HOST_KEY_COMMAND = 'for f in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf "$f"; done';
const KEY_NAMES: Readonly<Record<string, string>> = { 'ssh-ed25519': 'ED25519', 'ssh-rsa': 'RSA' };
/** The name of a key type as `ssh-keygen -l` prints it at the end of the line. */
export function hostKeyName(type: string): string {
	return KEY_NAMES[type] ?? (type.startsWith('ecdsa-') ? 'ECDSA' : type);
}
const ACCOUNT = /^[a-z_][a-z0-9_-]{0,31}$/;

export interface ExternalServerOptions {
	projectId: () => string;
	managementAccount: () => string | null | undefined;
	setupCommand: () => string | null | undefined;
	signal: AbortSignal;
}

/**
 * The connection to a server outside of OpenStack: read its host key, let a person confirm it, then log in.
 * Whatever is changed invalidates everything that was proven with the earlier value.
 */
export function createExternalServerDraft(options: ExternalServerOptions) {
	let address = $state('');
	let port = $state(22);
	let userOverride = $state<string | null>(null);
	let key = $state.raw<ExternalServerKey | null>(null);
	let confirmed = $state(false);
	let facts = $state.raw<ExternalServerFacts | null>(null);
	let accepted = $state(false);
	let noReboot = $state(true);
	let rebootName = $state('');
	let working = $state<'key' | 'check' | null>(null);
	let error = $state('');
	let request = 0;

	const user = $derived(userOverride ?? options.managementAccount() ?? '');
	const addressReady = $derived(Boolean(address.trim()) && Number.isInteger(port) && port >= 1 && port <= 65535);
	const userReady = $derived(ACCOUNT.test(user) && user !== 'root');
	const usable = $derived(facts !== null && facts.problems.length === 0);
	const ready = $derived(addressReady && userReady && confirmed && usable && accepted && working === null);
	const setupCommand = $derived.by(() => {
		const command = options.setupCommand();
		const account = options.managementAccount();
		return command && account && userReady ? command.replaceAll(account, user) : null;
	});

	function changed(keepKey = false): void {
		request += 1;
		working = null;
		facts = null;
		error = '';
		if (keepKey) return;
		key = null;
		confirmed = false;
	}

	async function run<T>(step: 'key' | 'check', path: string, body: Record<string, unknown>): Promise<T | null> {
		const { token } = get(auth);
		if (!token || working) return null;
		const mine = ++request;
		working = step;
		error = '';
		try {
			const answer = await api.post<T>(`${EXTERNAL_SERVERS}${path}`, body, token, options.projectId(), { signal: options.signal });
			return mine === request ? answer : null;
		} catch (caught) {
			if (mine === request && !options.signal.aborted) error = reservationErrorText(caught, t('error.other'));
			return null;
		} finally {
			if (mine === request) working = null;
		}
	}

	const permission = () => ({ accept_root: accepted, reboot_allowed: !noReboot, ...(noReboot ? {} : { reboot_confirmation: rebootName }) });
	const target = () => ({ address: address.trim(), ssh_port: port });
	const login = () => ({ ...target(), ssh_user: user, host_key_fingerprint: key?.fingerprint });

	return {
		get address() { return address; },
		set address(value: string) { if (value !== address) { address = value; changed(); } },
		get port() { return port; },
		set port(value: number) { if (value !== port) { port = value; changed(); } },
		get user() { return user; },
		set user(value: string) { if (value !== user) { userOverride = value; changed(true); } },
		get userReady() { return userReady; },
		get key() { return key; },
		get confirmed() { return confirmed; },
		set confirmed(value: boolean) { confirmed = value; if (!value) changed(true); },
		get facts() { return facts; },
		get accepted() { return accepted; },
		set accepted(value: boolean) { accepted = value; },
		/** Restarts are forbidden unless this is turned off and the name of the server is typed. */
		get noReboot() { return noReboot; },
		set noReboot(value: boolean) { noReboot = value; rebootName = ''; },
		get rebootName() { return rebootName; },
		set rebootName(value: string) { rebootName = value; },
		get working() { return working; },
		get error() { return error; },
		/** The first thing on the server that has to change before it can be managed. */
		get problem() { return facts?.problems.length ? reservationErrorCodeText(`gpu_external_${facts.problems[0]}`) ?? t('error.other') : null; },
		get usable() { return usable; },
		get setupCommand() { return setupCommand; },
		get canReadKey() { return addressReady && working === null; },
		get canCheck() { return addressReady && userReady && confirmed && working === null; },
		get ready() { return ready; },
		get dirty() { return Boolean(address || userOverride !== null || port !== 22 || accepted || !noReboot); },
		async readKey(): Promise<void> {
			changed();
			key = await run<ExternalServerKey>('key', '/host-key', target());
		},
		async check(): Promise<void> {
			if (!confirmed || !key) return;
			facts = null;
			facts = await run<ExternalServerFacts>('check', '/check', login());
		},
		/** What the setup command needs: everything but the host key, which the server itself reports. */
		get registration(): Record<string, unknown> | null {
			return addressReady && userReady && accepted ? { ...target(), ssh_user: user, ...permission() } : null;
		},
		body(): Record<string, unknown> {
			return { ...login(), ...permission() };
		},
		reset(): void {
			address = '';
			port = 22;
			userOverride = null;
			accepted = false;
			noReboot = true;
			rebootName = '';
			changed();
		},
	};
}

export type ExternalServerDraft = ReturnType<typeof createExternalServerDraft>;

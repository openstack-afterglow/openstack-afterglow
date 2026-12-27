/**
 * How one person last gave the SSH key of a booking, per browser. Only names and IDs: the text of a
 * pasted key is never stored here.
 */
export interface GpuKeyChoice {
	source: 'mine' | 'paste' | 'github';
	/** `kp:<key pair name>` or `reg:<registered key ID>`, kept while another method is used. */
	key?: string;
	githubUsername?: string;
}

const storageKey = (userId: string) => `afterglow:gpu-key-choice:${userId}`;
const text = (value: unknown) => (typeof value === 'string' && value ? value : undefined);

export function readGpuKeyChoice(userId: string | null): GpuKeyChoice | null {
	if (!userId) return null;
	try {
		const stored = JSON.parse(localStorage.getItem(storageKey(userId)) ?? 'null');
		if (!['mine', 'paste', 'github'].includes(stored?.source)) return null;
		return { source: stored.source, key: text(stored.key), githubUsername: text(stored.githubUsername) };
	} catch {
		return null; // Storage can be unavailable or hold something else.
	}
}

export function rememberGpuKeyChoice(userId: string | null, choice: GpuKeyChoice): void {
	if (!userId) return;
	const before = readGpuKeyChoice(userId);
	try {
		localStorage.setItem(storageKey(userId), JSON.stringify({
			source: choice.source,
			key: choice.key ?? before?.key,
			githubUsername: choice.githubUsername ?? before?.githubUsername,
		}));
	} catch { /* The booking is made either way. */ }
}

import { TRAFFIC_SECTIONS, type TrafficReports, type TrafficSection } from '$lib/types/networkTraffic';

export interface TrafficPanel<T> {
	data: T | null;
	loading: boolean;
	error: unknown;
}

type Panels = { [K in TrafficSection]: TrafficPanel<TrafficReports[K]> };

/**
 * One request per panel, all at once; each panel shows its answer when it arrives and fails alone.
 * A refresh of the same question keeps the numbers on screen, another question clears them, so a panel
 * never shows one instance's numbers under another instance's name.
 */
export function createTrafficPanels(read: <K extends TrafficSection>(section: K, query: string) => Promise<TrafficReports[K]>) {
	const panels = $state(Object.fromEntries(
		TRAFFIC_SECTIONS.map(section => [section, { data: null, loading: true, error: null }]),
	) as unknown as Panels);
	let asked = '';
	let round = 0;

	async function loadSection<K extends TrafficSection>(section: K, query: string, mine: number) {
		const panel = panels[section] as TrafficPanel<TrafficReports[K]>;
		try {
			const data = await read(section, query);
			if (mine !== round) return;
			panel.data = data;
			panel.error = null;
		} catch (error) {
			if (mine !== round) return;
			panel.error = error;
		}
		panel.loading = false;
	}

	return {
		panels,
		/** `owner` changes with the account, project or recorded view the numbers belong to. */
		load(owner: string, query: string): Promise<void> {
			const question = `${owner}\n${query}`;
			for (const section of TRAFFIC_SECTIONS) {
				const panel = panels[section];
				if (question !== asked) panel.data = null;
				panel.loading = true;
				panel.error = null;
			}
			asked = question;
			const mine = ++round;
			return Promise.all(TRAFFIC_SECTIONS.map(section => loadSection(section, query, mine))).then(() => {});
		},
		stop() { round += 1; },
	};
}

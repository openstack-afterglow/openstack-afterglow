/** Live values. Production only ever reads the defaults; the development panel writes them. */
import { get, writable } from 'svelte/store';
import { IMAGE_EFFECT_PAIR, PATTERNS, defaultParams, type EffectParams, type PatternName, type RevealName } from './config';

export interface EffectSettings {
	pattern: PatternName;
	reveal: RevealName;
	params: Record<PatternName, EffectParams>;
}

function initial(): EffectSettings {
	return {
		...IMAGE_EFFECT_PAIR,
		params: Object.fromEntries(PATTERNS.map((name) => [name, defaultParams(name)])) as Record<PatternName, EffectParams>
	};
}

export const effectSettings = writable<EffectSettings>(initial());

export function setParam(pattern: PatternName, key: keyof EffectParams, value: number): void {
	effectSettings.update((state) => ({ ...state, params: { ...state.params, [pattern]: { ...state.params[pattern], [key]: value } } }));
}
export function resetPattern(pattern: PatternName): void {
	effectSettings.update((state) => ({ ...state, params: { ...state.params, [pattern]: defaultParams(pattern) } }));
}
export function isChanged(pattern: PatternName, state: EffectSettings = get(effectSettings)): boolean {
	const defaults = defaultParams(pattern);
	return (Object.keys(defaults) as (keyof EffectParams)[]).some((key) => state.params[pattern][key] !== defaults[key]);
}
export function resetEffectSettings(): void {
	effectSettings.set(initial());
}

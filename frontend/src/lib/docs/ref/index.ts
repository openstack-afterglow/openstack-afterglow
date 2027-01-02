import type { DocsLocale } from '../locales';
import ko from './ko';
import en from './en';
import ja from './ja';
import zhCN from './zh-CN';
import sw from './sw';
import nb from './nb';
import ms from './ms';
import vi from './vi';
import bn from './bn';

export type RefMessages = typeof ko;

/** Interface strings of the MCP and release-note tabs, in every documentation language. */
export const refMessages: Record<DocsLocale, RefMessages> = { ko, en, ja, 'zh-CN': zhCN, sw, nb, ms, vi, bn };

export const fmt = (template: string, values: Record<string, string | number>): string =>
	template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ''));

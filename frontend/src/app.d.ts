import type { DbDetailTab } from '$lib/components/database/detailTabs';
import type { Locale } from '$lib/i18n/locales';
import type { MockupSession } from '$lib/mockup/contracts';
import type { PublicSiteConfig } from '$lib/types/siteConfig';

// See https://svelte.dev/docs/kit/types#app.d.ts
// for information about these interfaces
declare global {
	namespace App {
		interface Error {
			message: string;
			/** Present only for unexpected server/client faults; shown as the page's reference code. */
			errorId?: string;
		}
		interface Locals {
			locale: Locale;
			mockup: MockupSession;
			siteConfig: PublicSiteConfig;
		}
		// interface PageData {}
		interface PageState {
			chatWorkspacePath?: string;
			gpuResidentDetail?: { id: string; owner: string | null; pushed: boolean } | null;
			dbDetail?: { id: string; tab: DbDetailTab };
			/** The history entry of an open phone menu, so that back closes it first. */
			mobileMenu?: boolean;
		}
		// interface Platform {}
	}

	const __APP_VERSION__: string;
}

export {};

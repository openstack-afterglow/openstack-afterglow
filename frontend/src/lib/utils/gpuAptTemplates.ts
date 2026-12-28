import { PACKAGES_PATH } from './gpuPackages';

export const TEMPLATES_PATH = `${PACKAGES_PATH}/templates`;
export interface TemplateChoice { id: string; version: number }
export interface AptRecipe {
	name: string;
	description: string;
	uri: string;
	key_url: string;
	suites: string[];
	components: string[];
	architectures: string[];
	releases: string[];
	packages: string[];
}
export interface AptTemplate extends AptRecipe, TemplateChoice {
	fingerprint: string;
	confirmed_at: string | null;
	created_at?: string;
	created_by?: string;
	confirmed_by?: string;
}
export interface TemplatePage { items: AptTemplate[]; next_offset: number | null }

import type source from '../messages/ko/palimpsest-hub-run.json';
import { defineMessages } from '../runtime.svelte';

export const t = defineMessages<typeof source>(
  'palimpsest-hub-run',
  import.meta.glob<Record<string, string>>('../messages/*/palimpsest-hub-run.json', { eager: true, import: 'default' }),
);

/**
 * The emoji names and keywords, one file per language, served by the app
 * itself. By default the library fetches them from a CDN, which would learn
 * each musician's address.
 * The service worker imports this too, to keep these files out of its
 * precache: so nothing here imports the app's runtime.
 */

import de from 'emoji-picker-element-data/de/cldr/data.json?url';
import en from 'emoji-picker-element-data/en/cldr/data.json?url';
import es from 'emoji-picker-element-data/es/cldr/data.json?url';
import fr from 'emoji-picker-element-data/fr/cldr/data.json?url';
import it from 'emoji-picker-element-data/it/cldr/data.json?url';
import nl from 'emoji-picker-element-data/nl/cldr/data.json?url';
// CLDR has no emoji names of its own for Portugal: `pt` is Brazil's.
import pt from 'emoji-picker-element-data/pt/cldr/data.json?url';

/** The address of each language's file, by the app's locale. */
export const EMOJI_DATA = {
    de,
    en,
    es,
    fr,
    it,
    nl,
    'pt-PT': pt,
} as const;

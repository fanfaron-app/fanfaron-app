declare global {
    const __APP_VERSION__: string;
    const __API_SCHEMA__: string;
    const __KEPT_API_SCHEMA__: string;
    const __PDFJS_VERSION__: string;
    const __PDFJS_ASSETS__: string[];
    namespace App {
        interface PageState {
            eventDetail?: Record<string, unknown>;
            /** The sheets and photos open over the page, innermost last: back
             *  closes the last one (see close-on-back.svelte.ts). */
            overlays?: string[];
        }
    }
}

export {};

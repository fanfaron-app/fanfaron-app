// Modules that vite.config.ts provides at build time.

declare module 'virtual:immutable-revisions' {
    /** The hash of each build file's content, by its path under the site
     *  root. Empty outside the service worker build. */
    const revisions: Record<string, string>;
    export default revisions;
}

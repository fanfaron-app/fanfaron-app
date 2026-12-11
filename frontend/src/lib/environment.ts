/**
 * Which server this app talks to: production, staging or a developer's
 * machine. Staging and production get the same web bundle, so the app finds
 * out when it starts, from the API host. Outside production, the accent color,
 * the browser bar color and the tab title change, so nobody mistakes staging
 * for production.
 */

export type Environment = 'prod' | 'staging' | 'dev';

const HOSTS: Record<string, Environment> = {
    'fanfaron.app': 'prod',
    'dev.fanfaron.app': 'staging',
};

const LABELS: Record<Environment, string | null> = {
    prod: null,
    staging: 'Staging',
    dev: 'Dev',
};

// The 500 shade of each accent in app.css, for the browser bar.
const BAR_COLORS: Record<Environment, string | null> = {
    prod: null,
    staging: '#8443d3',
    dev: '#00853b',
};

/** The environment of an API host. Any unknown host is a developer's machine. */
export function environmentOf(host: string): Environment {
    // "fanfaron.app." with the final dot is the same host.
    return HOSTS[host.replace(/\.$/, '')] ?? 'dev';
}

/** The environment of this app. The mobile app calls the API on another
 *  host than its own page, so the API host decides. */
export function currentEnvironment(): Environment {
    const api = import.meta.env.VITE_API_URL;
    return environmentOf(api ? new URL(api).host : location.host);
}

/** The label shown for an environment, or null in production. */
export function environmentLabel(env: Environment): string | null {
    return LABELS[env];
}

/** A tab title that starts with the environment label. An empty title
 *  stays empty, the page has not set it yet. */
export function titleWithLabel(title: string, label: string): string {
    const prefix = `${label} · `;
    return !title || title.startsWith(prefix) ? title : prefix + title;
}

/** Mark the page with its environment: accent color, browser bar color and
 *  tab title. Does nothing in production. */
export function markEnvironment(): void {
    const env = currentEnvironment();
    const label = LABELS[env];
    if (!label) return;
    document.documentElement.dataset.env = env;
    const bar = document.querySelector('meta[name="theme-color"]');
    bar?.setAttribute('content', BAR_COLORS[env] ?? '');
    // Pages set their own title, so the label goes back on after each change.
    const mark = () => {
        const title = titleWithLabel(document.title, label);
        if (title !== document.title) document.title = title;
    };
    new MutationObserver(mark).observe(document.head, {
        subtree: true,
        childList: true,
        characterData: true,
    });
    mark();
}

import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
    appId: 'app.fanfaron',
    appName: 'Fanfaron.app',
    webDir: 'build',
    // The web view shows this color until the page draws. It is the night
    // blue of the splash screen and of the start screen in app.html, so the
    // app does not flash white between them.
    backgroundColor: '#1b2440',
    plugins: {
        SystemBars: {
            insetsHandling: 'css',
        },
    },
};

if (process.env.CAP_SERVER_URL) {
    config.server = {
        url: process.env.CAP_SERVER_URL,
        cleartext: true,
    };
}

export default config;

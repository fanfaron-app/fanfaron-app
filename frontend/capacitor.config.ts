import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
    appId: 'app.fanfaron',
    appName: 'Fanfaron.app',
    webDir: 'build',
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

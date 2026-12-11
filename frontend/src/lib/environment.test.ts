import { afterEach, describe, expect, it, vi } from 'vitest';
import {
    currentEnvironment,
    environmentLabel,
    environmentOf,
    titleWithLabel,
} from './environment';

describe('environmentOf', () => {
    it('knows production and staging', () => {
        expect(environmentOf('fanfaron.app')).toBe('prod');
        expect(environmentOf('dev.fanfaron.app')).toBe('staging');
        expect(environmentOf('fanfaron.app.')).toBe('prod');
    });

    it('takes any other host for a developer machine', () => {
        expect(environmentOf('localhost:5173')).toBe('dev');
        expect(environmentOf('www.fanfaron.app')).toBe('dev');
    });
});

describe('currentEnvironment', () => {
    afterEach(() => {
        vi.unstubAllEnvs();
    });

    it('follows the API host in the mobile app', () => {
        // The app page is on localhost, the API is on staging.
        vi.stubEnv('VITE_API_URL', 'https://dev.fanfaron.app');
        expect(currentEnvironment()).toBe('staging');
    });
});

describe('environmentLabel', () => {
    it('shows no label in production', () => {
        expect(environmentLabel('prod')).toBeNull();
        expect(environmentLabel('staging')).toBe('Staging');
    });
});

describe('titleWithLabel', () => {
    it('puts the label before the title once', () => {
        const title = titleWithLabel('Events - Fanfaron', 'Dev');
        expect(title).toBe('Dev · Events - Fanfaron');
        expect(titleWithLabel(title, 'Dev')).toBe(title);
    });

    it('leaves an empty title empty', () => {
        expect(titleWithLabel('', 'Dev')).toBe('');
    });
});

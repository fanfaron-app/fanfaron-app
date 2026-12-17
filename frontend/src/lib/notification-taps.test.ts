import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { NOTIFICATION_TAP, notificationLink } from '#lib/notification-link.ts';
import { setupNotificationTaps } from '#lib/notification-taps.ts';
import { goto } from '$app/navigation';

type Tap = { notification: { data?: Record<string, unknown> } };

const plugin = vi.hoisted(() => ({
    listeners: [] as ((event: Tap) => void)[],
}));

vi.mock('@capacitor/core', () => ({
    Capacitor: { isNativePlatform: () => true },
}));
vi.mock('@capacitor/push-notifications', () => ({
    PushNotifications: {
        addListener: async (_name: string, listener: (event: Tap) => void) => {
            plugin.listeners.push(listener);
        },
    },
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(async () => {}) }));

describe('notificationLink', () => {
    it('keeps the page of a band', () => {
        expect(notificationLink('/fanfare/turbo/events/abc')).toBe(
            '/fanfare/turbo/events/abc',
        );
    });

    it.each([
        ['another site', 'https://example.com/fanfare/turbo'],
        ['a path that leaves the site', '//example.com/fanfare/turbo'],
        ['a page outside the bands', '/settings'],
        ['no link', undefined],
        ['not a string', 42],
    ])('refuses %s', (_case, value) => {
        expect(notificationLink(value)).toBeNull();
    });
});

describe('setupNotificationTaps', () => {
    const worker = new EventTarget();

    beforeAll(async () => {
        vi.stubGlobal('navigator', { serviceWorker: worker });
        await setupNotificationTaps();
    });

    beforeEach(() => {
        vi.mocked(goto).mockClear();
    });

    it('opens the page the service worker sends to an open window', () => {
        const message = (data: unknown) =>
            worker.dispatchEvent(new MessageEvent('message', { data }));

        message({ type: NOTIFICATION_TAP, link: '/fanfare/turbo/events/abc' });
        message({ type: 'other', link: '/fanfare/turbo/settings' });
        message({ type: NOTIFICATION_TAP, link: '/settings' });
        expect(goto).toHaveBeenCalledOnce();
        expect(goto).toHaveBeenCalledWith('/fanfare/turbo/events/abc');
    });

    it('opens the page of a notification tapped in the Android app', () => {
        plugin.listeners[0]({
            notification: { data: { link: '/fanfare/turbo/expenses' } },
        });
        plugin.listeners[0]({ notification: { data: {} } });
        plugin.listeners[0]({
            notification: { data: { link: 'https://example.com' } },
        });
        expect(goto).toHaveBeenCalledOnce();
        expect(goto).toHaveBeenCalledWith('/fanfare/turbo/expenses');
    });
});

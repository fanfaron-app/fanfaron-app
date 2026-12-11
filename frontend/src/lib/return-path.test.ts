import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
    forgetReturnPath,
    noteSignedIn,
    rememberReturnPath,
    rememberSessionEnd,
    takeReturnPath,
    withAddressHash,
} from './return-path';

beforeEach(() => {
    // The tests run outside a browser: a storage of their own.
    const session = new Map<string, string>();
    vi.stubGlobal('sessionStorage', {
        getItem: (key: string) => session.get(key) ?? null,
        setItem: (key: string, value: string) => session.set(key, value),
        removeItem: (key: string) => session.delete(key),
    });
});

describe('return path', () => {
    it('gives back the page asked for, with its query', () => {
        rememberReturnPath(
            new URL('https://fanfaron.app/fanfare/brass/events/1?f=x#top'),
        );
        expect(takeReturnPath()).toBe('/fanfare/brass/events/1?f=x#top');
    });

    it('gives it back once', () => {
        rememberReturnPath(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        takeReturnPath();
        expect(takeReturnPath()).toBeNull();
    });

    it('is empty when nothing was kept', () => {
        expect(takeReturnPath()).toBeNull();
    });

    it('never leads to another host', () => {
        sessionStorage.setItem('return_path', '//elsewhere.org/x');
        expect(takeReturnPath()).toBeNull();
        sessionStorage.setItem('return_path', '/\\elsewhere.org');
        expect(takeReturnPath()).toBeNull();
        sessionStorage.setItem('return_path', 'https://elsewhere.org/');
        expect(takeReturnPath()).toBeNull();
    });

    it('does not keep a path that would lead to another host', () => {
        rememberReturnPath(new URL('https://fanfaron.app//elsewhere.org/x'));
        expect(sessionStorage.getItem('return_path')).toBeNull();
    });

    it('does not keep a page of the login', () => {
        for (const path of ['/', '/verify', '/join/abc']) {
            rememberReturnPath(new URL(`https://fanfaron.app${path}`));
        }
        expect(sessionStorage.getItem('return_path')).toBeNull();
    });

    it('gives the page where a session ended back to its user', () => {
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'), 'alice');
        expect(takeReturnPath('alice')).toBe('/e/k7Qx2mPa');
    });

    it('does not send another user to that page, and forgets it', () => {
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'), 'alice');
        expect(takeReturnPath('bob')).toBeNull();
        expect(takeReturnPath('alice')).toBeNull();
    });

    it('takes the last user who signed in when none is in memory', () => {
        noteSignedIn('alice');
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        expect(takeReturnPath('bob')).toBeNull();
    });

    it('keeps the owner when the same page is saved again', () => {
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'), 'alice');
        rememberReturnPath(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        expect(takeReturnPath('bob')).toBeNull();
    });

    it('keeps the owner after a reload on the same page', () => {
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'), 'alice');
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        expect(takeReturnPath('bob')).toBeNull();
    });

    it('gives a page asked for after the session ended to any user', () => {
        noteSignedIn('alice');
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        rememberReturnPath(new URL('https://fanfaron.app/p/Zr4Lw8Qd'));
        expect(takeReturnPath('bob')).toBe('/p/Zr4Lw8Qd');
    });

    it('gives a page asked for after a session ended in place to any user', () => {
        noteSignedIn('alice');
        rememberSessionEnd(null);
        rememberSessionEnd(new URL('https://fanfaron.app/p/Zr4Lw8Qd'));
        expect(takeReturnPath('bob')).toBe('/p/Zr4Lw8Qd');
    });

    it('gives a page asked for before any sign-in to any user', () => {
        rememberReturnPath(new URL('https://fanfaron.app/p/Zr4Lw8Qd'));
        expect(takeReturnPath('bob')).toBe('/p/Zr4Lw8Qd');
    });

    it('gives a page asked for after a logout to any user', () => {
        noteSignedIn('alice');
        forgetReturnPath();
        rememberSessionEnd(new URL('https://fanfaron.app/p/Zr4Lw8Qd'));
        expect(takeReturnPath('bob')).toBe('/p/Zr4Lw8Qd');
    });

    it('keeps nothing when the browser blocks storage', () => {
        vi.stubGlobal('sessionStorage', {
            getItem: () => {
                throw new DOMException('blocked', 'SecurityError');
            },
            setItem: () => {
                throw new DOMException('blocked', 'SecurityError');
            },
            removeItem: () => {
                throw new DOMException('blocked', 'SecurityError');
            },
        });
        noteSignedIn('alice');
        rememberSessionEnd(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        expect(takeReturnPath('alice')).toBeNull();
    });

    it('forgets the page on a logout', () => {
        rememberReturnPath(new URL('https://fanfaron.app/e/k7Qx2mPa'));
        forgetReturnPath();
        expect(takeReturnPath()).toBeNull();
    });
});

describe('page asked by a load', () => {
    it('takes the hash from the address bar showing that page', () => {
        const page = withAddressHash(
            new URL('https://fanfaron.app/fanfare/brass/events/1?f=x'),
            new URL('https://fanfaron.app/fanfare/brass/events/1?f=x#top'),
        );
        expect(page.href).toBe(
            'https://fanfaron.app/fanfare/brass/events/1?f=x#top',
        );
    });

    it('has no hash when the address bar shows another page', () => {
        const page = withAddressHash(
            new URL('https://fanfaron.app/fanfare/brass/events/1'),
            new URL('https://fanfaron.app/fanfare/brass/agenda#today'),
        );
        expect(page.href).toBe('https://fanfaron.app/fanfare/brass/events/1');
    });
});

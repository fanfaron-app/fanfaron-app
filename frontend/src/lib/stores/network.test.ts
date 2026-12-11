import { get } from 'svelte/store';
import { beforeEach, describe, expect, it } from 'vitest';
import {
    confirmConnected,
    connectivityEpoch,
    offline,
    setConnected,
    setReachable,
} from './network';

describe('offline', () => {
    beforeEach(() => {
        // Both signals back to their initial value. setConnected(true) resets
        // the inferred one, which is the whole point of it.
        setConnected(false);
        setConnected(true);
    });

    it('stays offline when a late response says the server answered', () => {
        // The bug this store is shaped around: a request sent before the network
        // dropped lands after it, and its response used to claim we were back.
        setConnected(false);
        setReachable(true);
        expect(get(offline)).toBe(true);
    });

    it('goes offline on a failed request while the OS still reports a link', () => {
        // No OS event ever reports "server down but wifi fine", so the inferred
        // signal has to be able to take the app offline on its own.
        setReachable(false);
        expect(get(offline)).toBe(true);
    });

    it('comes back online once connectivity returns', () => {
        setConnected(false);
        setReachable(false);
        setConnected(true);
        expect(get(offline)).toBe(false);
    });

    it('clears a report of loss that a later response disproves', () => {
        // The report nothing else corrects: a browser claiming to be offline at
        // startup never fires the `online` event that would clear it, so without
        // this the app stays locked out of writing while every request succeeds.
        setConnected(false);
        confirmConnected(connectivityEpoch());
        expect(get(offline)).toBe(false);
    });

    it('ignores a response whose request left before the loss', () => {
        // Same shape as the bug above, and the reason the epoch exists: this
        // response describes the link as it was when it was sent, not now.
        const sentEpoch = connectivityEpoch();
        setConnected(false);
        confirmConnected(sentEpoch);
        expect(get(offline)).toBe(true);
    });
});

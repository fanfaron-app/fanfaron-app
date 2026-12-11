import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { installPdfPolyfills } from '#lib/pdf-polyfills.ts';

// Each test removes the native methods, as on Safari 16, then puts them back.
const saved = {
    transfer: Object.getOwnPropertyDescriptor(
        ArrayBuffer.prototype,
        'transferToFixedLength',
    ),
    response: Object.getOwnPropertyDescriptor(Response.prototype, 'bytes'),
    blob: Object.getOwnPropertyDescriptor(Blob.prototype, 'bytes'),
};

/** Put a saved method back, or remove the polyfill if there was none. */
function restore(
    target: object,
    name: string,
    descriptor: PropertyDescriptor | undefined,
) {
    if (descriptor) Object.defineProperty(target, name, descriptor);
    else Reflect.deleteProperty(target, name);
}

beforeEach(() => {
    Reflect.deleteProperty(ArrayBuffer.prototype, 'transferToFixedLength');
    Reflect.deleteProperty(Response.prototype, 'bytes');
    Reflect.deleteProperty(Blob.prototype, 'bytes');
});

afterEach(() => {
    restore(ArrayBuffer.prototype, 'transferToFixedLength', saved.transfer);
    restore(Response.prototype, 'bytes', saved.response);
    restore(Blob.prototype, 'bytes', saved.blob);
});

describe('installPdfPolyfills', () => {
    it('cuts a buffer to a length, keeping its start', () => {
        installPdfPolyfills();
        const buffer = new Uint8Array([1, 2, 3, 4]).buffer;
        const cut = buffer.transferToFixedLength(2);
        expect([...new Uint8Array(cut)]).toEqual([1, 2]);
    });

    it('pads a buffer with zeros, and keeps its length by default', () => {
        installPdfPolyfills();
        const buffer = new Uint8Array([1, 2]).buffer;
        expect([...new Uint8Array(buffer.transferToFixedLength(3))]).toEqual([
            1, 2, 0,
        ]);
        expect(buffer.transferToFixedLength().byteLength).toBe(2);
    });

    it('reads a response and a blob as bytes', async () => {
        installPdfPolyfills();
        const response = new Response(new Uint8Array([5, 6]));
        expect([...(await response.bytes())]).toEqual([5, 6]);
        const blob = new Blob([new Uint8Array([7])]);
        expect([...(await blob.bytes())]).toEqual([7]);
    });

    it('leaves native methods alone', () => {
        const targets = [
            [ArrayBuffer.prototype, 'transferToFixedLength'],
            [Response.prototype, 'bytes'],
            [Blob.prototype, 'bytes'],
        ] as const;
        const natives = targets.map(([target, name]) => {
            const native = () => undefined;
            Object.defineProperty(target, name, {
                configurable: true,
                writable: true,
                value: native,
            });
            return native;
        });
        installPdfPolyfills();
        targets.forEach(([target, name], i) => {
            expect(Reflect.get(target, name)).toBe(natives[i]);
        });
    });
});

// What the legacy build of pdf.js calls without polyfilling it. pdf.js 6 aims
// its legacy build at Safari 18, so these are the gaps that leave Safari 16.x
// and 17.x (every browser on an iPhone stuck on iOS 16 or 17) without sheet
// music. Imported by the page before pdf.js, and by the worker module before
// the pdf.js worker.
//
// - `ArrayBuffer.prototype.transferToFixedLength` (Safari 17.4): the worker
//   packs every font it sends to the page with it. Without it, no font reaches
//   the page, and a score loses every note, since notes are glyphs. No error
//   shows: the page renders almost blank.
// - `Response.prototype.bytes` (Safari 18): how pdf.js fetches its standard
//   fonts, its wasm decoders and its colour profiles.
// - `Blob.prototype.bytes` (Safari 18): used when pdf.js saves edited images.

/** Add the methods pdf.js needs where the browser lacks them. */
export function installPdfPolyfills(): void {
    if (!('transferToFixedLength' in ArrayBuffer.prototype)) {
        Object.defineProperty(ArrayBuffer.prototype, 'transferToFixedLength', {
            configurable: true,
            writable: true,
            // A copy: the original stays usable, which is more than the native
            // method allows and harmless, since pdf.js drops it right after.
            value: function transferToFixedLength(
                this: ArrayBuffer,
                newLength: number = this.byteLength,
            ): ArrayBuffer {
                const copy = new ArrayBuffer(newLength);
                const length = Math.min(newLength, this.byteLength);
                new Uint8Array(copy).set(new Uint8Array(this, 0, length));
                return copy;
            },
        });
    }
    for (const proto of [Response.prototype, Blob.prototype]) {
        if (!('bytes' in proto)) {
            Object.defineProperty(proto, 'bytes', {
                configurable: true,
                writable: true,
                value: async function bytes(
                    this: Response | Blob,
                ): Promise<Uint8Array> {
                    return new Uint8Array(await this.arrayBuffer());
                },
            });
        }
    }
}

installPdfPolyfills();

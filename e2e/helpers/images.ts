import { expect, type Locator, type Page } from '@playwright/test';

/** A PNG of one opaque colour, drawn by the browser at the size asked for. */
export async function opaquePng(
    page: Page,
    width: number,
    height: number,
): Promise<Buffer> {
    const data = await page.evaluate(
        ([w, h]) => {
            const canvas = document.createElement('canvas');
            canvas.width = w;
            canvas.height = h;
            const context = canvas.getContext('2d');
            if (context) {
                context.fillStyle = '#b48a28';
                context.fillRect(0, 0, w, h);
            }
            return canvas.toDataURL('image/png').split(',')[1];
        },
        [width, height],
    );
    return Buffer.from(data, 'base64');
}

/** The size of the file an image shows, and the opacity of some of its
 *  pixels, read from its bytes rather than from the screen. The bytes come
 *  through Playwright: the uploads are on another origin, without CORS. A
 *  blob URL is drawn from the image itself. */
export async function imageFacts(
    image: Locator,
    points: [number, number][] = [],
): Promise<{ width: number; height: number; alpha: number[] }> {
    // A stored image gets its src only once the app has the file. Until then
    // the image shows with no src, and fetching an empty src returns the
    // app's page instead of the image.
    let src = '';
    await expect
        .poll(
            async () => {
                src = await image.evaluate((img: HTMLImageElement) =>
                    img.complete && img.naturalWidth > 0 ? img.currentSrc : '',
                );
                return src;
            },
            { message: 'The image has loaded' },
        )
        .not.toBe('');
    const bytes = src.startsWith('blob:')
        ? null
        : (await (await image.page().request.get(src)).body()).toString(
              'base64',
          );
    return image.evaluate(
        async (img: HTMLImageElement, { data, at }) => {
            // A blob URL is often revoked once shown: the image itself is
            // drawn then, which a same-origin blob does not taint.
            const source = data
                ? await createImageBitmap(
                      new Blob([
                          Uint8Array.from(atob(data), (c) => c.charCodeAt(0)),
                      ]),
                  )
                : img;
            const canvas = document.createElement('canvas');
            const width = data
                ? (source as ImageBitmap).width
                : img.naturalWidth;
            const height = data
                ? (source as ImageBitmap).height
                : img.naturalHeight;
            canvas.width = width;
            canvas.height = height;
            const context = canvas.getContext('2d');
            context?.drawImage(source, 0, 0);
            const alpha = at.map(
                ([x, y]) => context?.getImageData(x, y, 1, 1).data[3] ?? -1,
            );
            return { width, height, alpha };
        },
        { data: bytes, at: points },
    );
}

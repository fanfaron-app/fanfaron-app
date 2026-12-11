/** Apple devices do not handle `geo:` links (WebKit bug 189985): iOS Safari
 *  shows "the address is not valid". They get a maps.apple.com link instead,
 *  which opens the system Maps app. iPadOS reports itself as a Mac, so
 *  "Macintosh" covers iPads as well as Macs. The test is on the device, not on
 *  Capacitor, because the web app on an iPhone is the "web" platform. */
function isAppleDevice(): boolean {
    return /iPhone|iPad|iPod|Macintosh/.test(navigator.userAgent);
}

/** Build a map link for the location. Everywhere but Apple devices it is a
 *  `geo:` URI, so the system opens the map app the person chose (Android shows
 *  an app picker). */
export function buildMapUrl(
    location: string | null,
    lat: number | null,
    lon: number | null,
): string | null {
    const hasCoords = lat != null && lon != null;
    if (!location && !hasCoords) return null;
    if (isAppleDevice()) {
        const query = encodeURIComponent(location || `${lat},${lon}`);
        const ll = hasCoords ? `&ll=${lat},${lon}` : '';
        return `https://maps.apple.com/?q=${query}${ll}`;
    }
    if (hasCoords) {
        // The point goes in the path too, for apps that only read RFC 5870
        // coordinates. `q` is the Android extension that adds the label. The
        // label is wrapped in parentheses, so it must not contain any.
        const label = location
            ? `(${encodeURIComponent(location.replace(/[()]/g, ''))})`
            : '';
        return `geo:${lat},${lon}?q=${lat},${lon}${label}`;
    }
    return `geo:0,0?q=${encodeURIComponent(location ?? '')}`;
}

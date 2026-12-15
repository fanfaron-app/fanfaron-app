/** The message the service worker sends to an open window of the app when a
 *  notification is tapped. */
export const NOTIFICATION_TAP = 'notification-tap';

/** The page of the app a notification opens, or null when it carries none the
 *  app should follow. Only the pages of a band are opened. */
export function notificationLink(value: unknown): string | null {
    return typeof value === 'string' && value.startsWith('/fanfare/')
        ? value
        : null;
}

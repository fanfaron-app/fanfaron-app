import { formatPhone } from '#lib/phone.ts';
import type { User } from '#lib/stores/auth.ts';

/** What the user signs in with: the email, or else the phone number in its
 *  national format. A board member invites them with the same value. */
export function accountIdentifier(user: Pick<User, 'email' | 'phone'>): string {
    if (user.email) return user.email;
    return user.phone ? formatPhone(user.phone) : '';
}

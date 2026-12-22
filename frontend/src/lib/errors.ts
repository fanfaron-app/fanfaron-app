import { CONTACT_EMAIL } from '#lib/contact.ts';
import * as m from '#lib/paraglide/messages.js';

type Params = Record<string, unknown>;

/** Turn a param into what a message prints; a missing one prints nothing. */
const p = (params: Params, key: string): string => String(params[key] ?? '');

/** A file name to print; the server sends an empty one when nothing in the
 * original name was safe to keep. */
const fileName = (params: Params): string =>
    p(params, 'name') || m.apiError_unnamedFile();

/** One localized message per stable error code the API returns. The keys mirror
 * `ErrorCode` in the backend's `fanfaron/errors.py`. */
const MESSAGES = {
    not_found: () => m.apiError_notFound(),
    forbidden: () => m.apiError_forbidden(),
    section_disabled: () => m.apiError_sectionDisabled(),
    band_scheduled_for_deletion: () => m.apiError_bandScheduledForDeletion(),
    name_required: () => m.apiError_nameRequired(),
    phone_not_supported: () => m.apiError_phoneNotSupported(),
    phone_not_mobile: () => m.apiError_phoneNotMobile(),
    sms_unavailable: () => m.apiError_smsUnavailable(),
    too_many_requests: () => m.apiError_tooManyRequests(),
    otp_send_failed: () => m.apiError_otpSendFailed(),
    too_many_attempts: () => m.apiError_tooManyAttempts(),
    invalid_code: () => m.apiError_invalidCode(),
    account_suspended: () =>
        m.apiError_accountSuspended({ email: CONTACT_EMAIL }),
    identity_already_owned: () => m.apiError_identityAlreadyOwned(),
    last_identity: () => m.apiError_lastIdentity(),
    too_many_exports: () => m.apiError_tooManyExports(),
    board_handover_required: (x) =>
        m.apiError_boardHandoverRequired({ bands: p(x, 'bands') }),
    image_too_large: (x) =>
        m.apiError_imageTooLarge({ max_mb: p(x, 'max_mb') }),
    image_type_not_allowed: () => m.apiError_imageTypeNotAllowed(),
    image_too_many_pixels: (x) =>
        m.apiError_imageTooManyPixels({ max_mp: p(x, 'max_mp') }),
    file_too_large: (x) =>
        m.apiError_fileTooLarge({ name: fileName(x), max_mb: p(x, 'max_mb') }),
    file_type_not_allowed: (x) =>
        m.apiError_fileTypeNotAllowed({ name: fileName(x) }),
    pdf_required: (x) => m.apiError_pdfRequired({ name: fileName(x) }),
    too_many_attachments: (x) =>
        m.apiError_tooManyAttachments({ max: p(x, 'max') }),
    storage_quota_exceeded: (x) =>
        m.apiError_storageQuotaExceeded({ quota_gb: p(x, 'quota_gb') }),
    too_many_arrangers: (x) =>
        m.apiError_tooManyArrangers({ max: p(x, 'max') }),
    too_many_parts: (x) => m.apiError_tooManyParts({ max: p(x, 'max') }),
    part_needs_instrument: () => m.apiError_partNeedsInstrument(),
    part_required: () => m.apiError_partRequired(),
    invalid_instrument: () => m.apiError_invalidInstrument(),
    instrument_already_listed: () => m.apiError_instrumentAlreadyListed(),
    instrument_required: () => m.apiError_instrumentRequired(),
    last_instrument: () => m.apiError_lastInstrument(),
    invalid_organizers: () => m.apiError_invalidOrganizers(),
    invalid_all_day_dates: () => m.apiError_invalidAllDayDates(),
    end_before_start: () => m.apiError_endBeforeStart(),
    setlist_already_attached: () => m.apiError_setlistAlreadyAttached(),
    deletion_already_requested: () => m.apiError_deletionAlreadyRequested(),
    no_deletion_pending: () => m.apiError_noDeletionPending(),
    expense_not_pending: () => m.apiError_expenseNotPending(),
    reimbursed_above_spent: () => m.apiError_reimbursedAboveSpent(),
    expense_category_name_taken: () => m.apiError_expenseCategoryNameTaken(),
    last_musician_guest: () => m.apiError_lastMusicianGuest(),
    last_musician_leave: () => m.apiError_lastMusicianLeave(),
    last_board_member: () => m.apiError_lastBoardMember(),
    last_board_member_leave: () => m.apiError_lastBoardMemberLeave(),
    payer_on_board: () => m.apiError_payerOnBoard(),
    too_many_invitations: () => m.apiError_tooManyInvitations(),
    unreachable_contact: () => m.apiError_unreachableContact(),
    already_member: () => m.apiError_alreadyMember(),
    board_needs_consent: () => m.apiError_boardNeedsConsent(),
    role_not_offered: () => m.apiError_roleNotOffered(),
    board_seat_needed: () => m.apiError_boardSeatNeeded(),
    band_creation_closed: () =>
        m.apiError_bandCreationClosed({ email: CONTACT_EMAIL }),
    band_creation_limit: (params) =>
        m.apiError_bandCreationLimit({ band: p(params, 'band') }),
    band_read_only: () => m.apiError_bandReadOnly(),
    client_outdated: () => m.apiError_clientOutdated(),
    not_pending_invitation: () => m.apiError_notPendingInvitation(),
    cancel_invitation_instead: () => m.apiError_cancelInvitationInstead(),
    musician_already_left: () => m.apiError_musicianAlreadyLeft(),
    use_leave_instead: () => m.apiError_useLeaveInstead(),
    invitation_not_found: () => m.apiError_invitationNotFound(),
    invitation_expired: () => m.apiError_invitationExpired(),
    band_unavailable: () => m.apiError_bandUnavailable(),
    band_not_accepting_members: () => m.apiError_bandNotAcceptingMembers(),
    demo_band: () => m.apiError_demoBand(),
    rejoin_refused: () => m.apiError_rejoinRefused(),
    billing_not_open: () => m.apiError_billingNotOpen(),
    demo_band_not_billed: () => m.apiError_demoBandNotBilled(),
    already_covered: () => m.apiError_alreadyCovered(),
    already_subscribed: () => m.apiError_alreadySubscribed(),
    not_subscribed: () => m.apiError_notSubscribed(),
    nothing_due: () => m.apiError_nothingDue(),
    invalid_iban: () => m.apiError_invalidIban(),
    payment_refused: () => m.apiError_paymentRefused(),
    payment_unavailable: () => m.apiError_paymentUnavailable(),
    terms_outdated: () => m.apiError_termsOutdated(),
    immediate_start_required: () => m.apiError_immediateStartRequired(),
    no_account_to_reuse: () => m.apiError_noAccountToReuse(),
    email_required: () => m.apiError_emailRequired(),
    amount_too_low: () => m.apiError_amountTooLow(),
    amount_too_high: () => m.apiError_amountTooHigh(),
} satisfies Record<string, (params: Params) => string>;

/** Every stable error code the API returns. */
export type ErrorCode = keyof typeof MESSAGES;

/** The localized message for an API error body, or `fallback` when the body
 * carries no known code. The English `detail` is never shown. */
export function apiErrorMessage(body: unknown, fallback: () => string): string {
    if (typeof body !== 'object' || body === null) return fallback();
    const { code, params } = body as { code?: unknown; params?: unknown };
    if (typeof code !== 'string' || !Object.hasOwn(MESSAGES, code)) {
        return fallback();
    }
    const values =
        typeof params === 'object' && params !== null ? (params as Params) : {};
    return MESSAGES[code as ErrorCode](values);
}

/** Read a failed response and return its localized message. A body that is not
 * JSON, such as a proxy's HTML error page, gets the fallback. */
export async function readApiError(
    response: Response,
    fallback: () => string,
): Promise<string> {
    const body = await response.json().catch(() => null);
    return apiErrorMessage(body, fallback);
}

/** A write the server answered with an error. Carries the response body, so
 *  the message is localized from its code where it is shown. */
export class WriteError extends Error {
    constructor(
        readonly body: unknown,
        readonly status: number,
    ) {
        super('Write refused');
        this.name = 'WriteError';
    }
}

/** Reject a mutation with the body of a failed response. */
export async function rejectWrite(response: Response): Promise<never> {
    const body = await response.json().catch(() => null);
    throw new WriteError(body, response.status);
}

/** Whether a write was refused with this code. */
export function refusedWith(err: unknown, code: ErrorCode): boolean {
    return (
        err instanceof WriteError &&
        (err.body as { code?: unknown } | null)?.code === code
    );
}

/** The message for a failed write. A refusal gets the message of its code, or
 *  `fallback` when it carries none. A request that never got an answer gets
 *  the connection error. */
export function writeErrorMessage(
    err: unknown,
    fallback: () => string,
): string {
    return err instanceof WriteError
        ? apiErrorMessage(err.body, fallback)
        : m.common_connectionError();
}

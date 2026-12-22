"""Stable error codes that the client can translate.

An error the user can read carries a `code` next to the English `detail`. The
client shows a localized message for the code and never displays `detail`,
which stays for logs and API readers. Some codes also carry `params`, the values
the localized message needs.

Kept free of project imports, like `fanfaron.schemas`: services import it too.
"""

from enum import StrEnum
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


class ErrorCode(StrEnum):
    """Every error code the API can return. The client has one message per code."""

    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"
    SECTION_DISABLED = "section_disabled"
    BAND_SCHEDULED_FOR_DELETION = "band_scheduled_for_deletion"
    NAME_REQUIRED = "name_required"
    BAND_CREATION_CLOSED = "band_creation_closed"
    BAND_CREATION_LIMIT = "band_creation_limit"
    BAND_READ_ONLY = "band_read_only"
    DEMO_BAND = "demo_band"
    CLIENT_OUTDATED = "client_outdated"

    # Login and identities
    PHONE_NOT_SUPPORTED = "phone_not_supported"
    PHONE_NOT_MOBILE = "phone_not_mobile"
    SMS_UNAVAILABLE = "sms_unavailable"
    TOO_MANY_REQUESTS = "too_many_requests"
    OTP_SEND_FAILED = "otp_send_failed"
    TOO_MANY_ATTEMPTS = "too_many_attempts"
    INVALID_CODE = "invalid_code"
    ACCOUNT_SUSPENDED = "account_suspended"
    IDENTITY_ALREADY_OWNED = "identity_already_owned"
    LAST_IDENTITY = "last_identity"
    TOO_MANY_EXPORTS = "too_many_exports"
    BOARD_HANDOVER_REQUIRED = "board_handover_required"

    # Uploads
    IMAGE_TOO_LARGE = "image_too_large"
    IMAGE_TYPE_NOT_ALLOWED = "image_type_not_allowed"
    IMAGE_TOO_MANY_PIXELS = "image_too_many_pixels"
    FILE_TOO_LARGE = "file_too_large"
    FILE_TYPE_NOT_ALLOWED = "file_type_not_allowed"
    PDF_REQUIRED = "pdf_required"
    TOO_MANY_ATTACHMENTS = "too_many_attachments"
    STORAGE_QUOTA_EXCEEDED = "storage_quota_exceeded"

    # Pieces, instruments, events, expenses
    TOO_MANY_ARRANGERS = "too_many_arrangers"
    TOO_MANY_PARTS = "too_many_parts"
    PART_NEEDS_INSTRUMENT = "part_needs_instrument"
    PART_REQUIRED = "part_required"
    INVALID_INSTRUMENT = "invalid_instrument"
    INSTRUMENT_ALREADY_LISTED = "instrument_already_listed"
    INSTRUMENT_REQUIRED = "instrument_required"
    LAST_INSTRUMENT = "last_instrument"
    INVALID_ORGANIZERS = "invalid_organizers"
    INVALID_ALL_DAY_DATES = "invalid_all_day_dates"
    END_BEFORE_START = "end_before_start"
    SETLIST_ALREADY_ATTACHED = "setlist_already_attached"
    DELETION_ALREADY_REQUESTED = "deletion_already_requested"
    NO_DELETION_PENDING = "no_deletion_pending"
    EXPENSE_NOT_PENDING = "expense_not_pending"
    REIMBURSED_ABOVE_SPENT = "reimbursed_above_spent"
    EXPENSE_CATEGORY_NAME_TAKEN = "expense_category_name_taken"

    # Membership and invitations
    LAST_MUSICIAN_GUEST = "last_musician_guest"
    LAST_MUSICIAN_LEAVE = "last_musician_leave"
    LAST_BOARD_MEMBER = "last_board_member"
    LAST_BOARD_MEMBER_LEAVE = "last_board_member_leave"
    PAYER_ON_BOARD = "payer_on_board"
    TOO_MANY_INVITATIONS = "too_many_invitations"
    UNREACHABLE_CONTACT = "unreachable_contact"
    ALREADY_MEMBER = "already_member"
    BOARD_NEEDS_CONSENT = "board_needs_consent"
    ROLE_NOT_OFFERED = "role_not_offered"
    BOARD_SEAT_NEEDED = "board_seat_needed"
    NOT_PENDING_INVITATION = "not_pending_invitation"
    CANCEL_INVITATION_INSTEAD = "cancel_invitation_instead"
    MUSICIAN_ALREADY_LEFT = "musician_already_left"
    USE_LEAVE_INSTEAD = "use_leave_instead"
    INVITATION_NOT_FOUND = "invitation_not_found"
    INVITATION_EXPIRED = "invitation_expired"
    BAND_UNAVAILABLE = "band_unavailable"
    BAND_NOT_ACCEPTING_MEMBERS = "band_not_accepting_members"
    REJOIN_REFUSED = "rejoin_refused"

    # Billing
    BILLING_NOT_OPEN = "billing_not_open"
    DEMO_BAND_NOT_BILLED = "demo_band_not_billed"
    ALREADY_COVERED = "already_covered"
    ALREADY_SUBSCRIBED = "already_subscribed"
    NOT_SUBSCRIBED = "not_subscribed"
    NOTHING_DUE = "nothing_due"
    INVALID_IBAN = "invalid_iban"
    PAYMENT_REFUSED = "payment_refused"
    PAYMENT_UNAVAILABLE = "payment_unavailable"
    TERMS_OUTDATED = "terms_outdated"
    IMMEDIATE_START_REQUIRED = "immediate_start_required"
    NO_ACCOUNT_TO_REUSE = "no_account_to_reuse"
    EMAIL_REQUIRED = "email_required"
    AMOUNT_TOO_LOW = "amount_too_low"
    AMOUNT_TOO_HIGH = "amount_too_high"


class ApiError(HTTPException):
    """An HTTP error with a stable code, rendered as `{detail, code, params}`."""

    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        detail: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Build the error. `detail` is the English text for logs and API readers."""
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
        self.params = params or {}


async def api_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Render an ApiError with its code and params next to the detail."""
    assert isinstance(exc, ApiError)
    content: dict[str, Any] = {"detail": exc.detail, "code": exc.code}
    if exc.params:
        content["params"] = exc.params

    return JSONResponse(content, status_code=exc.status_code, headers=exc.headers)

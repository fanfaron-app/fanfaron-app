from typing import Annotated

import phonenumbers
from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator

from fanfaron.config import settings


class InvalidIdentifierError(ValueError):
    """Raised when an identifier is neither a valid email nor phone."""


def normalize_identifier(raw: str) -> str:
    """Validate and normalize an email or phone number."""
    stripped = raw.strip()
    if "@" in stripped:
        return _normalize_email(stripped)

    return _normalize_phone(stripped)


def _normalize_email(value: str) -> str:
    """Validate an email address and fold it to the one form that identifies it.

    `email_validator` folds the domain and leaves the local part as it was typed,
    because RFC 5321 gives the destination server the only say over what its
    case means. What is decided here is an identity rather than a delivery, and
    the same mailbox reached under two casings has to be one account: unfolded,
    `Eloi@` and `eloi@` are two rows for one person, and every counter keyed on
    the identifier — cooldown, hourly cap, exponential backoff — starts over
    with each new casing, so thirty codes reach a mailbox that the backoff
    allows one of.

    Folded with `lower` and not `casefold`, which turns `ß` into `ss` and would
    merge two addresses that genuinely differ.
    """
    try:
        result = validate_email(value, check_deliverability=False)
    except EmailNotValidError as exc:
        raise InvalidIdentifierError(str(exc)) from exc

    return f"{result.local_part.lower()}@{result.domain}"


def _normalize_phone(value: str) -> str:
    """Validate and normalize a phone number to E.164."""
    try:
        parsed = phonenumbers.parse(value, settings.default_phone_country)
    except phonenumbers.NumberParseException as exc:
        raise InvalidIdentifierError(str(exc)) from exc

    if not phonenumbers.is_valid_number(parsed):
        raise InvalidIdentifierError(f"Invalid phone number: {value}")

    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


NormalizedIdentifier = Annotated[str, AfterValidator(normalize_identifier)]

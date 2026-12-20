import pytest

from fanfaron.services.identifier import InvalidIdentifierError, normalize_identifier


def test_normalize_email_folds_the_whole_address():
    """The local part too, not just the domain, which is all the library folds.

    Two casings of one mailbox are one account and one budget of codes; the
    address that comes out of here is what decides both.
    """
    assert normalize_identifier("User@Example.COM") == "user@example.com"


def test_normalize_email_agrees_with_itself_across_casings():
    """What the fold is for, stated as the invariant rather than as a value."""
    folded = {
        normalize_identifier(raw)
        for raw in ("eloi@example.com", "ELOI@EXAMPLE.COM", "Eloi@Example.Com")
    }

    assert len(folded) == 1


def test_normalize_email_keeps_a_sharp_s_whole():
    """`casefold` would write this `strasse@…` and merge two real addresses."""
    assert normalize_identifier("Straße@example.com") == "straße@example.com"


def test_normalize_email_with_whitespace():
    """Spaces around an e-mail address are dropped."""
    assert normalize_identifier("  user@example.com  ") == "user@example.com"


def test_normalize_email_invalid():
    """An e-mail address with no domain is refused."""
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("not-an-email@")


def test_normalize_phone_e164():
    """A phone number already in E.164 form stays as it is."""
    assert normalize_identifier("+33612345678") == "+33612345678"


def test_normalize_phone_national():
    """A French national number with spaces becomes E.164."""
    assert normalize_identifier("06 12 34 56 78") == "+33612345678"


def test_normalize_phone_compact():
    """A French national number with no separators becomes E.164."""
    assert normalize_identifier("0612345678") == "+33612345678"


def test_normalize_phone_dots():
    """A French national number with dots becomes E.164."""
    assert normalize_identifier("06.12.34.56.78") == "+33612345678"


def test_normalize_phone_dashes():
    """A French national number with dashes becomes E.164."""
    assert normalize_identifier("06-12-34-56-78") == "+33612345678"


def test_normalize_phone_intl_spaces():
    """An international number with spaces becomes E.164 without them."""
    assert normalize_identifier("+33 6 12 34 56 78") == "+33612345678"


def test_normalize_garbage():
    """Text that is neither an e-mail address nor a phone number is refused."""
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("not-a-valid-input")


def test_normalize_empty():
    """An empty identifier is refused."""
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("")


def test_normalize_phone_too_short():
    """A phone number that is too short is refused."""
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("06")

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
    assert normalize_identifier("  user@example.com  ") == "user@example.com"


def test_normalize_email_invalid():
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("not-an-email@")


def test_normalize_phone_e164():
    assert normalize_identifier("+33612345678") == "+33612345678"


def test_normalize_phone_national():
    assert normalize_identifier("06 12 34 56 78") == "+33612345678"


def test_normalize_phone_compact():
    assert normalize_identifier("0612345678") == "+33612345678"


def test_normalize_phone_dots():
    assert normalize_identifier("06.12.34.56.78") == "+33612345678"


def test_normalize_phone_dashes():
    assert normalize_identifier("06-12-34-56-78") == "+33612345678"


def test_normalize_phone_intl_spaces():
    assert normalize_identifier("+33 6 12 34 56 78") == "+33612345678"


def test_normalize_garbage():
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("not-a-valid-input")


def test_normalize_empty():
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("")


def test_normalize_phone_too_short():
    with pytest.raises(InvalidIdentifierError):
        normalize_identifier("06")

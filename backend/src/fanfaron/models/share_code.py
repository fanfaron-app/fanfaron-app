import secrets
import string

from sqlmodel import Field, SQLModel

_ALPHABET = string.ascii_letters + string.digits

# 62⁸ codes, about 2 × 10¹⁴: too many to guess one that exists.
SHARE_CODE_LENGTH = 8


def new_share_code() -> str:
    """A random code for the short link to a row."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(SHARE_CODE_LENGTH))


class ShareCodeMixin(SQLModel):
    """The code of the short link to an event, a piece, a setlist or an
    announcement.

    It is made with the row, so the app has it before anyone shares. The code
    is random and cannot be guessed: whoever holds it was sent it.
    """

    share_code: str = Field(
        default_factory=new_share_code, max_length=16, unique=True, index=True
    )

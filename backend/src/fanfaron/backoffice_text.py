"""Texts the services give the backoffice to show, in English in the code.

`backoffice_text` only marks a text, so that `just i18n` puts it in the
backoffice catalog. The backoffice translates it when it shows it.
"""


def backoffice_text(text: str) -> str:
    """Mark a text for the backoffice catalog, and give it back as it is."""
    return text


class BackofficeError(Exception):
    """A refusal the backoffice shows to the team, translated there.

    The values stay apart from the text, so the translation can place them.
    """

    def __init__(self, text: str, **values: str) -> None:
        """Keep the text and its values."""
        super().__init__(text % values if values else text)
        self.text = text
        self.values = values

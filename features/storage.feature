Feature: Storage of a band's files

  A band may store 5 GB of files in all: the parts of its pieces, and the
  attachments of its pieces, events, groups of events, announcements and
  expenses. The band's logo, the musicians' profile pictures, the invoices and
  the exports do not count.

  Rule: An upload that would take the band past its storage is refused

    The whole upload is refused and nothing of it is stored. The message gives
    the band's storage and asks to delete files the band no longer needs. When
    the same change also removes files, the room they free is counted.

  Rule: The team sees what the bands store

    The backoffice home lists the bands that store the most, with their number
    of files, their size and their share of the 5 GB. A band past 80% of it is
    marked as nearly full. The total of all bands closes the list. Demo bands
    are not counted.

Feature: Storage of a band's files

  A band may store 5 GB of files in all, unless the team sets it another
  quota: the parts of its pieces, and the
  attachments of its pieces, events, groups of events, announcements and
  expenses. The band's logo, the musicians' profile pictures, the invoices and
  the exports do not count.

  Rule: An upload that would take the band past its storage is refused

    The whole upload is refused and nothing of it is stored. The message gives
    the band's storage and asks to delete files the band no longer needs. When
    the same change also removes files, the room they free is counted.

    @member
    Scenario: A piece too big for the band's storage is refused
      Given there is sheet music in the library
      And the band has no room left for files
      And I am logged in as a member
      And I navigate to the new piece page
      When I fill in "Title" with "Sir Duke"
      And I attach the part file "Sir Duke - Trumpet.pdf"
      And I click the "Create piece" button
      Then I see the text "The band's storage is full"
      When I navigate to the sheet music page
      Then the piece "Sir Duke" is not in the list

  Rule: The team sees what the bands store

    The backend tests cover this rule and the next one (test_admin_home,
    test_admin_forms, test_services_storage_quota).

    The backoffice home lists the bands that use the largest share of their
    quota, fullest first, with their number of files, their size and that
    share. A band past 80% of its quota is marked as nearly full, and a quota
    of its own is shown beside the share.
    The total of all bands closes the list. Demo bands are not counted. The
    band's page shows the same figures.

  Rule: The team sets a band's quota

    The team types the quota in whole gigabytes, 1 or more, on the band's form.
    An empty field gives the band the quota every band has. A quota below what
    the band already stores deletes nothing: the band keeps its files, and
    uploads are refused unless they replace files at least as large.

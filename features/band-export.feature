Feature: Band export

  The board can download everything the band holds, in standard formats, to
  keep it or to take it elsewhere. The sales terms promise it before a band
  left read-only is deleted. The export is one ZIP archive. It holds
  "fanfare.json", every record of the band, which another service can read
  back; "agenda.ics", the events for any calendar; the files as they were
  uploaded, sorted by folder; and a "README.txt", in the language of who
  asked for it, that describes the rest. The names of the files and folders
  are the same in every language.

  Rule: Only the board exports the band

    A board member asks for the export from the band's exports page. Other
    members do not see it.

    @board
    Scenario: A board member asks for the export of the band
      Given I am logged in as a board member
      When I ask for the export of the band
      Then the export of the band is being prepared

    @member
    Scenario: A member does not see the band export
      Given I am logged in as a member
      When I navigate to the band's exports page
      Then I do not see the band export

  Rule: The export is prepared in the background

    The archive can weigh more than 100 MB, so the server prepares it in the
    background. When it is ready, the board member who asked for it gets an
    e-mail with a link to the exports page, if their account has an address, and
    a push notification, if they enabled them. The exports page always shows
    the last export: being prepared, ready with its download link, or expired.
    Every board member can download it from there.

    @board
    Scenario: The export is ready to download
      Given I am logged in as a board member
      And there is sheet music in the library
      And I asked for the export of the band
      When the export is ready
      Then the exports page offers to download it
      And the archive holds "fanfare.json", "agenda.ics" and "README.txt"
      And the archive holds the sheet music files

  Rule: The export holds what the board sees in the app, nothing more

    The members' contact details, clothes and diet are in it as the board
    sees them in the app. Nothing about a member who left or never accepted
    is in it, apart from their name on the past records. The activity feed,
    the notification settings and each account's own data stay out: every
    member downloads their own data from the "Your data" page of
    the settings.

  Rule: The export stays available when the band cannot be changed

    A read-only band can be exported. So can a band whose deletion is
    scheduled: its pages are blocked, but the page shown in their place, where
    the board can cancel the deletion, also offers the export. The deletion
    notices link to it.

  Rule: An export lasts 7 days

    The download link works for 7 days, then the archive is deleted. A band
    gets one export a day: a second request the same day is refused and says
    when to try again.

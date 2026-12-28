Feature: Announcements

  Board members can create, edit, and delete announcements.
  Regular members can view announcements but not manage them.

  Rule: Board members manage announcements

    @board
    Scenario: View announcements page
      Given I am logged in as a board member
      And I navigate to the announcements page
      Then I see the heading "Announcements"

    @board
    Scenario: Create an announcement with title
      Given I am logged in as a board member
      And I navigate to the announcements page
      When I click the "New announcement" link
      And I fill in "Title (optional)" with "Test Title"
      And I fill in "Content" with "Test content body"
      And I click the "Post announcement" button
      Then I see the text "Test Title"
      And I see the text "Test content body"

    @board
    Scenario: Create an announcement without title
      Given I am logged in as a board member
      And I navigate to the announcements page
      When I click the "New announcement" link
      And I fill in "Content" with "No title announcement"
      And I click the "Post announcement" button
      Then I see the text "No title announcement"

    @board
    Scenario: Edit an announcement
      Given I am logged in as a board member
      And there is an announcement "Announcement to edit"
      And I navigate to the announcements page
      When I edit the announcement "Announcement to edit"
      And I update the announcement content with "Updated content"
      And I click the "Save" button
      Then I see the text "Updated content"

    @board
    Scenario: Delete an announcement
      Given I am logged in as a board member
      And there is an announcement "Announcement to delete"
      And I navigate to the announcements page
      When I delete the announcement "Announcement to delete"
      Then I do not see the text "Announcement to delete"

  Rule: Visiting announcements marks them as read

    @board
    Scenario: Visiting announcements marks them as read
      Given I am logged in as a board member
      And a new announcement exists
      Then the announcements navigation badge shows a count
      When I navigate to the announcements page
      Then the announcements navigation badge disappears

  Rule: Regular members can view but not manage announcements

    @member
    Scenario: Member sees announcements but not management controls
      Given I am logged in as a member
      And "Existing User" published the announcement "Rehearsal Moved"
      And I navigate to the announcements page
      Then I see the text "Rehearsal Moved"
      And I do not see the "New announcement" action
      When I open the announcement "Rehearsal Moved"
      Then I see the heading "Rehearsal Moved"
      And I do not see the "Edit" action

  Rule: Board members can attach files to announcements

    The files show as on an event: tiles that open pictures and PDFs in the
    viewer. A recording plays in the announcement.

    @board
    Scenario: Create an announcement with an image attachment
      Given I am logged in as a board member
      And I navigate to the announcements page
      When I click the "New announcement" link
      And I fill in "Content" with "Photo announcement"
      And I attach the announcement file "poster.png"
      And I click the "Post announcement" button
      Then I see the text "Photo announcement"
      When I open the announcement "Photo announcement"
      Then I see the "poster.png" button

    @board
    Scenario: Create an announcement with a PDF attachment
      Given I am logged in as a board member
      And I navigate to the announcements page
      When I click the "New announcement" link
      And I fill in "Content" with "Document announcement"
      And I attach the announcement file "programme.pdf"
      And I click the "Post announcement" button
      Then I see the text "Document announcement"
      When I open the announcement "Document announcement"
      Then I see the "programme.pdf" button
      When I open the file "programme.pdf"
      Then the viewer shows the pages of the PDF

    @board
    Scenario: Remove an attachment while editing
      Given I am logged in as a board member
      And I navigate to the announcements page
      When I click the "New announcement" link
      And I fill in "Content" with "Removable attachment"
      And I attach the announcement file "removeme.pdf"
      And I click the "Post announcement" button
      When I open the announcement "Removable attachment"
      Then I see the "removeme.pdf" button
      When I edit the announcement "Removable attachment"
      And I remove the announcement attachment "removeme.pdf"
      And I click the "Save" button
      Then the announcement "Removable attachment" has no file "removeme.pdf"

@autosave
Feature: Edit pages save on their own

  The pages that edit an event, a piece or a setlist have no Save button. A
  setlist's tunes save as they are added, removed or moved. A text field
  is saved when it is left, every other control as soon as it changes, so a
  half-typed text is never sent. Only what changed is sent, so a field that
  cannot be saved yet holds back nothing else. A save that goes through shows
  nothing; one that fails says so under its field. Creating something, and
  editing an announcement or an expense, still ask for an explicit save:
  readers should not see an announcement written piece by piece.

  Background:
    Given I am logged in as a board member

  Rule: A change is saved without a button

    @board
    Scenario: A field is saved when it is left
      Given there is an event "Autosaved Gig"
      And I navigate to the events page
      When I open the event "Autosaved Gig"
      And I click the "Edit" link
      Then I see the heading "Edit event"
      When I fill in "name" with "Autosaved Gig Renamed"
      And I leave the field
      Then the edit is saved
      When I reload the page
      Then the "name" field has value "Autosaved Gig Renamed"

    @board
    Scenario: Leaving the page saves the field still being typed in
      Given there is an event "Gig Left Mid Typing"
      And I navigate to the events page
      When I open the event "Gig Left Mid Typing"
      And I click the "Edit" link
      Then I see the heading "Edit event"
      When I fill in "name" with "Gig Saved On The Way Out"
      And I go back without leaving the field
      Then I see the text "Gig Saved On The Way Out"

  Rule: A field that cannot be saved yet holds back nothing else

    @board
    Scenario: A part left without an instrument does not hold back the title
      Given there is sheet music in the library
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      When I edit the piece
      And I take "Trumpet" off its part
      And I fill in "Title" with "Caravan Renamed"
      And I leave the field
      Then the edit is saved
      When I reload the page
      Then the "Title" field has value "Caravan Renamed"
      And a part is still for "Trumpet"

  Rule: Offline, an edit page is read-only

    @board
    Scenario: Nothing can be changed offline
      Given there is an event "Gig Changed Offline"
      And I navigate to the events page
      When I open the event "Gig Changed Offline"
      And I click the "Edit" link
      Then I see the heading "Edit event"
      And the "name" field has value "Gig Changed Offline"
      When I go offline
      Then the edit fields are read-only

  Rule: A change that could not be saved is not lost silently

    @board
    Scenario: Leaving after a failed save asks first
      Given there is an event "Gig The Server Refuses"
      And I navigate to the events page
      When I open the event "Gig The Server Refuses"
      And I click the "Edit" link
      Then I see the heading "Edit event"
      Given the server refuses to save edits
      And I fill in "name" with "Never Saved Name"
      And I leave the field
      Then I am told the edit is not saved
      When I go back without leaving the field
      Then I am asked whether to leave without saving

    @board
    Scenario: A field that could not be saved can be retried
      Given there is an event "Gig Saved On Retry"
      And I navigate to the events page
      When I open the event "Gig Saved On Retry"
      And I click the "Edit" link
      Then I see the heading "Edit event"
      Given the server refuses to save edits
      And I fill in "name" with "Gig Retried"
      And I leave the field
      Then I am told the edit is not saved
      When the server accepts edits again
      And I retry the save
      Then the edit is saved
      When I reload the page
      Then the "name" field has value "Gig Retried"

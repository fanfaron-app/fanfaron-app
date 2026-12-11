Feature: Home activity feed

  The home page is a reverse-chronological feed of what happened across the
  user's bands — events, scores, announcements, reimbursements and membership
  changes. Detailed audience/visibility, cascade-on-delete and retention rules
  are covered by the backend tests.

  An event shows with its day, since several share a name: "the event
  Rehearsal on Thu, Nov 17 was confirmed".

  Background:
    Given I am logged in as a board member

  Scenario: A new event appears in the feed
    Given I navigate to the new event page
    When I fill in "name" with "Feed Test Event"
    And I fill in "start date" with "2099-09-21T19:00"
    And I click the "Create event" button
    Then I see the heading "Feed Test Event"
    When I navigate to the activity page
    Then I see the text "Feed Test Event on Mon, Sep 21, 2099"

  Rule: An invitation to another band waits at the top of the feed

    The feed only points to the invitation: the answer is given on the
    invitation itself, opened like any other item of the feed.

    Scenario: An invitation is pinned above the feed and opens the invitation
      Given the band "Invited Band" has invited me
      When I navigate to the activity page
      Then the invitation from "Invited Band" is pinned above the feed
      When I open the invitation from "Invited Band"
      Then I see the "Join band" button
      When I reload the page
      Then I see the "Join band" button
      When I click the "Join band" button
      Then the feed shows no invitation

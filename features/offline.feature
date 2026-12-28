Feature: Offline access

  Musicians use the app on stage and in rehearsals, where there is often no
  network. The app starts without one, content seen while online stays readable
  offline, the library can be kept offline on purpose, and anything that would
  have to reach the server is turned off until it comes back. (Durable native
  storage is validated on the packaged app, not here.)

  Background:
    Given there is sheet music in the library

  Rule: The app starts with no network at all

    Everything below is code, and on the web that code is fetched before it can
    run — so a musician who opens the app in a cellar reaches none of it unless
    the app itself is on the device. It is kept there from the first visit, so a
    launch with no network reaches the app rather than the browser's own error
    page.

    The launch lands on the page it was left on, chrome and content alike, read
    back from the device — which only works if the session is restored before
    the page goes looking, since the cache is the user's own.

    A new version is offered as a reload rather than swapped in underneath, so
    nothing half-typed is lost to a deployment.

    @member
    Scenario: Launch the app again with no network
      Given I am logged in as a member
      And I navigate to the sheet music page
      And the app is kept on this device
      When I go offline
      And I launch the app again
      Then the app is running

  Rule: Content seen online stays readable offline

    A network that stalls, as a phone's does on its way out of coverage, sends
    no error: the requests just never come back. So what was seen last time
    shows at once on launch, and the server's answer replaces it when it comes.

    @board
    Scenario: Reopen the app on a network that stalls
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I see the text "Summer Gig"
      And the event list with "Summer Gig" is saved on this device
      When the network stalls
      And I launch the app again
      Then I see the text "Summer Gig" at once
      And the app is still waiting for the server

    @member
    Scenario: Read a cached piece offline
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      And I open the piece "Pata Pata"
      And I can read the piece's parts
      When I go offline
      And I open the piece "Caravan"
      Then I can read the piece's parts

    @board
    Scenario: Read a cached event offline
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And there is an event "Winter Concert"
      And I navigate to the events page
      And I open the event "Summer Gig"
      And I see the heading "Summer Gig"
      And I open the event "Winter Concert"
      And I see the heading "Winter Concert"
      When I go offline
      And I open the event "Summer Gig"
      Then I see the heading "Summer Gig"

    @board
    Scenario: Read a cached announcement offline
      Given I am logged in as a board member
      And there is an announcement "Rehearsal moved"
      And there is an announcement "New uniforms"
      And I navigate to the announcements page
      And I open the announcement "Rehearsal moved"
      And I see the heading "Rehearsal moved"
      And I open the announcement "New uniforms"
      And I see the heading "New uniforms"
      When I go offline
      And I open the announcement "Rehearsal moved"
      Then I see the heading "Rehearsal moved"

    @board
    Scenario: Open a short link offline that was opened before
      Given there is an event "Summer Parade"
      And I am logged in as a board member
      And I navigate to the events page
      And I open the event "Summer Parade"
      And I share it
      And I open the shared link
      And I see the heading "Summer Parade"
      And the app is kept on this device
      When I go offline
      And I open the shared link
      Then I see the heading "Summer Parade"

    @member
    Scenario: A library with only archived pieces says so offline
      Given I am logged in as a member
      And the piece "Caravan" is archived
      And I navigate to the sheet music page
      And I see the text "Every piece is archived."
      And the app is kept on this device
      When I go offline
      And I launch the app again
      Then I see the text "Every piece is archived."

    @board
    Scenario: Read a cached expense claim offline
      Given I am logged in as a board member
      And there are pending expense claims
      And I navigate to the expenses page
      And I open the musician "Existing User"
      And I open the claim "Gas"
      And I see the heading "No category"
      And I open the musician "Existing User"
      When I go offline
      And I open the claim "Gas"
      Then I see the heading "No category"

  Rule: The library can be kept offline, for the parts I play

    Ticking an instrument in the band's offline settings downloads the library —
    every piece's metadata, the parts written for that instrument, and what it
    takes to draw them — so any tune can be opened offline, even one never viewed
    before. A band writes a part per desk and a musician plays one or two, so
    nothing else comes down; every piece stays readable either way, and a part
    left out says so. The ticks are the whole setting: unticking them all clears
    the device.

    "What it takes to draw them" is not the files: a sheet that names a standard
    typeface without carrying it, or that holds a compressed scan, needs a font
    or a codec that is fetched when a page is drawn rather than when it is
    downloaded. Left to that, a library kept for the gig would come up blank at
    it. So they come down with the parts, once, and on Wi-Fi like everything
    else here.

    The parts of archived pieces stay off the device unless asked for: a band
    keeps years of tunes it no longer plays, and they would fill a phone for
    nothing. Their metadata still comes down, so they show as not kept.

    A whole library takes a while to come down, so another instrument can be
    ticked while one is downloading — it joins the queue instead of being turned
    away. An instrument already on the device only comes off once its download
    has settled.

    @member
    Scenario: Keep the parts for my own instrument offline
      Given I am logged in as a member
      And I navigate to the offline settings page
      When I keep the "Trombone" parts offline
      Then the "Trombone" parts are kept offline

    @member
    Scenario: Read a never-opened piece offline once the parts are kept
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      When I go offline
      And I open the piece "Pata Pata"
      Then I can read the piece's parts

    @member
    Scenario: Open a never-opened piece after launching the app again offline
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      And I navigate to the sheet music page
      And the app is kept on this device
      When I go offline
      And I launch the app again
      And I open the piece "Pata Pata"
      Then I can read the piece's parts

    @member
    Scenario: Scroll the whole piece list after launching the app again offline
      Given I am logged in as a member
      And the band has 25 more pieces
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      And I navigate to the sheet music page
      And the app is kept on this device
      When I go offline
      And I launch the app again
      And I scroll the piece list down to "Zydeco 25"
      Then I see the piece "Zydeco 25" in the list

    @member
    Scenario: Parts for the instruments I left out are not downloaded
      Given I am logged in as a member
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      When I go offline
      And I open the "Tuba" part
      Then the part is not available offline
      When I switch to the "Trombone" part
      Then the part is available offline

    @member
    Scenario: Keep a second instrument's parts too
      Given I am logged in as a member
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      When I keep the "Tuba" parts offline
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      And I go offline
      And I open the "Tuba" part
      Then the part is available offline

    @member
    Scenario: Tick a second instrument while the first is downloading
      Given I am logged in as a member
      And parts download slowly
      And I navigate to the offline settings page
      When I start keeping the "Trombone" parts offline
      Then the "Tuba" parts can be picked right away
      When I keep the "Tuba" parts offline
      And the library cannot sync again
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      And I go offline
      And I open the "Tuba" part
      Then the part is available offline

    @member
    Scenario: The parts of archived pieces are not kept offline
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And the piece "Pata Pata" is archived
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      When I go offline
      And I open the archived pieces
      And I open the piece "Pata Pata"
      And I view the part full-screen
      Then the part is not available offline

    @member
    Scenario: Keep the parts of archived pieces too
      Given I am logged in as a member
      And I have added the piece "Pata Pata"
      And the piece "Pata Pata" is archived
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      When I also keep archived pieces offline
      And I navigate to the sheet music page
      And I open the piece "Caravan"
      And I can read the piece's parts
      And I go offline
      And I open the archived pieces
      And I open the piece "Pata Pata"
      Then I can read the piece's parts

    @member
    Scenario: Stop keeping sheet music offline
      Given I am logged in as a member
      And I navigate to the offline settings page
      And I keep the "Trombone" parts offline
      When I stop keeping the "Trombone" parts offline
      Then nothing is kept offline

  Rule: Writing is turned off while offline

    Reading survives a lost network; writing does not. Anything that would have
    to reach the server dims rather than failing halfway, and tapping it says
    why. What only reads is never turned off: a link is still shared, and a part
    already on the device still opens.

    Turned off for as long as there is no network, and no longer. The app learns
    it has none from two places: what the system reports, and what requests
    actually do. The first can be wrong the moment the app starts, on a browser
    whose own reading of connectivity lags behind the interface — and nothing
    would ever correct it, since a link that never dropped never comes back
    either. A server that answers a request sent after that report is the proof
    that settles it.

    @board
    Scenario: Creating is turned off while offline
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And the "New event" action is available
      When I go offline
      Then the "New event" action is turned off
      When I tap the "New event" action
      Then I am told the action needs a connection
      When I go back online
      Then the "New event" action is available

    @board
    Scenario: Recording a musician's answer is turned off while offline
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I open the event "Summer Gig"
      And I see the heading "Summer Gig"
      And I open the musician list
      When I go offline
      Then the "Existing User's answer" action is turned off
      When I tap the "Existing User's answer" action
      Then I am told the action needs a connection

    @board
    Scenario: Recording in the attendance table is turned off while offline
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I select the "Table view" option
      And I see the attendance matrix with events and musicians
      When I go offline
      Then no cell of "Summer Gig" can be edited
      When I tap the cell of another musician for "Summer Gig"
      Then I am told the action needs a connection
      And that cell still has no answer

    @member
    Scenario: Answering an event is turned off while offline
      Given I am logged in as a member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I open the event "Summer Gig"
      And I see the heading "Summer Gig"
      When I go offline
      Then the "Present" action is turned off

    @member @slow
    Scenario: Writing comes back by itself once the server answers again
      Given I am logged in as a member
      And I open the band creation page
      # Once the service worker is ready, push registration sends a request.
      # Sent during the outage, it would end it before the probe has to.
      And the app is kept on this device
      And I fill in "Band name" with "Les Fromages de Rythme"
      And I choose "Trumpet" as my instrument
      And the server stops answering
      When I click the "Create band" button
      Then the "Create band" button is disabled
      When the server answers again
      Then the "Create band" button comes back without leaving the page

    @board
    Scenario: A wrong report at startup gives way to a server that answers
      Given the browser reports no network when it starts
      And I am logged in as a board member
      And there is an event "Summer Gig"
      When I navigate to the events page
      Then the "New event" action is available

    @board
    Scenario: Sharing an event still works offline
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I open the event "Summer Gig"
      And I see the heading "Summer Gig"
      When I go offline
      Then the "Share event" action is available

    @board @offline-refresh @slow
    Scenario: A page read during the outage refreshes once the server answers
      Given I am logged in as a board member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I see the text "Summer Gig"
      And the app is kept on this device
      And the server stops answering
      And the band adds the event "Night Rehearsal" meanwhile
      When I go to "Sheet music" in the navigation
      And I go to "Events" in the navigation
      Then I see the text "Summer Gig"
      And I do not see the text "Night Rehearsal"
      When the server answers again
      Then the text "Night Rehearsal" appears without leaving the page

  Rule: A form starts from what the server holds

    A form opened after the app was launched again starts from the server,
    never from the copy kept on the device. That copy may be days old, and
    saving a form filled from it would undo the changes made since. With no
    network, the form says it needs one.

    @board
    Scenario: A form opened after launching the app again offline waits for the network
      Given the band has the category "Meals" at "50%"
      And I am logged in as a board member
      And I open the expense-categories settings page
      And I open the category "Meals"
      And the app is kept on this device
      When I go offline
      And I launch the app again
      Then the failure blames the network

  Rule: A server that is down reads as offline, even when a proxy answers for it

    The app reaches the server through a proxy. When the server is down, for a
    deployment or after a crash, the proxy still answers, with an error page of
    its own. For the musician this is the same outage as a lost network. What
    was read stays readable and writing is turned off. Both come back by
    themselves with the server.

    Only the error page of the proxy counts. The server itself can refuse a
    request with the same status, for example when it cannot send text messages
    for now. That is an answer about the request, and the app stays online.

    @member
    Scenario: Read a cached event while the server is down
      Given I am logged in as a member
      And there is an event "Summer Gig"
      And I navigate to the events page
      And I open the event "Summer Gig"
      And I see the heading "Summer Gig"
      And the event "Summer Gig" is saved on this device
      And the server is down behind the proxy
      When I launch the app again
      Then I see the heading "Summer Gig"
      And the "Present" action is turned off

    @member @slow
    Scenario: Writing comes back by itself once the server is up again
      Given I am logged in as a member
      And I open the band creation page
      # Once the service worker is ready, push registration sends a request.
      # Sent during the outage, it would end it before the probe has to.
      And the app is kept on this device
      And I fill in "Band name" with "Les Fromages de Rythme"
      And I choose "Trumpet" as my instrument
      And the server is down behind the proxy
      When I click the "Create band" button
      Then the "Create band" button is disabled
      When the server answers again
      Then the "Create band" button comes back without leaving the page

    @board
    Scenario: A refusal from the server itself is not an outage
      Given I am logged in as a board member
      And the server refuses the announcements list for now
      When I navigate to the announcements page
      Then the failure does not blame the network

  Rule: A failure names the network only when the network is why

    A screen that blames the network for everything sends a musician to look at
    their signal when the cause is a server fault or a dead link. It also hides
    the one thing worth reporting, which is the code the failure came back with.

    So a failure names the network only when the app has a reason to think the
    network is why, and that reason is the same reading of connectivity the rest
    of the app uses — never a second one taken on the spot, which nothing would
    correct and which a browser lying about the network at startup would turn
    into a wrong label on every failure for the rest of the session.

    @board
    Scenario: A server fault is not blamed on the network
      Given the browser reports no network when it starts
      And I am logged in as a board member
      And the server errors on the announcements list
      When I navigate to the announcements page
      Then the failure does not blame the network

    @board
    Scenario: A failure that really is the network says so
      Given I am logged in as a board member
      And the announcements list cannot reach the server
      When I navigate to the announcements page
      Then the failure blames the network

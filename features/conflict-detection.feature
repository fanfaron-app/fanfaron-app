Feature: Schedule conflict detection

  Musicians who belong to multiple bands see warnings when events from
  different bands overlap or fall on the same day. Conflicts never block an
  answer: the detail's overlap card carries the same attendance button as the
  event list, so the clash is settled from where it is read, without opening
  the other band's event.

  Two levels of conflict:
  - Overlap: time ranges intersect (hard conflict).
  - Same day: same calendar day but no time overlap (soft warning).
  The list says the level in words, not by its colour alone. It also says
  when the other event is still to confirm, and gives my answer to it.
  Timed events without an end date can only trigger same-day warnings.
  An all-day event takes its days in full, cut in UTC: any event on one of
  its days overlaps it.

  Rule: Conflicts are detected in the event list

    Scenario: Overlapping events show conflict indicator in list
      Given a musician belongs to two bands
      And band A has an event "Rehearsal A" from 19:00 to 21:00 on 2027-06-15
      And band B has an event "Concert B" from 20:00 to 23:00 on 2027-06-15
      And band B's event "Concert B" is still to confirm
      When the musician views band A's event list
      Then "Rehearsal A" shows a conflict indicator
      And the conflict mentions "Concert B" from band B
      And the conflict says "Concert B" is still to confirm

    Scenario: Same-day events show a softer warning in list
      Given a musician belongs to two bands
      And band A has an event "Morning rehearsal" from 10:00 to 12:00 on 2027-06-15
      And band B has an event "Evening concert" from 20:00 to 23:00 on 2027-06-15
      When the musician views band A's event list
      Then "Morning rehearsal" shows a same-day warning
      And the warning mentions "Evening concert" from band B

    Scenario: An event on a middle day of an all-day event overlaps it
      Given a musician belongs to two bands
      And band A has an event "Rehearsal A" from 19:00 to 21:00 on 2027-06-16
      And band B has an all-day event "Residency B" from 2027-06-15 to 2027-06-17
      When the musician views band A's event list
      Then "Rehearsal A" shows a conflict indicator
      And the conflict mentions "Residency B" from band B

    Scenario: No conflict for events on different days
      Given a musician belongs to two bands
      And band A has an event on 2027-06-15
      And band B has an event on 2027-06-16
      When the musician views band A's event list
      Then no conflict indicator is shown

  Rule: Event detail shows conflict information

    Scenario: Event detail shows conflicting event with link
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      When the musician views the event detail in band A
      Then they see a conflict warning with a link to the event in band B

    # Band A is answered first: the button must write to the band it names, not
    # to the event whose page it sits on.
    Scenario: Answering the conflicting event from the overlap card
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      And the musician has responded "Absent" to the event in band A
      When the musician views the event detail in band A
      And they answer "Present" on the conflicting event
      Then their answer on the event in band B is "Present"
      And their answer on the event in band A is "Absent"

  Rule: Unanswered conflicts are highlighted

    Scenario: Unanswered conflict is highlighted more prominently
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      And the musician has not responded to either event
      When the musician views the event list
      Then the conflict indicator is visually emphasized

    Scenario: Conflict remains visible after responding
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      And the musician has responded "Present" to both events
      When the musician views the event list
      Then the conflict indicator is still shown
      But it is no longer emphasized

    Scenario: Conflict resolved by absence is not emphasized
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      And the musician has responded "Absent" to the event in band B
      When the musician views the event list
      Then the conflict indicator is still shown
      But it is no longer emphasized

  Rule: In the list of all the bands, a clash shows once

    Both events of a clash are in that list. They are shown together, in one
    frame that says the kind of clash, rather than each in a box under the
    other. The frame counts the bands from three on. A clash with an event
    that is not in the list keeps its box.

    Scenario: The events of a clash share one frame
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      When the musician views the list of all their bands
      Then "Event A" and "Event B" are shown together under "At the same time"
      And no conflict box is shown

    Scenario: A settled clash says which band the musician plays with
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      And the musician has responded "Present" to the event in band A
      And the musician has responded "Absent" to the event in band B
      When the musician views the list of all their bands
      Then the clash says the musician plays with band A

    # The agenda opens on the first event ahead, just under the Today mark,
    # with the past above it. In a clash, it opens on the whole frame.
    Scenario: The agenda opens on a clash ahead with its heading in view
      Given a musician belongs to two bands
      And band A had an event "Rehearsal A" yesterday
      And both bands have overlapping events in an hour
      When the musician views the list of all their bands
      Then the heading of the clash shows at the top of the list

  Rule: A musician of several bands may hide the clashes in the list

    The switch is in the filters of the event list, but it is not a filter: it
    does not count in the filters badge, and resetting the filters leaves it.
    Hidden clashes leave the rows: no box, no warning tint, and in the list of
    all the bands no shared frame. The event page still shows its clashes. The
    device keeps the choice for each band, as it keeps the filters. A musician
    of one band has no clashes, and no switch.

    Scenario: Hidden clashes leave the list of a band
      Given a musician belongs to two bands
      And band A has an event "Rehearsal A" from 19:00 to 21:00 on 2027-06-15
      And band B has an event "Concert B" from 20:00 to 23:00 on 2027-06-15
      When the musician views band A's event list
      And they hide the schedule clashes
      Then "Rehearsal A" shows no conflict box
      And the filters badge shows no filter
      When the musician views band A's event list
      Then "Rehearsal A" shows no conflict box

    Scenario: Resetting the filters keeps the clashes hidden
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      When the musician views band A's event list
      And they hide the schedule clashes
      And I open the filters
      And I toggle the "Confirmed" checkbox
      And I click the "Reset filters" button
      And I close the filters
      Then "Event A" shows no conflict box

    Scenario: Hidden clashes no longer share a frame
      Given a musician belongs to two bands
      And both bands have overlapping events on 2027-06-15
      When the musician views the list of all their bands
      And they hide the schedule clashes
      Then "Event A" and "Event B" are not shown together
      And no conflict box is shown

    Scenario: A musician of one band has no clashes switch
      Given a musician belongs to two bands
      And the musician has left band B
      When the musician views band A's event list
      And I open the filters
      Then the filters have no schedule clashes switch

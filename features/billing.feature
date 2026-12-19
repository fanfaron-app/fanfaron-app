Feature: Band cover and read-only bands

  A band is free for its first six months. After that it needs cover: a paid
  subscription, or time offered by the Fanfaron team. A band without cover is
  read-only: everyone still reads it, nobody changes it. The paid subscription,
  still to come, is in planned/billing.feature.

  The suite runs with billing launched and with cover on the seeded bands. A
  scenario about a band without cover takes it back. The rules with no
  scenario here are covered by the backend tests (test_services_cover,
  test_routers_cover, test_admin_band_cover, test_services_cover_reminders):
  they turn on dates, the backoffice and messages, which the browser cannot
  drive.

  Rule: Every band starts with six free months

    The six months start when the band is created. The bands created before
    billing is launched start theirs on the launch date. Before the launch date
    every band is covered.

  Rule: The team offers cover from the backoffice

    The team can offer a band some months, or cover with no end, and take it
    back. Offered months come after the free months and after every cover the
    band already has. Every payment, by SEPA direct debit, bank transfer or
    card, will go through the payment provider: the team records no payment by
    hand.

  Rule: The native apps do not lead to a subscription

    The app stores do not allow an app to send its users to pay elsewhere.
    The Android and iOS apps say nothing of the subscription: no subscription
    page, nothing in the settings, and a read-only band only says that the
    details went to the board. The website tells the board how to reopen the
    band.

    The legal pages of the native apps say nothing of the subscription either:
    not the free months and the read-only band of the terms of use, not the
    payment provider and the invoices of the privacy policy, and no link to
    the sales terms.

    The links of the billing e-mails and text messages open in the browser,
    even on a phone where the Android app is installed.

  Rule: The prices are public

    The website shows the prices to anyone, with no account: the free
    months, then the monthly and the yearly price. The home page says what a
    band costs. The footer of the pages seen without an account links to
    the prices. The form that creates a band says what it will cost.
    The native apps show none of it (see above). Before billing starts, the
    page says when payments open. While no price is set, the page and the
    form give no amount.

    Scenario: A visitor reads the prices
      Given I am on the login page
      Then I see the text "6 months free, then €10 a month per band"
      And I see the text "Then €10 a month or €100 a year, for the whole band, whatever its number of musicians."
      When I click the "Pricing" link
      Then I see the heading "6 months free"
      And the pricing shows "€10" a month and "€100" a year

    Scenario: The band creation form says what the band will cost
      Given I open the band creation page
      Then I see the text "Free for 6 months, then €10 a month or €100 a year."

  Rule: The board is told before the band becomes read-only

    Each board member gets an e-mail about 30 days before the end of the
    cover, 7 days before, and on the day the band becomes read-only. The
    e-mail links to the subscription on the website. A board member with no
    e-mail address gets the same reminders by SMS instead, with the link. The
    board also gets a notification 7 days before and on the day. It only
    states what happens to the band, when, and that the details went to the
    board. A band that gets cover in the meantime gets no further reminder;
    when its new cover runs out, the reminders start again. Members who are not
    on the board get none.

  Rule: A read-only band stays readable, but nobody can change it

    A banner says so on every page of the band. Members are told that its
    subscription expired and that the board can renew it; the native apps,
    which say nothing of payment, only tell them to contact the board. On the website, the board is told how to reopen the band. Every
    control that would change the band is greyed out, and a tap on one says
    why. The invitation links are frozen. Each musician still manages what is
    theirs: profile, notifications, language, leaving the band. The board can
    still remove a member, change who sits on the board and delete the band.
    The server refuses every other change, so an older app cannot get round it.

    @member
    Scenario: A member sees that the band is read-only
      Given the band is read-only
      And I am logged in as a member
      When I navigate to the events page
      Then the band says it is read-only
      And I see the text "Its subscription has expired"
      And I see the text "The band’s board can renew it"

    @board
    Scenario: The board finds on the website how to reopen the band
      Given the band is read-only
      And I am logged in as a board member
      When I navigate to the events page
      Then the band says it is read-only
      And I see the "Manage the subscription" link

    @board
    Scenario: A change is refused, and the app says why
      Given the band is read-only
      And I am logged in as a board member
      When I navigate to the events page
      And I try to create an event
      Then I see the text "Test Fanfare is read-only: nothing in it can be changed."
      And I am still on the events page

    @board
    Scenario: A band with cover shows no banner
      Given I am logged in as a board member
      When I navigate to the events page
      Then the band does not say it is read-only

    Scenario: An invitation link sent earlier is frozen
      Given a board member has created an invitation link for their band
      And the band is read-only
      When I open the invitation link as a new user
      Then I see the text "This band does not take new members for now"

  Rule: Nobody can create a band while on the board of a band without cover

    A band in its free months or read-only blocks its board members from
    creating another band. A band with cover does not, and neither does a user
    the team allowed to create bands. Being named to the board of another band
    is never blocked. The entry to create a band stays in the settings menu. Its page
    says why, and on the website it leads to the subscription of the band that
    holds the account back.

    Creation opens to every account on the day billing starts, when this rule
    starts to apply. Before that, a deployment can keep it to the accounts the
    team allowed.

    @board
    Scenario: The profile says why no band can be created
      Given the band is in its free months
      And I am logged in as a board member
      When I navigate to the profile page
      And I click the "Create a band" link
      Then I see the text "which has no subscription yet"
      And I see the "Manage the subscription" link

  Rule: A board member with no e-mail address is asked to add one

    Some messages for the board only come by e-mail. A board member who signs
    in by phone only is asked to add an address on every page of the band,
    from the band's second month on, so its first steps are not crowded. The
    request can be put off for a month, except when the band's cover is at
    stake: while the band is read-only, or when its cover ends within the
    month. Then, on the website, it says that the news about the subscription
    only comes by e-mail.

    @board
    Scenario: A board member who signs in by phone is asked for an address
      Given the band was created two months ago
      And my profile has only a phone number
      And I am logged in as a board member
      When I navigate to the events page
      Then I see the text "Add an email address"
      And I see the text "Never any advertising."
      When I click the "Later" button
      Then I do not see the text "Add an email address"

    @board
    Scenario: A band in its first month is not asked yet
      Given my profile has only a phone number
      And I am logged in as a board member
      When I navigate to the events page
      Then I do not see the text "Add an email address"

    @board
    Scenario: The request cannot be put off while the band is read-only
      Given the band is read-only
      And my profile has only a phone number
      And I am logged in as a board member
      When I navigate to the events page
      Then I see the text "News about the subscription of Test Fanfare only comes by email."
      And I do not see the "Later" button

  Rule: The board subscribes on the website, from the band settings

    Any board member can subscribe, from a "Subscription" entry in the band
    settings. The entry stands out only when the band is read-only. The board
    can subscribe during the free months, while the band is read-only, and
    while it is scheduled for deletion because it stayed read-only. The native
    apps never lead there (see above).

    The board member picks a rhythm and a way to pay:
    - monthly, by card or by SEPA direct debit, renewed every month;
    - yearly, by card or by SEPA direct debit, renewed every year;
    - one year by bank transfer, not renewed.
    The yearly price is twelve monthly prices, with no discount. A band can
    pay at most one year at a time.

    Before paying, the board member gives the name and the postal address on
    the invoices, and accepts the sales terms. The app keeps which version of
    the terms was accepted, by whom and when. The name defaults to the band's
    name. A band with no legal status puts the name of the person who pays.
    The account debited last can be used again, without typing its IBAN: the
    app only knows its last digits.

    Before confirming, the board member sees the amount due now, even 0 €, the
    date and amount of the first payment, the rhythm of the next ones, and how
    to cancel. The card networks ask for it. The confirm button says that the
    order means paying (Code de la consommation, L. 221-14). When the person
    who pays is a consumer and the paid cover starts within the 14 days of
    withdrawal, they must ask for it to start at once (L. 221-25).

    @board
    Scenario: The board picks a rhythm and a way to pay
      Given the band is in its free months
      And I am logged in as a board member
      When I open the subscription settings
      Then I can pick "Every month" or "Every year"
      And I can pay by "Card" or "SEPA direct debit"
      And I can pay one year by "Bank transfer"

    @board
    Scenario: The sales terms must be accepted
      Given the band is in its free months
      And I am logged in as a board member
      And I chose a monthly subscription by card
      When I fill in the invoice address
      Then I cannot go on before I accept the sales terms

    @board
    Scenario: The board sees what it will pay before it confirms
      Given the band is in its free months
      And I am logged in as a board member
      And I chose a monthly subscription by card
      Then I see the text "The card is saved today, with no charge."
      And I see that the first payment is when the free months end

    @member
    Scenario: A member who is not on the board does not see the subscription
      Given the band is in its free months
      And I am logged in as a member
      When I open the band settings
      Then I do not see the "Subscription" link

  Rule: A card is entered on Mollie's page

    The app never sees the card number. The board member enters the card on
    Mollie's hosted page, which checks it with a payment of 0 €, or charges
    the first period of a read-only band. Back in the app, the page asks
    Mollie for the answer, then says if the card was accepted. A board member
    who left Mollie's page without paying can choose again at once.

    @board
    Scenario: The board comes back from Mollie with an accepted card
      Given the band is in its free months
      And I am logged in as a board member
      And I chose a monthly subscription by card
      When I enter my card on Mollie's page and it is "paid"
      Then I am back in the subscription settings
      And I see the text "Next payment"

    @board
    Scenario: The board comes back from Mollie with a refused card
      Given the band is in its free months
      And I am logged in as a board member
      And I chose a monthly subscription by card
      When I enter my card on Mollie's page and it is "failed"
      Then I see the text "The payment did not go through."
      And I see the "Continue" button

  Rule: A SEPA mandate is signed in the app

    Mollie has no page to sign a direct debit mandate, so the app asks for the
    account holder and the IBAN. Mollie checks the IBAN, and the form says when
    it refuses it. The mandate gets a unique reference. The app keeps the
    proof of the mandate: the text accepted, the date, the IP address and the
    reference. The proof is kept while the mandate is used, then 13 months, the
    time during which a debit can be disputed. A mandate unused for 36 months
    is no longer used, and the board signs a new one.

    @board
    Scenario: The board signs a SEPA mandate
      Given the band is in its free months
      And I am logged in as a board member
      And I chose a monthly subscription by SEPA direct debit
      When I sign the mandate with the IBAN "NL55INGB0000000000"
      Then I see the text "Active"

    @board
    Scenario: An invalid IBAN is refused
      Given the band is in its free months
      And I am logged in as a board member
      And I chose a monthly subscription by SEPA direct debit
      When I sign the mandate with the IBAN "NL00INGB0000000000"
      Then I see the text "This IBAN is not valid."

    @board
    Scenario: A read-only band paying by direct debit opens at once
      Given the band is read-only
      And I am logged in as a board member
      And I chose a monthly subscription by SEPA direct debit
      When I sign the mandate with the IBAN "NL55INGB0000000000"
      And I navigate to the events page
      Then the band does not say it is read-only

  Rule: A bank transfer pays one year, not renewed

    The board member pays on Mollie's page, which gives the bank details and
    the reference. The year is paid when Mollie receives the transfer, which
    can take two working days; until then the settings say the transfer is
    awaited. The year starts when the current cover ends. Nothing renews it:
    the reminders before the end of the cover start again as for any cover.

    @board
    Scenario: A transfer is awaited, then received
      Given the band is read-only
      And I am logged in as a board member
      And I chose one year by bank transfer
      When I ask Mollie for the transfer details
      Then I see the text "Waiting for your transfer"
      When Mollie receives the transfer
      And I reload the page
      Then I see the text "Test Fanfare is covered until"

  Rule: A band may pay more than the price

    A band that can afford it may pay more than the price, to support the
    app. It is optional, and every band gets the same service, whatever it
    pays. The extra is part of the price, not a donation: there is no tax
    receipt, and the app never uses the word.

    When subscribing, a box "Pay more than the price" comes unticked. Ticking
    it opens a field for the amount of each period, set to the price. The
    board types the total it wants to pay. The amount cannot be less than the
    price, and is at most 100 € a month or 1,200 € a year; the price itself
    just pays the price. No amount is
    suggested. The total, with the price and the support apart, shows before
    the board pays.

    Later, the board changes the amount from the subscription settings, or
    goes back to the price there, after a confirmation. A higher amount
    applies to the first payment at least 7 days away, so the notice of that
    payment gives the right amount. A lower amount applies to the next
    payment, unless it has already started. A yearly subscription pays its
    new amount when it renews. Each change sends one e-mail to the board
    members, with the new amount and the date of the first payment at that
    amount. The settings thank the band for its support; nothing else in the
    app shows it, to the musicians or to other bands.

    Each invoice shows the price and the support on two lines. The amount
    chosen holds when the price changes: the band pays it, and at least the
    price. The "new price" e-mail says which one the band will pay.

    A year paid by bank transfer may also pay more, with the same form and
    the same cap.

    The pricing page says, in one sentence, that a band may pay more. The
    sales terms say it too, with when a new amount applies. The Android and
    iOS apps say nothing about it.

    @board
    Scenario: Paying the price is the default
      Given the band is in its free months
      And I am logged in as a board member
      When I open the subscription settings
      Then the "Pay more than the price, to support Fanfaron.app" box is not ticked

    @board
    Scenario: The board pays more when subscribing
      Given the band is in its free months
      And I am logged in as a board member
      And I open the subscription settings
      When I toggle the "Pay more than the price, to support Fanfaron.app" checkbox
      And I fill in "Amount, each month" with "15"
      Then I see a total of "€15" each month, with "€5" of support
      When I choose to pay by "Card"
      And I click the "Continue" button
      Then I see the text "Including €5 of support."
      When I enter my card on Mollie's page and it is "paid"
      Then the next payment is "€15"

    @board
    Scenario: The box ticked with the price pays the price
      Given the band is in its free months
      And I am logged in as a board member
      And I open the subscription settings
      When I toggle the "Pay more than the price, to support Fanfaron.app" checkbox
      And I click the "Continue" button
      Then I see the text "First payment: €10 on"
      And I do not see the text "of support"

    @board
    Scenario: The amount cannot be less than the price
      Given the band is in its free months
      And I am logged in as a board member
      And I open the subscription settings
      When I toggle the "Pay more than the price, to support Fanfaron.app" checkbox
      And I fill in "Amount, each month" with "5"
      And I click the "Continue" button
      Then I see the text "Enter at least €10."

    @board
    Scenario: The amount has a cap
      Given the band is in its free months
      And I am logged in as a board member
      And I open the subscription settings
      When I toggle the "Pay more than the price, to support Fanfaron.app" checkbox
      And I fill in "Amount, each month" with "400"
      And I click the "Continue" button
      Then I see the text "€100 a month at most."

    @board
    Scenario: The board pays more from the subscription settings
      Given the band is in its free months
      And I am logged in as a board member
      And I subscribed monthly by SEPA direct debit
      When I click the "Pay more than the price" button
      And I fill in "Amount, each month" with "15"
      And I click the "Save" button
      Then the next payment is "€15"
      And I see the text "Thank you for your support."

    @board
    Scenario: Going back to the price asks for confirmation
      Given the band is in its free months
      And I am logged in as a board member
      And I subscribed monthly by SEPA direct debit, paying "15"
      When I click the "Go back to €10 a month" button
      And I confirm the dialog
      Then the next payment is "€10"
      And I do not see the text "Thank you for your support."

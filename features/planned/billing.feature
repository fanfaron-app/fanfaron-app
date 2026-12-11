Feature: Paid cover

  What is left of the band cover, beside features/billing.feature: the
  subscription paid online, through Mollie, and the deletion of a band that
  stays read-only.

  The sales terms (/sales-terms) state the same rules for the customer. The
  scenarios run against a fake Mollie, as the rest of the suite runs without
  outside services.

  Rule: Paid cover starts when the current cover ends

    Subscribing never shortens the cover the band already has. The first
    payment falls on the day the free months, offered time or a paid year end.
    A read-only band is charged at once. It can be changed again as soon as
    the card payment succeeds, or as soon as the mandate is signed. A direct
    debit takes a few days, and one that fails leaves 14 days to pay, as any
    failed payment.

    @board
    Scenario: A band in its free months is charged when they end
      Given the free months of "Brass Band" end on "2027-07-01"
      When its board subscribes monthly by card on "2027-05-10"
      Then the first payment of "Brass Band" is on "2027-07-01"

    @board
    Scenario: A read-only band is charged at once
      Given "Brass Band" is read-only
      When its board subscribes monthly by card
      And the payment succeeds
      Then "Brass Band" is no longer read-only

  Rule: The mandate form gives what the SEPA rules ask for

    To check with Mollie before the payment opens: the creditor's name and
    address. The form is titled "SEPA Direct Debit Mandate". The creditor is
    Stichting Mollie Payments: the form gives its name, address and creditor
    identifier. It says the debits are recurrent, and states the right to a
    refund from the bank. The text accepted with the mandate sets the notice
    before a debit to 7 days. Direct debits show "fanfaron.app via Mollie" on
    the bank statement, and the form says so.

  Rule: The board is told 7 days before a payment it does not expect

    After subscribing, the board gets an e-mail with the rhythm, the amount,
    the way to pay and the date of the next payments. For a direct debit it is
    the pre-notification the SEPA rules ask for. A payment that comes as
    announced needs no new notice. A notice comes at least 7 days before a
    payment when:
    - it is the first one, after free months or other cover;
    - its date or its amount changed: offered months, a paid year, a new price;
    - it comes more than six months after the previous one: a yearly renewal.
    Each notice gives the date, the amount and a link to cancel. The card
    networks ask for it, and it is also the pre-notification of a direct
    debit. A board that subscribes less than 7 days before the first payment
    gets the confirmation as notice.

    Scenario: The board is told 7 days before the first payment
      Given the board of "Brass Band" subscribed monthly by card during its free months
      And the free months of "Brass Band" end on "2027-07-01"
      When it is "2027-06-24"
      Then the board members of "Brass Band" get the "first payment" e-mail

    Scenario: The board is told 7 days before a debit that offered months moved
      Given "Brass Band" pays monthly by SEPA direct debit, next on "2027-11-05"
      And the team offered "Brass Band" two months
      When it is "2027-12-29"
      Then the board members of "Brass Band" get the "next payment" e-mail for "2028-01-05"

  Rule: Offered months and a paid year push a subscription's payments back

    When the band pays by subscription, months offered by the team push its
    next payments back by as many months. A year paid by bank transfer during
    a monthly subscription pushes them back by twelve months. The payments then
    start again on their own.

    @admin
    Scenario: Offered months push a subscription's payments back
      Given "Brass Band" has a paid subscription with its next payment on "2027-11-05"
      When the team offers "Brass Band" two months
      Then the next payment of "Brass Band" is on "2028-01-05"

    Scenario: A year paid by transfer pushes a monthly subscription back
      Given "Brass Band" pays monthly with its next payment on "2027-11-05"
      When its board pays one year by bank transfer and it is received
      Then the next payment of "Brass Band" is on "2028-11-05"

  Rule: An invoice is issued for every payment

    Every payment received gets an invoice. A card checked with 0 € gets none,
    and neither does a payment refunded at once because the band paid twice.
    When a payment is refunded within the 14 days, or disputed at the bank,
    its invoice is cancelled by a credit note. When the board then pays the
    amount due, that payment gets its own invoice.

    Mollie Invoicing writes each invoice, in French, numbered in one series,
    and each credit note, in a series of its own that gives the number of the
    invoice cancelled. The invoice carries the name and the address given at
    subscription. A band invoiced as an organization also gives its SIREN or
    RNA number. A band with no legal status gives the first name and the
    family name of the person who pays. The words "TVA non applicable, article
    L. 233-3 du CIBS" head the invoice and end each line, so the credit note,
    which copies the lines, carries them too.

    Mollie sends each invoice and credit note by e-mail to the person who
    pays, with the app's text, which also says how to cancel. So the person
    who pays needs an e-mail address to subscribe.

    The app downloads the PDF and serves it itself: the board does not depend
    on the provider, and the invoices outlive the five years Mollie keeps
    them. The board finds the invoices and credit notes in the subscription
    settings. They are kept ten years, even after the band is deleted.

    @board
    Scenario: The board finds the invoices in the settings
      Given "Test Fanfare" paid twice by subscription
      And I am logged in as a board member
      When I open the subscription settings
      Then I see two invoices
      And each invoice opens as a PDF

    @board
    Scenario: A refund cancels the invoice with a credit note
      Given "Test Fanfare" made its first payment 3 days ago
      And I am logged in as a board member
      When I cancel the subscription
      Then I see the invoice and a credit note for it

    @board
    Scenario: The person who pays needs an e-mail address
      Given my profile has only a phone number
      And I am logged in as a board member
      When I open the subscription settings
      Then I am asked to add an e-mail address before I subscribe

  Rule: A failed payment leaves 14 days to pay

    When a card payment or a direct debit fails, each board member gets an
    e-mail, or an SMS without an address, and the app shows a banner to the
    board. The band stays covered 14 days, during which the board can pay the
    amount due, by the same or another way. After 14 days without payment the
    subscription ends and the band becomes read-only, as at the end of any
    cover. The band is never charged a fee for a failed payment.

    A failed payment is not tried again on its own. A direct debit disputed at
    the bank counts as a failed payment, from the day the dispute is known.
    After a dispute, the mandate can no longer be used, so the board pays
    another way.

    Scenario: A failed payment gives 14 days
      Given "Brass Band" pays monthly by card
      When its payment of "2027-11-05" fails
      Then its board members get the "payment failed" e-mail
      And "Brass Band" stays covered until "2027-11-19"

    Scenario: The band becomes read-only after 14 days without payment
      Given the payment of "2027-11-05" of "Brass Band" failed
      When it is "2027-11-19"
      Then "Brass Band" is read-only
      And it has no subscription

    @board
    Scenario: The board pays the amount due another way
      Given the last payment of "Test Fanfare" failed
      And I am logged in as a board member
      When I open the subscription settings
      And I pay the amount due by card
      Then the subscription settings no longer show a failed payment

  Rule: The board cancels at any time, in a few clicks

    The board cancels from the subscription settings. The cover runs until the
    end of the period paid, with no refund for the rest of it, and no payment
    comes after. Each board member gets an e-mail with the date the band
    becomes read-only; the usual reminders before the end of the cover still
    come. The board can subscribe again at any time. Until the period paid
    ends, the board can also take the cancellation back: the payments go on
    as before, after any year paid or months offered in the meantime.

    Asking for the band to be deleted cancels the subscription in the same
    way. If the board cancels the deletion, the subscription goes on as
    before, unless the board cancelled it too.

    Within 14 days after the first payment, cancelling also refunds that
    payment in full, by the way it was paid, and the paid cover ends at once.
    The cancel button says so while it applies. This covers every customer.
    A consumer also has the legal right of withdrawal, 14 days after the
    contract is made: by the same button, by e-mail, or with the model form of
    the sales terms. A withdrawal by e-mail or form is handled by the team.

    @board
    Scenario: Cancelling keeps the cover to the end of the period paid
      Given "Test Fanfare" pays monthly with its last payment on "2027-11-05"
      And it is "2027-11-25"
      And I am logged in as a board member
      When I cancel the subscription
      Then I see the text "Test Fanfare stays open until 5 December 2027"
      And the board members get the "subscription cancelled" e-mail

    @board
    Scenario: Cancelling within 14 days refunds the first payment
      Given "Test Fanfare" made its first payment 10 days ago
      And I am logged in as a board member
      When I open the subscription settings
      Then the cancel button says the first payment will be refunded
      When I cancel the subscription
      Then the first payment is refunded
      And "Test Fanfare" has no paid cover left

    @board
    Scenario: The board takes a cancellation back
      Given "Test Fanfare" pays monthly with its last payment on "2027-11-05"
      And it is "2027-11-25"
      And I am logged in as a board member
      And I cancelled the subscription
      When I resume the subscription
      Then the next payment of "Test Fanfare" is on "2027-12-05"

    Scenario: Asking for the band to be deleted cancels the subscription
      Given "Brass Band" pays monthly with its last payment on "2027-11-05"
      When its board asks on "2027-11-25" for "Brass Band" to be deleted
      Then the subscription of "Brass Band" ends on "2027-12-05"
      And "Brass Band" is charged nothing more

    Scenario: Cancelling the deletion keeps the subscription
      Given "Brass Band" pays monthly with its last payment on "2027-11-05"
      And its board asked on "2027-11-25" for "Brass Band" to be deleted
      When its board cancels the deletion on "2027-11-28"
      Then the next payment of "Brass Band" is on "2027-12-05"

  Rule: The person who pays stays on the board

    The app records the board member who subscribed. They pay, and when the
    band has no legal status they are the customer. As a board member, they
    get every billing e-mail and can cancel from the subscription settings.

    So they stay on the board while the subscription is to be charged: they
    can neither leave the band nor give up their seat, and the board cannot
    take them off it. Another board member first takes over the payment, by
    changing the way to pay. Once the subscription is cancelled, nothing holds
    them. When the person who pays deletes their account, the subscription is
    cancelled at the end of the period paid.

    @board
    Scenario: The person who pays cannot leave the board
      Given "Test Fanfare" pays monthly, paid by me
      And I am logged in as a board member
      When I try to leave the band
      Then I see "The person who pays the subscription stays on the board until another board member takes over the payment"

    Scenario: The person who pays can leave once another one takes over
      Given "Brass Band" pays monthly by card, paid by "Alice"
      And "Bob" changed the way to pay of "Brass Band"
      When "Alice" leaves the board of "Brass Band"
      Then "Brass Band" still has a subscription, paid by "Bob"

    Scenario: The person who pays deletes the account
      Given "Brass Band" pays monthly with its last payment on "2027-11-05", paid by "Alice"
      When "Alice" deletes the account on "2027-11-20"
      Then the subscription of "Brass Band" ends on "2027-12-05"
      And the board members of "Brass Band" get the "subscription cancelled" e-mail

  Rule: The board changes the way to pay without cancelling

    The board can switch between card and direct debit at any time. The dates
    and the amount of the payments stay the same. A new card is checked on
    Mollie's page with a payment of 0 €, and a new mandate is signed in the
    app. The old card or mandate is no longer used. The board member who sets
    up the new way to pay becomes the person who pays, and can change the name
    and address on the next invoices.

    @board
    Scenario: The board switches from card to direct debit
      Given "Test Fanfare" pays monthly by card with its next payment on "2027-11-05"
      And I am logged in as a board member
      When I change the way to pay to SEPA direct debit and sign the mandate
      Then the next payment of "Test Fanfare" is on "2027-11-05" by SEPA direct debit

  Rule: A yearly subscription is announced before it renews

    Between three months and one month before a yearly subscription renews,
    each board member gets an e-mail with the date, the amount and how to stop
    it (Code de la consommation, L. 215-1). It goes 45 days before, and shows
    the last day to stop it in a box. For a direct debit it is also the
    pre-notification of that debit. A second e-mail comes 7 days before, as for
    any payment more than six months after the previous one.

    Scenario: The board is told 45 days before a yearly renewal
      Given "Brass Band" pays yearly with its next payment on "2028-03-01"
      When it is "2028-01-16"
      Then the board members of "Brass Band" get the "yearly renewal" e-mail

    Scenario: The board is told again 7 days before a yearly renewal
      Given "Brass Band" pays yearly with its next payment on "2028-03-01"
      When it is "2028-02-23"
      Then the board members of "Brass Band" get the "next payment" e-mail

  Rule: A new price or new sales terms are announced 30 days before

    Each board member of a band with a subscription gets an e-mail at least 30
    days before a new price or new sales terms apply. The team sends it by
    announcing the new price from the backoffice. Every subscription
    follows a new price: it applies to the first period that starts once the
    price is in effect and 30 days after the e-mail. A yearly subscription
    follows it when it renews. A board that refuses it cancels before that
    date. A board that subscribes after the e-mail sees both prices before it
    confirms. A year paid by transfer costs the price of its first day, shown
    before the board asks for the bank details.

    Scenario: A new price is announced to every subscription
      Given "Brass Band" pays monthly
      And the team added a monthly price of 12 € from "2028-03-01"
      When the team announces it
      Then the board members of "Brass Band" get the "new price" e-mail

    Scenario: The next payment follows the new price
      Given "Brass Band" pays monthly on the 5th of each month
      And a monthly price of 12 € from "2028-03-01" was announced on "2028-01-20"
      Then the payment of "Brass Band" on "2028-03-05" is 12 €

    Scenario: A price announced late waits 30 days
      Given "Brass Band" pays monthly on the 5th of each month
      And a monthly price of 12 € from "2028-03-01" was announced on "2028-02-10"
      Then the payment of "Brass Band" on "2028-03-05" keeps the old price
      And the payment of "Brass Band" on "2028-04-05" is 12 €

    @board
    Scenario: A board subscribing before a new price sees both
      Given a monthly price of 12 € from "2028-03-01" was announced
      And "Test Fanfare" is read-only on "2028-02-15"
      And I am logged in as a board member
      When I choose to pay monthly
      Then I see the current price and 12 € from "2028-03-01"

  Rule: A band may pay more than the price

    The rule and what the board sees are in features/billing.feature. These
    dates and amounts are checked by the backend tests.

    Scenario: A higher amount set early applies to the next payment
      Given "Brass Band" pays 6 € monthly on the 5th of each month
      When its board sets the amount to 10 € on "2027-10-20"
      Then the payment of "Brass Band" on "2027-11-05" is 10 €
      And the board members of "Brass Band" get the "new amount" e-mail

    Scenario: A higher amount set late waits for the payment after
      Given "Brass Band" pays 6 € monthly on the 5th of each month
      When its board sets the amount to 10 € on "2027-11-01"
      Then the payment of "Brass Band" on "2027-11-05" is 6 €
      And the payment of "Brass Band" on "2027-12-05" is 10 €

    Scenario: Going back to the price applies to the next payment
      Given "Brass Band" pays 10 € monthly on the 5th of each month
      When its board goes back to the price on "2027-11-03"
      Then the payment of "Brass Band" on "2027-11-05" is 6 €

    Scenario: A yearly subscription pays its new amount when it renews
      Given "Brass Band" pays 72 € yearly with its next payment on "2028-03-01"
      When its board sets the amount to 120 € on "2027-06-01"
      Then "Brass Band" is charged nothing before "2028-03-01"
      And the payment of "Brass Band" on "2028-03-01" is 120 €

    Scenario: The invoice shows the price and the support apart
      Given "Brass Band" paid 10 € for a month, with a price of 6 €
      Then its invoice has a line of 6 € for the subscription
      And a line of 4 € for the support

    Scenario: A new price keeps the amount the board chose
      Given "Brass Band" pays 10 € monthly on the 5th of each month
      And a monthly price of 7 € from "2028-03-01" was announced on "2028-01-20"
      Then the payment of "Brass Band" on "2028-03-05" is 10 €

    Scenario: A new price above the amount chosen is what the band pays
      Given "Brass Band" pays 10 € monthly on the 5th of each month
      And the team added a monthly price of 12 € from "2028-03-01"
      When the team announces it
      Then the "new price" e-mail to "Brass Band" says it will pay the new price
      And the payment of "Brass Band" on "2028-03-05" is 12 €

  Rule: The team sees the subscriptions in the backoffice

    The team sees each band's subscription, its payments, its invoices and its
    mandate, with links to Mollie's dashboard. The team does not record a
    payment by hand (features/billing.feature). The home of the backoffice
    lists the subscriptions with a failed payment, and the payments Mollie
    never answered.

    The team sets the prices there. The first price of each rhythm applies at
    once. A later one takes effect 30 days from today at the earliest, and
    can be removed until the subscribers are told. Announcing it tells every
    subscription of its rhythm by e-mail, from the payment it applies to.

    The team also sees each e-mail the app sends, in each language, with
    made-up values, and can send one to an address to check it.

    Scenario: The team adds a price
      Given the monthly price is 10 €
      When the team adds a monthly price of 12 € from "2028-03-01" on "2028-01-10"
      Then the new price waits for its announcement

    Scenario: A new price comes at least 30 days ahead
      Given the monthly price is 10 €
      When the team adds a monthly price of 12 € from "2028-01-20" on "2028-01-10"
      Then the team sees "A new price takes effect 30 days from today at the earliest."

  Rule: A band read-only for six months is deleted

    A band that stays read-only for six months is deleted. After five months it
    is scheduled for deletion, as when its board asks for it: 30 days during
    which every page is blocked and the band can still be saved, then a nightly
    job deletes it, six months after it became read-only. The six months start
    when the band becomes read-only: the end of its free months, of a cancelled
    subscription or of offered time. Cover offered or paid stops the
    count, and subscribing during the 30 days cancels the deletion. The board
    is told by e-mail, or by SMS without an address, 30 days and 7 days before
    the deletion is scheduled, then on the day it is, with a link to export the
    band's data and one to subscribe. The read-only banner gives the date. The board can still delete
    the band earlier, as now. The invoices and the accounting records are kept
    apart for ten years, as the law requires, without the band's data. The
    terms of use state this rule from sign-up.

    Scenario: A band read-only for five months is scheduled for deletion
      Given the band "Brass Band" became read-only on "2027-07-01"
      When it is "2027-12-01"
      Then "Brass Band" is scheduled for deletion
      And its board is told the band will be deleted on "2028-01-01"

    Scenario: A band read-only for six months is deleted
      Given the band "Brass Band" became read-only on "2027-07-01"
      When it is "2028-01-01"
      Then "Brass Band" no longer exists

    Scenario: The board is warned before the deletion is scheduled
      Given the band "Brass Band" became read-only on "2027-07-01"
      When it is "2027-11-01"
      Then the board members of "Brass Band" get the "deletion scheduled in 30 days" e-mail
      And the e-mail links to the export of the band's data

    Scenario: The read-only banner gives the deletion date
      Given the band "Brass Band" became read-only on "2027-07-01"
      And I am logged in as a member of "Brass Band"
      When I open the band "Brass Band"
      Then the banner says the band will be deleted on "2028-01-01"

    Scenario: Subscribing during the 30 days saves the band
      Given "Brass Band" is scheduled for deletion because it stayed read-only
      When its board subscribes
      Then "Brass Band" is no longer scheduled for deletion
      And its members can change it again

    Scenario: Offered time stops the count
      Given the band "Brass Band" became read-only on "2027-07-01"
      And the team offered "Brass Band" three months on "2027-10-01"
      When it is "2027-12-01"
      Then "Brass Band" is not scheduled for deletion

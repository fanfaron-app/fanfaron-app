# Translation glossary

The words of the app that have one fixed translation in each language. Use
them in every message: the app's, in `frontend/messages/<language>.json`, and
the server's (e-mails, text messages, push notifications, export), in
`backend/src/fanfaron/locales/<language>/LC_MESSAGES/messages.po`. After
changing a server text in the code, `just i18n` adds it to the catalogs, empty,
for translation. Tests fail while a text of either side lacks a translation.

English is the source of each message. French is the language the app was
first written in: read it for the tone and for what a word means in a French
band.

## Rules for every language

- Keep every `{placeholder}` as it is. Keep the plural variants of a message
  (`countPlural=one`, `countPlural=other`) and add none: Paraglide picks the
  variant with `Intl.PluralRules`.
- Keep "Fanfaron" and "Fanfaron.app". A pun on the name may be adapted freely.
- Keep the length close to the English one in buttons, tabs, chips and titles.
  Prefer a shorter word to a literal one there.
- Address the reader as given below, the same way everywhere.
- Gender: use a word that fits everyone when the language has one (Mitglied,
  persona, membro). Otherwise use the usual generic form, as the French text
  does. No gender-inclusive spellings (Musiker:innen, músic@s).
- Legal pages: translate them in full. Keep their article numbers, law
  references (« L. 224-25-12 du Code de la consommation ») and the French
  names of bodies (« Société de la Médiation Professionnelle ») as they are.
  Keep the sentence that says the French version prevails.

|        | de  | es  | it  | nl  | pt-PT                                                   |
| ------ | --- | --- | --- | --- | ------------------------------------------------------- |
| Reader | du  | tú  | tu  | je  | no pronoun: imperative of « você » (Introduza, Escolha) |
| Quotes | „…“ | «…» | «…» | ‘…’ | «…»                                                     |

## Terms

| English                  | French                       | de                               | es                         | it                         | nl                             | pt-PT                       |
| ------------------------ | ---------------------------- | -------------------------------- | -------------------------- | -------------------------- | ------------------------------ | --------------------------- |
| band                     | fanfare                      | Band (die)                       | banda                      | banda                      | orkest (het)                   | banda                       |
| board (of the band)      | bureau                       | Vorstand                         | junta directiva            | direttivo                  | bestuur                        | direção                     |
| board member             | membre du bureau             | Vorstandsmitglied                | miembro de la junta        | membro del direttivo       | bestuurslid                    | membro da direção           |
| musician                 | musicien                     | Musiker                          | músico                     | musicista                  | muzikant                       | músico                      |
| member                   | membre                       | Mitglied                         | miembro                    | membro                     | lid                            | membro                      |
| guest                    | invité                       | Gast                             | invitado                   | ospite                     | gast                           | convidado                   |
| event                    | événement                    | Termin                           | evento                     | evento                     | activiteit                     | evento                      |
| rehearsal                | répétition                   | Probe                            | ensayo                     | prova                      | repetitie                      | ensaio                      |
| present / absent / maybe | présent / absent / peut-être | anwesend / abwesend / vielleicht | presente / ausente / quizá | presente / assente / forse | aanwezig / afwezig / misschien | presente / ausente / talvez |
| setlist                  | setlist                      | Setlist                          | setlist                    | scaletta                   | setlist                        | alinhamento                 |
| tune, piece              | morceau                      | Stück                            | tema                       | brano                      | nummer                         | tema                        |
| sheet music              | partitions                   | Noten                            | partituras                 | spartiti                   | bladmuziek                     | partituras                  |
| part (for an instrument) | partie                       | Stimme                           | particella                 | parte                      | partij                         | parte                       |
| section (instruments)    | pupitre                      | Register                         | sección                    | sezione                    | sectie                         | naipe                       |
| library (of tunes)       | bibliothèque                 | Bibliothek                       | biblioteca                 | archivio                   | bibliotheek                    | arquivo                     |
| expense claim            | défraiement                  | Auslage                          | gasto                      | rimborso                   | declaratie                     | despesa                     |
| reimburse                | rembourser                   | erstatten                        | reembolsar                 | rimborsare                 | vergoeden                      | reembolsar                  |
| announcement             | annonce                      | Mitteilung                       | anuncio                    | avviso                     | mededeling                     | aviso                       |
| subscription             | abonnement                   | Abo                              | suscripción                | abbonamento                | abonnement                     | subscrição                  |
| read-only                | lecture seule                | schreibgeschützt                 | solo lectura               | sola lettura               | alleen-lezen                   | só de leitura               |
| offline                  | hors ligne                   | offline                          | sin conexión               | offline                    | offline                        | offline                     |
| calendar feed            | flux de calendrier           | Kalender-Abo                     | enlace de calendario       | feed del calendario        | agenda-feed                    | feed de calendário          |
| sign-in code             | code de connexion            | Anmeldecode                      | código de acceso           | codice di accesso          | inlogcode                      | código de acesso            |

## Instruments

The app and the server name them the same way (`instrument_*` messages,
the server's catalogs).

| English            | French            | de              | es               | it            | nl              | pt-PT             |
| ------------------ | ----------------- | --------------- | ---------------- | ------------- | --------------- | ----------------- |
| Clarinet           | Clarinette        | Klarinette      | Clarinete        | Clarinetto    | Klarinet        | Clarinete         |
| Flute              | Flûte             | Flöte           | Flauta           | Flauto        | Fluit           | Flauta            |
| Soprano saxophone  | Saxophone soprano | Sopransaxophon  | Saxofón soprano  | Sax soprano   | Sopraansaxofoon | Saxofone soprano  |
| Alto saxophone     | Saxophone alto    | Altsaxophon     | Saxofón alto     | Sax contralto | Altsaxofoon     | Saxofone alto     |
| Tenor saxophone    | Saxophone ténor   | Tenorsaxophon   | Saxofón tenor    | Sax tenore    | Tenorsaxofoon   | Saxofone tenor    |
| Baritone saxophone | Saxophone baryton | Baritonsaxophon | Saxofón barítono | Sax baritono  | Baritonsaxofoon | Saxofone barítono |
| Trumpet            | Trompette         | Trompete        | Trompeta         | Tromba        | Trompet         | Trompete          |
| Trombone           | Trombone          | Posaune         | Trombón          | Trombone      | Trombone        | Trombone          |
| Euphonium          | Euphonium         | Euphonium       | Bombardino       | Euphonium     | Euphonium       | Bombardino        |
| Tuba               | Tuba              | Tuba            | Tuba             | Tuba          | Tuba            | Tuba              |
| Sousaphone         | Soubassophone     | Sousaphon       | Sousafón         | Sousafono     | Sousafoon       | Sousafone         |
| Banjo              | Banjo             | Banjo           | Banjo            | Banjo         | Banjo           | Banjo             |
| Drums              | Batterie          | Schlagzeug      | Batería          | Batteria      | Drumstel        | Bateria           |
| Bass drum          | Grosse caisse     | Große Trommel   | Bombo            | Grancassa     | Grote trom      | Bombo             |
| Snare drum         | Caisse claire     | Kleine Trommel  | Caja             | Rullante      | Snaredrum       | Caixa             |
| Percussion         | Percussions       | Perkussion      | Percusión        | Percussioni   | Percussie       | Percussão         |

## Event types

| English        | French               | de                | es                  | it                  | nl                      | pt-PT              |
| -------------- | -------------------- | ----------------- | ------------------- | ------------------- | ----------------------- | ------------------ |
| Contract       | Contrat              | Engagement        | Bolo                | Ingaggio            | Optreden                | Atuação paga       |
| Busking        | Manche               | Straßenmusik      | Música en la calle  | Musica di strada    | Straatmuziek            | Música de rua      |
| Volunteer      | Bénévolat            | Ehrenamt          | Voluntariado        | Volontariato        | Vrijwilligerswerk       | Voluntariado       |
| Rehearsal      | Répétition           | Probe             | Ensayo              | Prova               | Repetitie               | Ensaio             |
| Residency      | Résidence            | Residenz          | Residencia          | Residenza           | Residentie              | Residência         |
| Festival       | Festival             | Festival          | Festival            | Festival            | Festival                | Festival           |
| Inter-band     | Inter-fanfare        | Bandtreffen       | Encuentro de bandas | Raduno di bande     | Orkestentreffen         | Encontro de bandas |
| Untitled event | Événement sans titre | Termin ohne Titel | Evento sin título   | Evento senza titolo | Activiteit zonder titel | Evento sem título  |

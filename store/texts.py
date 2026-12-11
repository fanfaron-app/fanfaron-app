"""Store listing drafts, English and French, with their limits checked."""

LIMITS = {
    "play_title": 30,
    "apple_name": 30,
    "apple_subtitle": 30,
    "short": 80,
    "apple_promo": 170,
    "full": 4000,
}

EN = {
    "play_title": "Fanfaron – Band management",
    "apple_name": "Fanfaron.app",
    "apple_subtitle": "Gigs, attendance, sheet music",
    "short": "Events, attendance, sheet music and setlists for your band, even offline.",
    "apple_promo": (
        "Who is coming to the next gig, the part you play and the setlist of the "
        "evening: your band's season in your pocket, even without network."
    ),
    "apple_keywords": (
        "brass,band,marching,street,sheet,music,setlist,rehearsal,gig,"
        "attendance,musician,score,orchestra"
    ),
    "full": """Fanfaron.app is the app for brass bands and street bands. Events, attendance, sheet music and setlists are in one place, on every musician's phone.

Events and attendance
• Gigs, rehearsals, festivals: each musician answers present, absent or maybe in one tap.
• The board sees at a glance which section is short, and whether the event can be played.
• A table shows the whole season: events in columns, musicians in rows.
• Your events appear in your usual calendar app.
• A warning shows when two of your bands play on the same day.

Sheet music and setlists
• The band keeps a shared library of tunes, with one PDF per part.
• Each musician opens their own part straight away.
• Setlists are played tune after tune, and can be reused from one event to the next.
• Sheet music you have opened stays readable offline, on stage and in the rehearsal room.

Band life
• The board posts announcements, and members get a notification.
• Musicians submit their expense claims. The board reimburses them and keeps track.
• Sizes and diets are recorded once, for ordering the band's clothing and planning meals.

For the board
• Invite musicians with a link and choose who belongs to the board.
• Pick the band's instruments and turn on only the features you use.

Several bands? One account is enough. A single feed and a single agenda cover all of them.

Your data
• You decide whether other members see your e-mail address and phone number.
• You can export your data or close your account at any time, from your profile.
• Fanfaron.app is open source and hosted in France.""",
}

FR = {
    "play_title": "Fanfaron – gestion de fanfare",
    "apple_name": "Fanfaron.app",
    "apple_subtitle": "Agenda, présences, partitions",
    "short": "Événements, présences, partitions et setlists de votre fanfare, même hors ligne.",
    "apple_promo": (
        "Qui vient au prochain concert, la partie que vous jouez, la setlist de la "
        "soirée : toute la saison de votre fanfare dans la poche, même sans réseau."
    ),
    "apple_keywords": (
        "fanfare,harmonie,partition,setlist,répétition,concert,"
        "présence,musicien,pupitre,orchestre"
    ),
    "full": """Fanfaron.app est l’application des fanfares. Événements, présences, partitions et setlists sont réunis au même endroit, dans le téléphone de chaque musicien.

Événements et présences
• Concerts, répétitions, festivals : chaque musicien répond présent, absent ou peut-être, d’un geste.
• Le bureau voit d’un coup d’œil quel pupitre manque, et si l’événement peut être joué.
• Un tableau montre toute la saison : les événements en colonnes, les musiciens en lignes.
• Vos événements s’affichent dans votre agenda habituel.
• Une alerte prévient quand deux de vos fanfares jouent le même jour.

Partitions et setlists
• La fanfare garde une bibliothèque de morceaux partagée, avec un PDF par partie.
• Chaque musicien ouvre directement sa partie.
• Les setlists se jouent morceau après morceau, et resservent d’un événement à l’autre.
• Les partitions déjà ouvertes restent lisibles hors ligne, sur scène comme en répétition.

La vie de la fanfare
• Le bureau publie des annonces, et les membres reçoivent une notification.
• Les musiciens déclarent leurs défraiements. Le bureau les rembourse et en garde la trace.
• Les tailles et les régimes alimentaires sont notés une fois, pour commander les vêtements de la fanfare et prévoir les repas.

Pour le bureau
• Invitez les musiciens par un lien et choisissez qui fait partie du bureau.
• Choisissez les instruments de la fanfare et n’activez que les fonctions qui vous servent.

Plusieurs fanfares ? Un seul compte suffit. Un seul fil d’actualité et un seul agenda les réunissent toutes.

Vos données
• Vous décidez si les autres membres voient votre adresse e-mail et votre numéro de téléphone.
• Vous pouvez exporter vos données ou fermer votre compte à tout moment, depuis votre profil.
• Fanfaron.app est libre, open source et hébergé en France.""",
}


def check(texts: dict[str, str], lang: str) -> None:
    """Print each field's length against its limit."""
    for field, text in texts.items():
        if field == "apple_keywords":
            size, limit = len(text.encode()), 100
            unit = "bytes"
        else:
            size, limit = len(text), LIMITS[field]
            unit = "chars"
        flag = "OK" if size <= limit else "TOO LONG"
        print(f"{lang} {field:16} {size:5} / {limit} {unit} {flag}")


check(EN, "en")
check(FR, "fr")

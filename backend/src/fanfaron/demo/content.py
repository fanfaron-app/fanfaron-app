"""What the demo band says, in each language of the app.

The band, its musicians and its season are the same in every language. Only
these texts change, so a screenshot in German shows German titles, places and
names.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Texts:
    """The texts of the demo band in one language."""

    band: str
    # The store screenshots show the band as a real one, with this tagline.
    tagline: str
    # The demo band says what it is.
    demo_tagline: str
    other_band: str
    # In the order of `fanfaron.services.demo.ROSTER`.
    musicians: tuple[str, ...]
    traditional: str
    rehearsal_room: str
    wedding: str
    wedding_place: str
    street_party: str
    street_party_place: str
    street_party_notes: str
    # The notes of three rehearsals: the last one, the next one, and the one
    # before the festival. Each {name} becomes a link that cites a piece, an
    # event or a musician, as the "#" and "@" of the text fields write them.
    rehearsal_notes: tuple[str, str, str]
    market: str
    market_place: str
    # The festival is a group of three events: a parade, a concert the same
    # evening, and a serenade the morning after.
    festival: str
    festival_place: str
    festival_parade: str
    festival_concert: str
    festival_serenade: str
    charity_run: str
    charity_run_place: str
    concert: str
    concert_place: str
    old_tunes_setlist: str
    concert_setlist: str
    # (title, text): the T-shirt order, the new tune, the picnic. Each {name}
    # in a text becomes a link, as in `rehearsal_notes`. {next_day} and
    # {later_day} are the dates of two rehearsals, written in words.
    announcements: tuple[tuple[str, str], ...]
    # Fuel to the wedding, lunch at the wedding, reeds, parking, fuel.
    expense_comments: tuple[str, ...]
    refusal_note: str


TEXTS = {
    "en": Texts(
        band="The Wandering Brass Band",
        tagline="Street band",
        demo_tagline="Fictional band",
        other_band="Harbour Brass",
        musicians=(
            "Sam",
            "Jack",
            "Grace",
            "Omar",
            "Priya",
            "Oliver",
            "Harry",
            "Ruby",
            "Ben",
            "Chloe",
            "Leo",
            "Isla",
            "George",
            "Maya",
            "Ethan",
            "Freya",
        ),
        traditional="Traditional",
        rehearsal_room="Rehearsal room, 12 Mill Lane",
        wedding="Emma and Tom's wedding",
        wedding_place="Linden Manor",
        street_party="Street party",
        street_party_place="Market Square",
        street_party_notes="Meet at 2:15 pm in front of the town hall, in unicorn costumes.",
        rehearsal_notes=(
            "Dynamics on {grace} and {joy}. Thanks to {rosa} for the new bass parts.",
            "We work on the trumpet and trombone parts of {yankee} and {susanna}, to get ready for the {street_party}. The other sections join at 8:30 pm.",
            "Getting ready for the {festival}: we go back over {grace}, {saints} and {yankee}. {nadia} works with the trombones from 7:30 pm.",
        ),
        market="Market day",
        market_place="Covered market",
        festival="Brass band festival",
        festival_place="Riverside Park",
        festival_parade="Opening parade",
        festival_concert="Evening concert",
        festival_serenade="Morning serenade",
        charity_run="Charity run",
        charity_run_place="Town stadium",
        concert="Concert",
        concert_place="Harbour stage",
        old_tunes_setlist="Old tunes",
        concert_setlist="Concert",
        announcements=(
            (
                "T-shirt order: your size by Friday",
                "We are ordering the new unicorn-print T-shirts for the season. Check the size in your profile by Friday: the order goes out on Saturday, in time for the {festival}.",
            ),
            (
                "Yankee Doodle joins the repertoire",
                "The parts of {yankee} are online, and it joins the {old_tunes} setlist. We work on it at the rehearsal on {next_day}, for its first time in public at the {street_party}. Then we go back over it on {later_day} for the {festival}. Give it a listen before if you can.",
            ),
            (
                "End-of-season picnic",
                "Sunday at noon in the park. Everyone brings a dish, and families are welcome! {rosa} takes care of the drinks.",
            ),
        ),
        expense_comments=(
            "Toll and fuel, round trip to the manor (180 km).",
            "Lunch before the gig.",
            "A box of reeds for the saxophones.",
            "Parking near the manor.",
            "Fuel to fetch the bass drum.",
        ),
        refusal_note="Parking was free for the musicians.",
    ),
    "fr": Texts(
        band="La Vagabonde",
        tagline="Fanfare de rue",
        demo_tagline="Fanfare fictive",
        other_band="La Fanfare du Port",
        musicians=(
            "Camille",
            "Hugo",
            "Léa",
            "Malik",
            "Nadia",
            "Théo",
            "Yann",
            "Margot",
            "Louis",
            "Inès",
            "Bastien",
            "Zoé",
            "Antoine",
            "Rosa",
            "Karim",
            "Jeanne",
        ),
        traditional="Traditionnel",
        rehearsal_room="Salle des fêtes, 12 rue des Lilas",
        wedding="Mariage d’Élodie et Marc",
        wedding_place="Domaine des Tilleuls",
        street_party="Fête de quartier",
        street_party_place="Place du Marché",
        street_party_notes=(
            "Rendez-vous à 14 h 15 devant la mairie, en déguisement licorne."
        ),
        rehearsal_notes=(
            "Travail des nuances sur {grace} et {joy}. Merci {rosa} pour les nouvelles parties de basse.",
            "On bosse les parties trompette et trombone de {yankee} et {susanna}, pour préparer la {street_party}. Les autres pupitres arrivent à 20\xa0h\xa030.",
            "Pour préparer le {festival}\xa0: on reprend {grace}, {saints} et {yankee}. {nadia} fait travailler les trombones dès 19\xa0h\xa030.",
        ),
        market="Jour de marché",
        market_place="Halle du marché",
        festival="Festival des fanfares",
        festival_place="Parc de la Rivière",
        festival_parade="Défilé d’ouverture",
        festival_concert="Concert du soir",
        festival_serenade="Aubade",
        charity_run="Course solidaire",
        charity_run_place="Stade municipal",
        concert="Concert",
        concert_place="Scène du port",
        old_tunes_setlist="Vieux morceaux",
        concert_setlist="Concert",
        announcements=(
            (
                "Commande de t-shirts\xa0: vos tailles avant vendredi",
                "Nous commandons les nouveaux t-shirts à imprimé licorne pour la saison. Vérifiez votre taille dans votre profil avant vendredi\xa0: la commande part samedi, à temps pour le {festival}.",
            ),
            (
                "Yankee Doodle entre au répertoire",
                "Les parties de {yankee} sont en ligne, et il rejoint la setlist {old_tunes}. On le travaille à la répétition du {next_day}, pour une première en public à la {street_party}. On le reprend ensuite le {later_day}, pour le {festival}. Écoutez-le avant si vous pouvez.",
            ),
            (
                "Pique-nique de fin de saison",
                "Dimanche à midi au parc. Chacun apporte un plat, et les familles sont les bienvenues\u202f! {rosa} s’occupe des boissons.",
            ),
        ),
        expense_comments=(
            "Péage et essence, aller-retour au domaine (180 km).",
            "Déjeuner avant le concert.",
            "Une boîte d’anches pour les saxophones.",
            "Parking près du domaine.",
            "Essence pour aller chercher la grosse caisse.",
        ),
        refusal_note="Le parking était gratuit pour les musiciens.",
    ),
    "de": Texts(
        band="Wanderblech",
        tagline="Blasmusik für die Straße",
        demo_tagline="Fiktive Band",
        other_band="Hafenkapelle",
        musicians=(
            "Lena",
            "Felix",
            "Mia",
            "Jonas",
            "Hanna",
            "Paul",
            "Lukas",
            "Clara",
            "Moritz",
            "Emma",
            "Simon",
            "Ida",
            "Max",
            "Greta",
            "Jan",
            "Lea",
        ),
        traditional="Traditionell",
        rehearsal_room="Probenraum, Lindenstraße 12",
        wedding="Hochzeit von Sophie und Tim",
        wedding_place="Gut Lindenhof",
        street_party="Straßenfest",
        street_party_place="Marktplatz",
        street_party_notes=(
            "Treffpunkt um 14:15 Uhr vor dem Rathaus, im Einhornkostüm."
        ),
        rehearsal_notes=(
            "Dynamik bei {grace} und {joy}. Danke an {rosa} für die neuen Bassstimmen.",
            "Wir proben die Trompeten- und Posaunenstimmen von {yankee} und {susanna}, als Vorbereitung auf das {street_party}. Die anderen Register kommen um 20:30 Uhr dazu.",
            "Zur Vorbereitung auf das {festival}: Wir wiederholen {grace}, {saints} und {yankee}. {nadia} probt ab 19:30 Uhr mit den Posaunen.",
        ),
        market="Markttag",
        market_place="Markthalle",
        festival="Blasmusikfestival",
        festival_place="Flusspark",
        festival_parade="Eröffnungsumzug",
        festival_concert="Abendkonzert",
        festival_serenade="Morgenständchen",
        charity_run="Spendenlauf",
        charity_run_place="Stadion",
        concert="Konzert",
        concert_place="Hafenbühne",
        old_tunes_setlist="Alte Stücke",
        concert_setlist="Konzert",
        announcements=(
            (
                "T-Shirt-Bestellung: deine Größe bis Freitag",
                "Wir bestellen die neuen T-Shirts mit Einhorn-Print für die Saison. Prüf bis Freitag deine Größe in deinem Profil: Die Bestellung geht am Samstag raus, rechtzeitig zum {festival}.",
            ),
            (
                "Yankee Doodle kommt ins Repertoire",
                "Die Stimmen von {yankee} sind online, und das Stück kommt in die Setlist {old_tunes}. Wir üben es in der Probe am {next_day}, für den ersten Auftritt beim {street_party}. Am {later_day} nehmen wir es für das {festival} wieder auf. Hör es dir vorher an, wenn du kannst.",
            ),
            (
                "Picknick zum Saisonende",
                "Sonntag um 12 Uhr im Park. Alle bringen etwas zu essen mit, Familien sind willkommen! {rosa} kümmert sich um die Getränke.",
            ),
        ),
        expense_comments=(
            "Benzin, Hin- und Rückfahrt zum Gut (180 km).",
            "Mittagessen vor dem Auftritt.",
            "Eine Packung Blätter für die Saxofone.",
            "Parken in der Nähe des Guts.",
            "Benzin, um die große Trommel abzuholen.",
        ),
        refusal_note="Das Parken war für die Musiker kostenlos.",
    ),
    "es": Texts(
        band="La Charanga Vagabunda",
        tagline="Charanga callejera",
        demo_tagline="Banda ficticia",
        other_band="Banda del Puerto",
        musicians=(
            "Lucía",
            "Pablo",
            "Carmen",
            "Diego",
            "Marta",
            "Javier",
            "Álvaro",
            "Elena",
            "Iker",
            "Lola",
            "Mateo",
            "Alba",
            "Sergio",
            "Nuria",
            "Hugo",
            "Irene",
        ),
        traditional="Tradicional",
        rehearsal_room="Local de ensayo, calle de los Tilos 12",
        wedding="Boda de Laura y Raúl",
        wedding_place="Finca Los Tilos",
        street_party="Fiesta del barrio",
        street_party_place="Plaza del Mercado",
        street_party_notes=(
            "Quedamos a las 14:15 delante del ayuntamiento, con el disfraz de unicornio."
        ),
        rehearsal_notes=(
            "Matices en {grace} y {joy}. Gracias a {rosa} por las nuevas partes de bajo.",
            "Trabajamos las partes de trompeta y trombón de {yankee} y {susanna}, para preparar la {street_party}. Las demás secciones llegan a las 20:30.",
            "Para preparar el {festival}: repasamos {grace}, {saints} y {yankee}. {nadia} ensaya con los trombones desde las 19:30.",
        ),
        market="Día de mercado",
        market_place="Mercado cubierto",
        festival="Festival de bandas",
        festival_place="Parque del Río",
        festival_parade="Pasacalles inaugural",
        festival_concert="Concierto de la noche",
        festival_serenade="Diana",
        charity_run="Carrera solidaria",
        charity_run_place="Estadio municipal",
        concert="Concierto",
        concert_place="Escenario del puerto",
        old_tunes_setlist="Viejos temas",
        concert_setlist="Concierto",
        announcements=(
            (
                "Pedido de camisetas: tu talla antes del viernes",
                "Vamos a pedir las nuevas camisetas con estampado de unicornio para la temporada. Revisa tu talla en tu perfil antes del viernes: el pedido sale el sábado, a tiempo para el {festival}.",
            ),
            (
                "Yankee Doodle entra en el repertorio",
                "Las particellas de {yankee} ya están en línea, y entra en la setlist {old_tunes}. Lo trabajamos en el ensayo del {next_day}, para tocarlo por primera vez en público en la {street_party}. Lo retomamos el {later_day} para el {festival}. Escúchalo antes si puedes.",
            ),
            (
                "Picnic de fin de temporada",
                "El domingo a mediodía en el parque. Cada uno trae un plato, ¡y las familias son bienvenidas! {rosa} se encarga de las bebidas.",
            ),
        ),
        expense_comments=(
            "Peaje y gasolina, ida y vuelta a la finca (180 km).",
            "Comida antes de la actuación.",
            "Una caja de cañas para los saxofones.",
            "Aparcamiento cerca de la finca.",
            "Gasolina para ir a buscar el bombo.",
        ),
        refusal_note="El aparcamiento era gratuito para los músicos.",
    ),
    "it": Texts(
        band="La Banda Vagabonda",
        tagline="Banda di strada",
        demo_tagline="Banda fittizia",
        other_band="Banda del Porto",
        musicians=(
            "Giulia",
            "Marco",
            "Chiara",
            "Luca",
            "Francesca",
            "Matteo",
            "Davide",
            "Sara",
            "Pietro",
            "Alice",
            "Tommaso",
            "Bianca",
            "Andrea",
            "Elisa",
            "Riccardo",
            "Martina",
        ),
        traditional="Tradizionale",
        rehearsal_room="Sala prove, via dei Tigli 12",
        wedding="Matrimonio di Sofia e Paolo",
        wedding_place="Tenuta dei Tigli",
        street_party="Festa di quartiere",
        street_party_place="Piazza del Mercato",
        street_party_notes=(
            "Ritrovo alle 14:15 davanti al municipio, con il costume da unicorno."
        ),
        rehearsal_notes=(
            "Dinamiche su {grace} e {joy}. Grazie a {rosa} per le nuove parti di basso.",
            "Lavoriamo sulle parti di tromba e trombone di {yankee} e {susanna}, per preparare la {street_party}. Le altre sezioni arrivano alle 20:30.",
            "Per preparare il {festival}: riprendiamo {grace}, {saints} e {yankee}. {nadia} prova con i tromboni dalle 19:30.",
        ),
        market="Giorno di mercato",
        market_place="Mercato coperto",
        festival="Festival delle bande",
        festival_place="Parco del Fiume",
        festival_parade="Sfilata d’apertura",
        festival_concert="Concerto serale",
        festival_serenade="Serenata del mattino",
        charity_run="Corsa solidale",
        charity_run_place="Stadio comunale",
        concert="Concerto",
        concert_place="Palco del porto",
        old_tunes_setlist="Vecchi pezzi",
        concert_setlist="Concerto",
        announcements=(
            (
                "Ordine delle magliette: la tua taglia entro venerdì",
                "Ordiniamo le nuove magliette con stampa di unicorno per la stagione. Controlla la tua taglia nel profilo entro venerdì: l’ordine parte sabato, in tempo per il {festival}.",
            ),
            (
                "Yankee Doodle entra in repertorio",
                "Le parti di {yankee} sono online, ed entra nella scaletta {old_tunes}. Lo proviamo alla prova di {next_day}, per suonarlo per la prima volta in pubblico alla {street_party}. Lo riprendiamo {later_day} per il {festival}. Ascoltalo prima, se puoi.",
            ),
            (
                "Picnic di fine stagione",
                "Domenica a mezzogiorno al parco. Ognuno porta un piatto, e le famiglie sono benvenute! {rosa} si occupa delle bevande.",
            ),
        ),
        expense_comments=(
            "Pedaggio e benzina, andata e ritorno alla tenuta (180 km).",
            "Pranzo prima del concerto.",
            "Una scatola di ance per i sassofoni.",
            "Parcheggio vicino alla tenuta.",
            "Benzina per andare a prendere la grancassa.",
        ),
        refusal_note="Il parcheggio era gratuito per i musicisti.",
    ),
    "nl": Texts(
        band="Het Zwervende Orkest",
        tagline="Straatorkest",
        demo_tagline="Fictief orkest",
        other_band="Havenorkest",
        musicians=(
            "Sanne",
            "Daan",
            "Fleur",
            "Bram",
            "Anouk",
            "Jesse",
            "Thijs",
            "Lotte",
            "Lars",
            "Noor",
            "Ruben",
            "Femke",
            "Sem",
            "Isa",
            "Finn",
            "Julia",
        ),
        traditional="Traditioneel",
        rehearsal_room="Repetitieruimte, Lindelaan 12",
        wedding="Bruiloft van Eva en Tim",
        wedding_place="Landgoed De Linden",
        street_party="Buurtfeest",
        street_party_place="Marktplein",
        street_party_notes=(
            "Verzamelen om 14.15 uur voor het stadhuis, in het eenhoornkostuum."
        ),
        rehearsal_notes=(
            "Dynamiek in {grace} en {joy}. Dank aan {rosa} voor de nieuwe baspartijen.",
            "We werken aan de trompet- en trombonepartijen van {yankee} en {susanna}, als voorbereiding op het {street_party}. De andere secties komen om 20.30 uur.",
            "Als voorbereiding op het {festival}: we nemen {grace}, {saints} en {yankee} nog eens door. {nadia} repeteert vanaf 19.30 uur met de trombones.",
        ),
        market="Marktdag",
        market_place="Overdekte markt",
        festival="Blaasmuziekfestival",
        festival_place="Rivierpark",
        festival_parade="Openingsoptocht",
        festival_concert="Avondconcert",
        festival_serenade="Aubade",
        charity_run="Sponsorloop",
        charity_run_place="Stadion",
        concert="Concert",
        concert_place="Havenpodium",
        old_tunes_setlist="Ouwe nummers",
        concert_setlist="Concert",
        announcements=(
            (
                "T-shirtbestelling: je maat vóór vrijdag",
                "We bestellen de nieuwe T-shirts met eenhoornprint voor het seizoen. Controleer vóór vrijdag je maat in je profiel: de bestelling gaat zaterdag de deur uit, op tijd voor het {festival}.",
            ),
            (
                "Yankee Doodle komt op het repertoire",
                "De partijen van {yankee} staan online, en het nummer komt op de setlist {old_tunes}. We oefenen het op de repetitie van {next_day}, voor de eerste keer live op het {street_party}. Op {later_day} nemen we het weer door voor het {festival}. Luister het vooraf als je kunt.",
            ),
            (
                "Picknick aan het eind van het seizoen",
                "Zondag om 12 uur in het park. Iedereen neemt een gerecht mee, en gezinnen zijn welkom! {rosa} zorgt voor de drankjes.",
            ),
        ),
        expense_comments=(
            "Benzine, heen en terug naar het landgoed (180 km).",
            "Lunch voor het optreden.",
            "Een doosje rieten voor de saxofoons.",
            "Parkeren bij het landgoed.",
            "Benzine om de grote trom op te halen.",
        ),
        refusal_note="Parkeren was gratis voor de muzikanten.",
    ),
    "pt-PT": Texts(
        band="A Banda Vagabunda",
        tagline="Banda de rua",
        demo_tagline="Banda fictícia",
        other_band="Banda do Cais",
        musicians=(
            "Inês",
            "Tiago",
            "Beatriz",
            "Rui",
            "Joana",
            "Duarte",
            "Nuno",
            "Marta",
            "Afonso",
            "Leonor",
            "Gonçalo",
            "Carolina",
            "Miguel",
            "Rita",
            "Diogo",
            "Sofia",
        ),
        traditional="Tradicional",
        rehearsal_room="Sala de ensaio, Rua das Tílias 12",
        wedding="Casamento da Ana e do João",
        wedding_place="Quinta das Tílias",
        street_party="Festa do bairro",
        street_party_place="Largo do Mercado",
        street_party_notes=(
            "Encontro às 14h15 em frente à câmara municipal, com o disfarce de unicórnio."
        ),
        rehearsal_notes=(
            "Dinâmicas em {grace} e {joy}. Um obrigado a {rosa} pelas novas partes de baixo.",
            "Trabalhamos as partes de trompete e trombone de {yankee} e {susanna}, para preparar a {street_party}. Os outros naipes chegam às 20h30.",
            "Para preparar o {festival}: revemos {grace}, {saints} e {yankee}. {nadia} ensaia com os trombones a partir das 19h30.",
        ),
        market="Dia de mercado",
        market_place="Mercado coberto",
        festival="Festival de bandas",
        festival_place="Parque do Rio",
        festival_parade="Desfile de abertura",
        festival_concert="Concerto da noite",
        festival_serenade="Alvorada",
        charity_run="Corrida solidária",
        charity_run_place="Estádio municipal",
        concert="Concerto",
        concert_place="Palco do cais",
        old_tunes_setlist="Velhos temas",
        concert_setlist="Concerto",
        announcements=(
            (
                "Encomenda de t-shirts: indique o tamanho até sexta-feira",
                "Vamos encomendar as novas t-shirts com estampado de unicórnio para a temporada. Confirme o tamanho no perfil até sexta-feira: a encomenda segue no sábado, a tempo do {festival}.",
            ),
            (
                "Yankee Doodle entra no repertório",
                "As partes de {yankee} já estão online, e o tema entra no alinhamento {old_tunes}. Vamos trabalhá-lo no ensaio de {next_day}, para o tocar pela primeira vez em público na {street_party}. Retomamo-lo no ensaio de {later_day}, para o {festival}. Oiça-o antes, se puder.",
            ),
            (
                "Piquenique de fim de temporada",
                "Domingo ao meio-dia no parque. Cada um traz um prato, e as famílias são bem-vindas! A {rosa} trata das bebidas.",
            ),
        ),
        expense_comments=(
            "Portagem e gasolina, ida e volta à quinta (180 km).",
            "Almoço antes da atuação.",
            "Uma caixa de palhetas para os saxofones.",
            "Estacionamento perto da quinta.",
            "Gasolina para ir buscar o bombo.",
        ),
        refusal_note="O estacionamento era gratuito para os músicos.",
    ),
}

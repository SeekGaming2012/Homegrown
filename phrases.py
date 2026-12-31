"""Ready-made Romanian and French versions of Nova's short confirmations.

Translating "Opening Spotify." with the AI model takes about a second, so the
common ones are written out here. Anything not in this list still gets
translated by the model, so nothing breaks if a sentence is missing.

To add a language: add its code to each line (and to LANGUAGES in language.py).
"""
import calendar
import re


def _ro_minutes(n):
    """Romanian says "5 minute" but "20 de minute"."""
    n = int(n) if float(n) == int(float(n)) else float(n)
    if n == 1:
        return "un minut"
    if isinstance(n, int) and (n % 100 == 0 or n % 100 >= 20):
        return f"{n} de minute"
    return f"{n} minute"


def _ro_count(n, one, many):
    """Romanian: "o notiță", "3 notițe", "20 de notițe"."""
    n = int(n)
    if n == 1:
        return one
    return f"{n} de {many}" if n % 100 == 0 or n % 100 >= 20 else f"{n} {many}"


def _fr_minutes(n):
    n = int(n) if float(n) == int(float(n)) else float(n)
    return "une minute" if n == 1 else f"{n} minutes"


_UNITS = {"ro": {"day": ("o zi", "zile"), "hour": ("o oră", "ore"), "minute": ("un minut", "minute"),
                 "second": ("o secundă", "secunde")},
          "fr": {"day": ("un jour", "jours"), "hour": ("une heure", "heures"), "minute": ("une minute", "minutes"),
                 "second": ("une seconde", "secondes")}}


def _spans(text, lang):
    """Translate lengths: "1 hour 5 minutes and 10 minutes" -> "o oră 5 minute și 10 minute"."""
    def one(match):
        n, (single, many) = int(match[1]), _UNITS[lang][match[2]]
        if lang == "ro":
            return _ro_count(n, single, many)
        return single if n == 1 else f"{n} {many}"
    return re.sub(r"(\d+) (day|hour|minute|second)s?", one, text).replace(" and ", {"ro": " și ", "fr": " et "}[lang])


_DATES = {lang: dict(zip([*calendar.day_name, *calendar.month_name[1:]], names.split())) for lang, names in {
    "ro": "luni marți miercuri joi vineri sâmbătă duminică ianuarie februarie martie aprilie mai iunie iulie "
          "august septembrie octombrie noiembrie decembrie",
    "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche janvier février mars avril mai juin juillet "
          "août septembre octobre novembre décembre"}.items()}


_STYLES = {"ro": {"Football commentator": "Comentator de fotbal", "Pirate": "Pirat", "Butler": "Majordom",
                  "Short and direct": "Scurt și direct"},
           "fr": {"Football commentator": "Commentateur de foot", "Butler": "Majordome",
                  "Short and direct": "Court et direct"}}


def _styles(names, lang):
    """The personalities from personality.py. One you added yourself keeps its name."""
    return ", ".join(_STYLES[lang].get(name, name) for name in names.split(", "))


# (English pattern, {language: answer}). {0} is the part in brackets: an app name,
# a song, a number... The first pattern that matches wins, so specific ones go first.
PHRASES = [
    (r"Opening your browser\.", {"ro": "Deschid browserul.",
                                 "fr": "J'ouvre le navigateur."}),
    (r"Opening (.+)\.",         {"ro": "Deschid {0}.",
                                 "fr": "J'ouvre {0}."}),
    (r"Sorry, something went wrong\.", {"ro": "Scuze, ceva nu a mers bine.",
                                        "fr": "Désolé, quelque chose s'est mal passé."}),
    (r"Ollama isn't running\. Open it from the Start menu, then ask me again\.",
                                {"ro": "Ollama nu este pornit. Deschide-l din meniul Start, apoi întreabă-mă din nou.",
                                 "fr": "Ollama n'est pas lancé. Ouvre-le depuis le menu Démarrer, puis redemande-moi."}),
    (r"Sorry, I didn't catch that\.", {"ro": "Scuze, nu am înțeles.",
                                       "fr": "Désolé, je n'ai pas compris."}),
    (r"Sorry, I can't do that one\.", {"ro": "Scuze, asta nu pot să fac.",
                                       "fr": "Désolé, ça, je ne peux pas le faire."}),
    (r"Hmm, I'm not sure\.",    {"ro": "Hmm, nu știu sigur.",
                                 "fr": "Hmm, je ne sais pas trop."}),
    (r"I couldn't put this answer on your clipboard\.",
                                {"ro": "Nu am putut pune răspunsul în clipboard.",
                                 "fr": "Je n'ai pas pu mettre cette réponse dans le presse-papiers."}),
    (r"Your clipboard is empty, or it has a picture instead of text\. Copy some text first\.",
                                {"ro": "Clipboardul e gol sau conține o imagine în loc de text. Copiază mai întâi un text.",
                                 "fr": "Le presse-papiers est vide, ou contient une image au lieu de texte. Copie d'abord du texte."}),
    (r"I couldn't work on what you copied right now\.",
                                {"ro": "Nu am putut lucra acum cu ce ai copiat.",
                                 "fr": "Je n'ai pas pu traiter ce que tu as copié."}),
    (r"I couldn't make sense of what you copied\.",
                                {"ro": "Nu am înțeles ce ai copiat.",
                                 "fr": "Je n'ai pas compris ce que tu as copié."}),
    (r"I couldn't take a screenshot\.",
                                {"ro": "Nu am putut face o captură de ecran.",
                                 "fr": "Je n'ai pas pu faire de capture d'écran."}),
    (r"I couldn't make sense of the screen\.",
                                {"ro": "Nu am înțeles ce e pe ecran.",
                                 "fr": "Je n'ai pas compris ce qu'il y a à l'écran."}),
    (r"I couldn't look at the screen right now\.",
                                {"ro": "Nu m-am putut uita la ecran acum.",
                                 "fr": "Je n'ai pas pu regarder l'écran."}),
    (r"Done\.",                 {"ro": "Gata.",
                                 "fr": "C'est fait."}),
    (r"Nothing is playing\.",   {"ro": "Nu se aude nimic acum.",
                                 "fr": "Rien n'est en cours de lecture."}),
    (r"Skipping\.",             {"ro": "Trec la următoarea.",
                                 "fr": "Je passe à la suivante."}),
    (r"Going back\.",           {"ro": "Mă întorc la cea de dinainte.",
                                 "fr": "Je reviens à la précédente."}),
    (r"Which song should I look for\?", {"ro": "Ce melodie să caut?",
                                         "fr": "Quelle chanson je cherche ?"}),
    (r"Here's (.+) on Spotify\.",       {"ro": "Uite {0} pe Spotify.",
                                         "fr": "Voici {0} sur Spotify."}),
    (r"Which app should I open\?",      {"ro": "Ce aplicație să deschid?",
                                         "fr": "Quelle application j'ouvre ?"}),
    (r"I couldn't find an app called (.+)\.",
                                {"ro": "Nu am găsit nicio aplicație numită {0}.",
                                 "fr": "Je n'ai pas trouvé d'application appelée {0}."}),
    (r"What should I play on YouTube\?", {"ro": "Ce să pun pe YouTube?",
                                          "fr": "Qu'est-ce que je mets sur YouTube ?"}),
    (r"Playing (.+) on YouTube\.",       {"ro": "Pun {0} pe YouTube.",
                                          "fr": "Je mets {0} sur YouTube."}),
    (r"Here are the YouTube results for (.+)\.",
                                {"ro": "Uite ce am găsit pe YouTube pentru {0}.",
                                 "fr": "Voici les résultats YouTube pour {0}."}),
    (r"Playing your music\.",   {"ro": "Pornesc muzica.",
                                 "fr": "Je lance ta musique."}),
    (r"Turning it up\.",        {"ro": "Dau mai tare.",
                                 "fr": "Je monte le son."}),
    (r"Turning it down\.",      {"ro": "Dau mai încet.",
                                 "fr": "Je baisse le son."}),
    (r"Toggling mute\.",        {"ro": "Gata, am schimbat sonorul.",
                                 "fr": "C'est fait, j'ai coupé ou remis le son."}),
    (r"How many minutes should the timer be\?",
                                {"ro": "De câte minute să fie cronometrul?",
                                 "fr": "Le minuteur, c'est pour combien de minutes ?"}),
    (r"I can only set timers up to 10 hours\.",
                                {"ro": "Pot pune cronometre de cel mult 10 ore.",
                                 "fr": "Je peux régler des minuteurs de 10 heures maximum."}),
    (r"Timer set for ([\d.]+) minutes?\.",
                                {"ro": lambda n: f"Am pus un cronometru de {_ro_minutes(n)}.",
                                 "fr": lambda n: f"Minuteur réglé pour {_fr_minutes(n)}."}),
    (r"Timer set for (.+)\.",   {"ro": lambda left: f"Am pus un cronometru de {_spans(left, 'ro')}.",
                                 "fr": lambda left: f"Minuteur réglé pour {_spans(left, 'fr')}."}),
    (r"you asked me to remind you", {"ro": "m-ai rugat să-ți amintesc",
                                     "fr": "tu m'as demandé de te le rappeler"}),
    (r"When should I remind you\?", {"ro": "Când să-ți amintesc?",
                                     "fr": "Quand est-ce que je dois te le rappeler ?"}),
    (r"I can only set reminders up to a year ahead\.",
                                {"ro": "Pot pune mementouri cu cel mult un an înainte.",
                                 "fr": "Je peux programmer des rappels jusqu'à un an à l'avance."}),
    (r"Okay, I'll remind you in (.+)\.",
                                {"ro": lambda left: f"Bine, îți amintesc peste {_spans(left, 'ro')}.",
                                 "fr": lambda left: f"D'accord, je te le rappelle dans {_spans(left, 'fr')}."}),
    (r"Okay, I'll remind you at (\d+:\d+)\.",
                                {"ro": "Bine, îți amintesc la ora {0}.",
                                 "fr": "D'accord, je te le rappelle à {0}."}),
    (r"Okay, I'll remind you tomorrow at (\d+:\d+)\.",
                                {"ro": "Bine, îți amintesc mâine la ora {0}.",
                                 "fr": "D'accord, je te le rappelle demain à {0}."}),
    (r"Okay, I'll remind you on (\w+) (\d+) (\w+) at (\d+:\d+)\.",
                                {"ro": lambda day, n, month, time: f"Bine, îți amintesc {_DATES['ro'][day]}, "
                                                                   f"{n} {_DATES['ro'][month]}, la ora {time}.",
                                 "fr": lambda day, n, month, time: f"D'accord, je te le rappelle {_DATES['fr'][day]} "
                                                                   f"{'1er' if n == '1' else n} "
                                                                   f"{_DATES['fr'][month]} à {time}."}),
    (r"You have no timers\.",   {"ro": "Nu ai niciun cronometru.",
                                 "fr": "Tu n'as aucun minuteur."}),
    (r"You have no reminders\.", {"ro": "Nu ai niciun memento.",
                                  "fr": "Tu n'as aucun rappel."}),
    (r"You have no timers or reminders\.",
                                {"ro": "Nu ai niciun cronometru sau memento.",
                                 "fr": "Tu n'as aucun minuteur ni rappel."}),
    (r"I couldn't find that timer\.", {"ro": "Nu am găsit cronometrul ăsta.",
                                       "fr": "Je n'ai pas trouvé ce minuteur."}),
    (r"I couldn't find that reminder\.", {"ro": "Nu am găsit mementoul ăsta.",
                                          "fr": "Je n'ai pas trouvé ce rappel."}),
    (r"I couldn't find that timer or reminder\.",
                                {"ro": "Nu am găsit cronometrul sau mementoul ăsta.",
                                 "fr": "Je n'ai pas trouvé ce minuteur ou ce rappel."}),
    (r"There is more than one, so I didn't cancel anything\.",
                                {"ro": "Sunt mai multe, așa că nu am anulat nimic.",
                                 "fr": "Il y en a plusieurs, alors je n'ai rien annulé."}),
    (r"Timer for (.+): (.+) left\.",
                                {"ro": lambda n, left: f"Cronometrul de {_spans(n, 'ro')} mai are {_spans(left, 'ro')}.",
                                 "fr": lambda n, left: f"Minuteur {'d' + chr(39) if _spans(n, 'fr')[0] == 'u' else 'de '}{_spans(n, 'fr')} : il reste {_spans(left, 'fr')}."}),
    (r"Reminder, (.+): (.+) left\.",
                                {"ro": lambda text, left: f"Memento, {text}: peste {_spans(left, 'ro')}.",
                                 "fr": lambda text, left: f"Rappel, {text} : dans {_spans(left, 'fr')}."}),
    (r"Cancelled (\d+) timers?: (.+)\.",
                                {"ro": lambda n, which: f"Am anulat {_ro_count(n, 'un cronometru', 'cronometre')}: "
                                                        f"{_spans(which, 'ro')}.",
                                 "fr": lambda n, which: f"J'ai annulé {n} minuteur{'s' if int(n) > 1 else ''} : "
                                                        f"{_spans(which, 'fr')}."}),
    (r"Cancelled (\d+) reminders?: (.+)\.",
                                {"ro": lambda n, which: f"Am anulat {_ro_count(n, 'un memento', 'mementouri')}: {which}.",
                                 "fr": lambda n, which: f"J'ai annulé {n} rappel{'s' if int(n) > 1 else ''} : {which}."}),
    (r"It's (\d+:\d+)\.",       {"ro": "Este ora {0}.",
                                 "fr": "Il est {0}."}),
    (r"What should I write down\?", {"ro": "Ce să notez?",
                                     "fr": "Qu'est-ce que je note ?"}),
    (r"Noted: (.+)\.",          {"ro": "Am notat: {0}.",
                                 "fr": "C'est noté : {0}."}),
    (r"You have no notes\.",    {"ro": "Nu ai nicio notiță.",
                                 "fr": "Tu n'as aucune note."}),
    (r"You have one note: (.+)\.", {"ro": "Ai o notiță: {0}.",
                                    "fr": "Tu as une note : {0}."}),
    (r"You have (\d+) notes\. (.+)\.",
                                {"ro": lambda n, rest: f"Ai {_ro_count(n, 'o notiță', 'notițe')}. {rest}.",
                                 "fr": lambda n, rest: f"Tu as {n} notes. {rest}."}),
    (r"All notes deleted\.",    {"ro": "Am șters toate notițele.",
                                 "fr": "J'ai supprimé toutes les notes."}),
    (r"Deleted the note: (.+)\.", {"ro": "Am șters notița: {0}.",
                                   "fr": "J'ai supprimé la note : {0}."}),
    (r"I couldn't find a note about (.+)\.",
                                {"ro": "Nu am găsit nicio notiță despre {0}.",
                                 "fr": "Je n'ai pas trouvé de note sur {0}."}),
    (r"There is more than one, so I didn't delete anything: (.+)\.",
                                {"ro": "Sunt mai multe, așa că nu am șters nimic: {0}.",
                                 "fr": "Il y en a plusieurs, alors je n'ai rien supprimé : {0}."}),
    (r"Should I delete the note: (.+)\? Say yes or no\.",
                                {"ro": "Să șterg notița: {0}? Spune da sau nu.",
                                 "fr": "Je supprime la note : {0} ? Dis oui ou non."}),
    (r"Should I delete all your notes\? Say yes or no\.",
                                {"ro": "Să șterg toate notițele? Spune da sau nu.",
                                 "fr": "Je supprime toutes tes notes ? Dis oui ou non."}),
    (r"Should I cancel the timer for (.+)\? Say yes or no\.",
                                {"ro": lambda n: f"Să anulez cronometrul de {_spans(n, 'ro')}? Spune da sau nu.",
                                 "fr": lambda n: f"J'annule le minuteur {'d' + chr(39) if _spans(n, 'fr')[0] == 'u' else 'de '}"
                                                 f"{_spans(n, 'fr')} ? Dis oui ou non."}),
    (r"Should I cancel the reminder: (.+)\? Say yes or no\.",
                                {"ro": "Să anulez mementoul: {0}? Spune da sau nu.",
                                 "fr": "J'annule le rappel : {0} ? Dis oui ou non."}),
    (r"Should I cancel all (\d+)\? Say yes or no\.",
                                {"ro": "Să le anulez pe toate {0}? Spune da sau nu.",
                                 "fr": "J'annule les {0} ? Dis oui ou non."}),
    (r"Okay, I won't delete anything\.", {"ro": "Bine, nu șterg nimic.",
                                          "fr": "D'accord, je ne supprime rien."}),
    (r"Starting the game\.",    {"ro": "Pornesc jocul.",
                                 "fr": "Je lance le jeu."}),
    (r"Game closed\.",          {"ro": "Am închis jocul.",
                                 "fr": "Jeu fermé."}),
    (r"I couldn't close the game\.", {"ro": "Nu am putut închide jocul.",
                                      "fr": "Je n'ai pas pu fermer le jeu."}),
    (r"Closing\.",              {"ro": "Închid.",
                                 "fr": "Je ferme."}),
    (r"Okay, I'll leave it open\.", {"ro": "Bine, îl las deschis.",
                                     "fr": "D'accord, je le laisse ouvert."}),
    (r"Missed reminder: (.+)",  {"ro": "Memento ratat: {0}",
                                 "fr": "Rappel manqué : {0}"}),
    (r"Reminder: (.+)",         {"ro": "Memento: {0}",
                                 "fr": "Rappel : {0}"}),
    (r"That game isn't running\.", {"ro": "Jocul ăsta nu e pornit.",
                                    "fr": "Ce jeu n'est pas lancé."}),
    (r"I couldn't find where that game is installed\.",
                                {"ro": "Nu am găsit unde e instalat jocul.",
                                 "fr": "Je n'ai pas trouvé où ce jeu est installé."}),
    # Only the English voice can be chosen: mouth.py always takes the first Romanian and French one
    (r"Okay, this is my new voice\. I'm (.+)\.",
                                {"ro": "Bine, vocea mea în engleză este acum {0}.",
                                 "fr": "D'accord, ma voix anglaise est maintenant {0}."}),
    (r"I only have one voice\. Put more Piper voices in the models folder\.",
                                {"ro": "Am o singură voce în engleză. Pune mai multe voci Piper în folderul models.",
                                 "fr": "Je n'ai qu'une voix anglaise. Mets d'autres voix Piper dans le dossier models."}),
    (r"I don't have a voice called (.+)\. I have: (.+)\.",
                                {"ro": "Nu am nicio voce numită {0}. În engleză am: {1}.",
                                 "fr": "Je n'ai pas de voix appelée {0}. En anglais, j'ai : {1}."}),
    (r"My voices are: (.+)\.",  {"ro": "Vocile mele în engleză sunt: {0}.",
                                 "fr": "Mes voix anglaises sont : {0}."}),
    (r"I couldn't find any voices\.", {"ro": "Nu am găsit nicio voce.",
                                       "fr": "Je n'ai trouvé aucune voix."}),
    (r"I can talk like this: (.+)\. Which one\?",
                                {"ro": lambda names: f"Pot vorbi în felurile acestea: {_styles(names, 'ro')}. Pe care îl vrei?",
                                 "fr": lambda names: f"Je peux parler comme ça : {_styles(names, 'fr')}. Lequel tu veux ?"}),
    (r"Okay, back to normal\.", {"ro": "Bine, vorbesc din nou normal.",
                                 "fr": "D'accord, je reparle normalement."}),
    (r"Okay, (.+) mode is on\.",
                                {"ro": lambda name: f"Bine, de acum vorbesc așa: {_styles(name, 'ro').lower()}.",
                                 "fr": lambda name: f"D'accord, je parle maintenant comme ça : {_styles(name, 'fr').lower()}."}),
    (r"Gaming mode is on\.",    {"ro": "Modul gaming este pornit.",
                                 "fr": "Le mode jeu est activé."}),
    (r"Gaming mode is off\.",   {"ro": "Modul gaming este oprit.",
                                 "fr": "Le mode jeu est désactivé."}),
    (r"I couldn't load the small model\.",
                                {"ro": "Nu am putut încărca modelul mic.",
                                 "fr": "Je n'ai pas pu charger le petit modèle."}),
    (r"I couldn't load the normal model\.",
                                {"ro": "Nu am putut încărca modelul normal.",
                                 "fr": "Je n'ai pas pu charger le modèle normal."}),
    (r"I couldn't unload the small model\.",
                                {"ro": "Nu am putut scoate modelul mic din memorie.",
                                 "fr": "Je n'ai pas pu décharger le petit modèle."}),
    (r"I couldn't unload the normal model\.",
                                {"ro": "Nu am putut scoate modelul normal din memorie.",
                                 "fr": "Je n'ai pas pu décharger le modèle normal."}),
    (r"I couldn't switch Whisper, so I'm keeping the one I had\.",
                                {"ro": "Nu am putut schimba Whisper, așa că îl păstrez pe cel de dinainte.",
                                 "fr": "Je n'ai pas pu changer Whisper, alors je garde celui d'avant."}),
    (r"I couldn't open Discord\.", {"ro": "Nu am putut deschide Discord.",
                                    "fr": "Je n'ai pas pu ouvrir Discord."}),
    (r"I couldn't set the volume\.", {"ro": "Nu am putut seta volumul.",
                                      "fr": "Je n'ai pas pu régler le volume."}),
    (r"I couldn't start the game\.", {"ro": "Nu am putut porni jocul.",
                                      "fr": "Je n'ai pas pu lancer le jeu."}),
    (r"Starting coding mode\.", {"ro": "Pornesc modul coding.",
                                 "fr": "Je lance le mode code."}),
    (r"Coding mode is on\.",    {"ro": "Modul coding este pornit.",
                                 "fr": "Le mode code est activé."}),
    (r"Coding mode is off\.",   {"ro": "Modul coding este oprit.",
                                 "fr": "Le mode code est désactivé."}),
    (r"Okay, coding mode stays on\.", {"ro": "Bine, modul coding rămâne pornit.",
                                       "fr": "D'accord, le mode code reste activé."}),
    (r"The code is on your clipboard\.",
                                {"ro": "Codul este în clipboard.",
                                 "fr": "Le code est dans le presse-papiers."}),
    (r"The code isn't complete\. What I have is on your clipboard\.",
                                {"ro": "Codul nu este complet. Ce am este în clipboard.",
                                 "fr": "Le code n'est pas complet. Ce que j'ai est dans le presse-papiers."}),
    (r"I couldn't put the code on your clipboard\.",
                                {"ro": "Nu am putut pune codul în clipboard.",
                                 "fr": "Je n'ai pas pu mettre le code dans le presse-papiers."}),
    (r"I can't answer questions while coding mode is starting\.",
                                {"ro": "Nu pot răspunde la întrebări cât timp pornește modul coding.",
                                 "fr": "Je ne peux pas répondre aux questions pendant que le mode code démarre."}),
    (r"I can't reach Qwen\. Say coding mode off to go back to normal\.",
                                {"ro": "Nu pot ajunge la Qwen. Spune oprește modul coding ca să revii la normal.",
                                 "fr": "Je n'arrive pas à joindre Qwen. Dis arrête le mode code pour revenir "
                                       "à la normale."}),
    (r"Qwen is still working\. Are you sure\?",
                                {"ro": "Qwen încă lucrează. Ești sigur?",
                                 "fr": "Qwen travaille encore. Tu es sûr ?"}),
    (r"I couldn't find the lms program from LM Studio\.",
                                {"ro": "Nu am găsit programul lms de la LM Studio.",
                                 "fr": "Je n'ai pas trouvé le programme lms de LM Studio."}),
    (r"I couldn't find the coding model in LM Studio\.",
                                {"ro": "Nu am găsit modelul de coding în LM Studio.",
                                 "fr": "Je n'ai pas trouvé le modèle de code dans LM Studio."}),
    (r"There isn't enough memory for the coding model\.",
                                {"ro": "Nu e destulă memorie pentru modelul de coding.",
                                 "fr": "Il n'y a pas assez de mémoire pour le modèle de code."}),
    (r"I couldn't load the coding model\.",
                                {"ro": "Nu am putut încărca modelul de coding.",
                                 "fr": "Je n'ai pas pu charger le modèle de code."}),
    (r"I couldn't start LM Studio\.", {"ro": "Nu am putut porni LM Studio.",
                                       "fr": "Je n'ai pas pu lancer LM Studio."}),
    (r"I couldn't close LM Studio\.", {"ro": "Nu am putut închide LM Studio.",
                                       "fr": "Je n'ai pas pu fermer LM Studio."}),
    (r"I couldn't open (.+)\.", {"ro": "Nu am putut deschide {0}.",
                                 "fr": "Je n'ai pas pu ouvrir {0}."}),
    (r"Looking at the screen isn't available in gaming mode\.",
                                {"ro": "Nu mă pot uita la ecran în modul gaming.",
                                 "fr": "Je ne peux pas regarder l'écran en mode jeu."}),
    (r"Looking at the screen isn't available in coding mode\.",
                                {"ro": "Nu mă pot uita la ecran în modul coding.",
                                 "fr": "Je ne peux pas regarder l'écran en mode code."}),
    (r"Are you sure you want to close (.+)\? Anything not saved will be lost\. Say yes or no\.",
                                {"ro": "Sigur vrei să închizi {0}? Ce nu e salvat se pierde. Spune da sau nu.",
                                 "fr": "Tu es sûr de vouloir fermer {0} ? Tout ce qui n'est pas "
                                       "sauvegardé sera perdu. Dis oui ou non."}),
]


def lookup(text, lang):
    """The ready-made translation of text, or None if there isn't one."""
    for pattern, answers in PHRASES:
        match = re.fullmatch(pattern, text.strip())
        if match and lang in answers:
            answer = answers[lang]
            if callable(answer):
                return answer(*match.groups())
            return answer.format(*match.groups())
    return None

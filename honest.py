"""Notices when the AI model says that it does something, but only talks.

"I'll open Obsidian for you now" without an action opens nothing. brain.py then doesn't say that
sentence, but asks the model again: do it, or say that you can't.
All patterns are written without accents and punctuation, because language.plain() removes them.
"""
import re

import language

_EN = ("open|close|start|launch|play|pause|resume|skip|stop|mute|unmute|turn|set|lower|raise|increase|decrease|add|save"
       "|delete|remove|cancel|remind|wake|send|call|switch|change|restart|minimi[sz]e|bring up|put on|put it|pull up"
       "|write that|write it|note that|note it|fire up|get")
_EN_DONE = ("opened|closed|started|launched|paused|resumed|skipped|stopped|muted|unmuted|turned|set|lowered|raised"
            "|increased|decreased|added|saved|deleted|removed|cancelled|canceled|sent|called|switched|changed|restarted|noted")
_EN_DOING = ("opening|closing|starting|launching|playing|pausing|resuming|skipping|stopping|muting|turning|setting|lowering"
             "|raising|adding|saving|deleting|removing|cancelling|canceling|sending|calling|switching|changing|restarting")
_NOW = r"( now| just| also| gladly| happily| quickly| go ahead and| be sure to| make sure to)*"
_RO = ("deschid|inchid|pornesc|opresc|lansez|pun|setez|sterg|anulez|trimit|sun|schimb|maresc|micsorez|cresc|reduc|notez"
       "|adaug|salvez|redau|repornesc|(re)?amintesc|trezesc")
_RO_WILL = ("deschide|inchide|porni|opri|lansa|pune|seta|sterge|anula|trimite|suna|schimba|mari|micsora|nota|adauga|salva"
            "|reda|(re)?aminti|trezi")
_RO_DONE = ("deschis|inchis|pornit|oprit|lansat|pus|setat|sters|anulat|trimis|sunat|schimbat|marit|micsorat|notat|adaugat"
            "|salvat|repornit")
_FR = ("ouvre|ferme|lance|demarre|mets|eteins|allume|envoie|supprime|annule|baisse|monte|augmente|coupe|change|ajoute|note"
       "|appelle|regle|programme|rappelle(rai)?|reveille(rai)?|ouvrirai|fermerai|lancerai|mettrai")
_FR_WILL = ("ouvrir|fermer|lancer|demarrer|mettre|eteindre|allumer|envoyer|supprimer|annuler|baisser|monter|augmenter|couper"
            "|changer|ajouter|noter|appeler|regler|programmer|rappeler|reveiller")
_FR_DONE = ("ouvert|ferme|lance|demarre|mis|eteint|allume|envoye|supprime|annule|baisse|monte|augmente|coupe|change|ajoute"
            "|note|appele|regle|programme")
_SMALL_RO, _SMALL_FR = r"((iti|ti|il|l|o|le|ii|i|acum|imediat) )*", r"((te|t|vous|l|le|la|les|lui|y) )*"

_DOING = re.compile(
    rf"\bi( ll| will){_NOW} ({_EN})\b|\bi( m| am){_NOW} ({_EN_DOING})\b"
    rf"|^((okay|ok|sure|sure thing|alright|got it|of course|no problem|great) )*({_EN_DOING}) (\w+ ){{0,4}}(now|for you|right away)$"
    # Romanian. "Să deschid?" and "nu deschid" are something else
    rf"|(?<!\bsa )(?<!\bnu )(?<!\bpot )(?<!\bcand )(?<!\bdaca )\b{_SMALL_RO}({_RO})\b|(?<!\bnu )\b(voi|o sa) {_SMALL_RO}({_RO_WILL}|{_RO})\b"
    # French
    rf"|(?<!\bsi )(?<!\bque )(?<!\bquand )\bje {_SMALL_FR}({_FR})\b|\bje vais {_SMALL_FR}({_FR_WILL})\b")
# Talking in another way: only change_personality can do that
_STYLE = re.compile(
    r"\bi( ll| will){0,1} (talk|speak|sound|keep my answers|keep it (short|brief)|be (brief|briefer|short|concise))\b"
    r"|\bfrom (now|this moment|here) on\b|\bback to (my )?(normal|usual|regular)\b|\bmy (normal|usual|regular) self\b"
    r"|\bde acum (incolo|inainte)\b|\b(revin|am revenit) la (normal|felul|modul|stilul)\b|\bvoi (vorbi|raspunde)\b"
    r"|\b(desormais|a partir de maintenant|dorenavant)\b|\b(redeviens|suis redevenue?|reviens a) (la |mon )?normale?\b"
    r"|\bje vais (parler|repondre)\b")
_DID = re.compile(rf"\bi( ve| have){_NOW} ({_EN_DONE})\b|\bi (just )?({_EN_DONE.replace('|set|', '|')}) (it|that|the|your)\b"
                  rf"|(?<!\bnu )(?<!\bn )(?<!\bnu l )\b(l |o |le |ti |ti l |ti o )?(am|a fost) {_SMALL_RO}({_RO_DONE})\b"
                  rf"|\b(j ai|c est|je l ai|je t ai) (bien )?({_FR_DONE})\b")
# "I'll remind you if you tell me when" is an offer, not a promise
_OFFER = re.compile(r"\b(if|when|once|as soon as|unless|would you|do you|let me know|daca|cand|dupa ce|vrei|doresti|spune mi"
                    r"|si tu|des que|quand|lorsque|veux tu|dis moi)\b")
_RO_SA = re.compile(rf"\bsa {_SMALL_RO}({_RO})\b")
_REMIND = re.compile(r"\b(remind|wake|(re)?aminti|(re)?amintesc|trezi|trezesc|rappell?e|rappeler|rappellerai|reveill\w+)\b")


# Nova can open every app, but the model sometimes says "I don't have an action to start OBS"
_CANT_OPEN = re.compile(
    r"\b((can|could) ?t|cannot|can not|not able to|unable to|don t have|do not have|no action)\b.*"
    r"\b(open|opening|start|starting|launch|launching|run|access)\b"
    r"|\b(nu pot|nu am|nu stiu)\b.*\b(deschi\w+|porni\w*|pornesc|lansa\w*|lansez|accesa\w*)\b"
    r"|\b(peux pas|ne peux|n ai pas|pas capable|pas la possibilite)\b.*\b(ouvrir|lancer|demarrer|acceder)\b")


def cant_open(sentence):
    """Does Nova say here that it can't open something?"""
    parts = re.split(r"[,;:]| but | dar | mais ", sentence)       # "I can't send it, but I can open Discord" is fine
    return any(_CANT_OPEN.search(language.plain(part)) for part in parts)


def new_style(sentence):
    """Does Nova say here that it talks in another way from now on?"""
    return bool(_STYLE.search(language.plain(sentence)))


def only_says_it(sentence, did_something=False, has_alarms=False):
    """Does Nova say here that it does something? did_something: it really did, a moment ago, so "I have set your
    timer" can be true. has_alarms: the same for "I'll remind you"."""
    said = language.plain(sentence)
    if "?" in sentence or _OFFER.search(said):
        return False
    said = re.sub(r"\bo sa\b", "voi", said)
    said = _RO_SA.sub(" ", re.sub(r"\bnu (\w{1,4} )?(voi|am) \w+", " ", said))
    if has_alarms and _REMIND.search(said):
        return False
    return bool(_DOING.search(said) or _STYLE.search(said) or not did_something and _DID.search(said))

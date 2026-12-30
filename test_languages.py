"""Tests for Nova in Romanian and French. Run:  python -m unittest -v test_languages

Uses the same fakes as test_nova.py. Every sentence is also tried without accents, as Whisper may write it.
"""
import os
import re
import unicodedata
from unittest import mock

import numpy as np
import requests

import test_commands
import test_nova


def setUpModule():
    global wake, actions, brain, commands, coding, language, personality, phrases, aloud
    test_commands.setUpModule()
    wake = test_nova.wake
    import actions, aloud, brain, coding, commands, language, personality, phrases  # noqa: E401


# What you say -> what Nova must do without the model. "set_timer 5" is a timer of 5 minutes,
# "cancel_alarm timer all" cancels all timers.
SENTENCES = {
    "play_pause": {
        "ro": """Vreau să opresc muzica | Pot să opresc muzica? | Pauză | Pune pauză | Pune pe pauză | Dă pauză |
            Dă-i pauză | Dăi pauză | Pune muzica pe pauză | Oprește muzica | Oprește melodia |
            Oprește melodia asta | Oprește cântecul | Oprește piesa | Poți să oprești muzica? |
            Poți să pui pauză, te rog? | Stop muzica | Pune cântecul pe pauză | Ai putea să oprești muzica? |
            Oprește muzica, vă rog | Vreau să oprești muzica | Dă play | Pune play |
            Pune melodia asta pe pauză | Oprește-mi muzica | Hai, pune pauză | Oprește videoclipul |
            Pune videoclipul pe pauză""",
        "fr": """Je veux arrêter la musique | Je voudrais mettre en pause | Mais en pause | Pause | Mets pause |
            Mets en pause | Mets sur pause | Mets la musique en pause | Arrête la musique | Coupe la musique |
            Tu peux mettre en pause ? | Peux-tu mettre la musique en pause ? |
            Est-ce que tu peux arrêter la musique ? | Arrêter la musique | Arrêtez la musique |
            Tu peux couper la musique, s'il te plaît ? | Mets la chanson en pause | Arrête cette chanson |
            Mets la vidéo en pause | Stoppe la musique | Stop la musique | Pourrais-tu arrêter la musique ? |
            Mets pause, s'il vous plaît | Fais pause | Mets play | Appuie sur pause |
            Je veux que tu arrêtes la musique | Arrête le morceau | Remets play"""},
    "resume_spotify": {
        "ro": """Pornește muzica | Pune muzica | Continuă muzica | Reia muzica | Dă drumul la muzică |
            Poți să pornești muzica? | Pornește-mi muzica | Repornește muzica | Pune muzica mea |
            Pune-mi muzica | Dă-i drumul la muzică""",
        "fr": """Mets la musique | Mets ma musique | Mets de la musique | Lance la musique | Relance la musique |
            Reprends la musique | Tu peux mettre de la musique ? | Tu peux lancer la musique ? |
            Remets la musique | Continue la musique | Peux-tu relancer la musique ? | Mets-moi de la musique |
            Mets un peu de musique | Joue ma musique"""},
    "next_song": {
        "ro": """Următoarea | Următoarea melodie | Melodia următoare | Următorul cântec | Cântecul următor |
            Pune următoarea melodie | Treci la următoarea | Treci la melodia următoare |
            Poți să treci la următoarea melodie? | Dă skip | Skip | Dă următoarea | Sari peste melodia asta |
            Sari peste asta | Schimbă melodia | Schimbă muzica | Pune altă melodie | Altă melodie |
            Piesa următoare | Următoarea piesă | Poți să schimbi melodia? | Sări melodia | Dă-i skip""",
        "fr": """Suivante | Suivant | Chanson suivante | La suivante | La chanson suivante | Passe à la suivante |
            Passe à la chanson suivante | Musique suivante | Morceau suivant | Le morceau suivant |
            Titre suivant | Passe au morceau suivant | Mets la suivante | Mets la chanson suivante |
            Change de chanson | Change de musique | Passe cette chanson |
            Tu peux passer à la chanson suivante ? | Tu peux changer de musique ? | La prochaine chanson |
            Prochaine chanson | Piste suivante | Une autre chanson | Mets une autre chanson |
            Saute cette chanson"""},
    "previous_song": {
        "ro": """Precedenta | Melodia precedentă | Melodia anterioară | Melodia de dinainte | Cântecul de dinainte |
            Cântecul anterior | Pune melodia de dinainte | Pune melodia anterioară | Dă înapoi o melodie |
            Înapoi la melodia precedentă | Întoarce-te la melodia precedentă |
            Poți să pui melodia de dinainte? | Întoarce-te la melodia de dinainte |
            Treci la melodia anterioară | Piesa anterioară | Anterioara""",
        "fr": """Précédente | Précédent | Chanson précédente | La chanson précédente | La précédente |
            Remets la chanson précédente | Mets la chanson précédente | Reviens à la chanson précédente |
            Morceau précédent | Titre précédent | La chanson d'avant | Remets la chanson d'avant |
            Tu peux remettre la chanson d'avant ? | Reviens à la précédente | Reviens au morceau précédent |
            Tu peux revenir à la chanson précédente ? | Musique précédente"""},
    "volume_up": {
        "ro": """Mai tare | Dă mai tare | Dă-l mai tare | Dă-o mai tare | Dă muzica mai tare | Dă volumul mai tare |
            Mai tare, te rog | Puțin mai tare | Un pic mai tare | Dă un pic mai tare | Mărește volumul |
            Crește volumul | Ridică volumul | Dă volumul mai sus | Mai sus volumul | Volumul mai sus |
            Poți să dai mai tare? | Poți să mărești volumul? | Poți să dai muzica mai tare? |
            Dă sonorul mai tare | Dă sunetul mai tare | Mărește sunetul | Dă un picuț mai tare |
            Vreau mai tare | Ai putea să dai puțin mai tare? | Muzica mai tare | Dă mai tare muzica |
            Fă-o mai tare""",
        "fr": """Mais plus fort | Je veux monter le son | Plus fort | Mets plus fort | Monte le son |
            Monte le volume | Augmente le volume | Augmente le son | Monte la musique |
            Mets la musique plus fort | Mets le son plus fort | Un peu plus fort | Monte un peu le son |
            Monte un petit peu le son | Un petit peu plus fort | Tu peux monter le son ? |
            Tu peux augmenter le volume ? | Peux-tu monter le son ? | Tu peux mettre plus fort ? |
            Est-ce que tu peux mettre un peu plus fort ? | Monter le son | Montez le son |
            Plus fort la musique | Hausse le son | Plus fort, s'il vous plaît | Mets-la plus fort |
            Mets-le plus fort"""},
    "volume_down": {
        "ro": """Mai încet | Dă mai încet | Dă-l mai încet | Dă-o mai încet | Dă muzica mai încet |
            Dă volumul mai încet | Puțin mai încet | Un pic mai încet | Micșorează volumul | Scade volumul |
            Redu volumul | Coboară volumul | Dă volumul mai jos | Volumul mai jos | Poți să dai mai încet? |
            Poți să reduci volumul? | Poți să scazi volumul? | Poți să micșorezi volumul? |
            Dă sonorul mai încet | Scade sunetul | Dă un picuț mai încet | Dă mai încet muzica |
            Muzica mai încet""",
        "fr": """Moins fort | Mets moins fort | Baisse le son | Baisse le volume | Diminue le volume |
            Réduis le volume | Baisse la musique | Un peu moins fort | Baisse un peu le son |
            Baisse un petit peu le son | Tu peux baisser le son ? | Tu peux baisser un peu le volume ? |
            Peux-tu baisser la musique ? | Est-ce que tu peux baisser le volume ? |
            Tu peux mettre moins fort ? | Baisser le son | Baissez le son | Mets la musique moins fort |
            Diminue le son | Tu peux réduire le volume ? | Mets-la moins fort"""},
    "mute": {
        "ro": """Fără sunet | Oprește sunetul | Oprește sonorul | Taie sunetul | Pune pe mut | Dă pe mut | Pe mut |
            Mut | Pune mute | Dă mute | Pornește sunetul | Poți să oprești sunetul? | Dă drumul la sunet |
            Închide sunetul | Fără sonor | Mute | Repornește sunetul | Pune pe silențios""",
        "fr": """Coupe le son | Mets en sourdine | En sourdine | Muet | Remets le son | Tu peux couper le son ? |
            Peux-tu couper le son ? | Mets en muet | Mets sur muet | Enlève le son | Désactive le son |
            Active le son | Mode silencieux | Rallume le son | Sourdine | Tu peux remettre le son ? |
            Coupez le son | Arrête le son"""},
    "tell_time": {
        "ro": """Cât e ceasul? | Cât este ceasul? | Cât e ora? | Ce oră e? | Ce oră este? | Ce oră e acum? |
            Cât e ceasul acum? | Spune-mi cât e ceasul | Spune-mi ora | Poți să-mi spui cât e ceasul? |
            Îmi spui cât e ceasul? | Știi cât e ceasul? | Îmi poți spune cât e ceasul? | Îmi poți spune ora? |
            Ce oră avem? | Cât îi ceasul? | Știi ce oră e? | Poți să-mi spui ora? | Zi-mi ora |
            Zi-mi cât e ceasul""",
        "fr": """Quelle heure est-il ? | Il est quelle heure ? | Quelle heure il est ? | Dis-moi l'heure |
            Donne-moi l'heure | Tu peux me dire l'heure ? | Tu peux me donner l'heure ? |
            Dis-moi quelle heure il est | C'est quoi l'heure ? | Quelle heure est-il maintenant ? |
            Tu as l'heure ? | T'as l'heure ? | Peux-tu me dire quelle heure il est ? |
            Est-ce que tu peux me dire l'heure ? | Tu sais quelle heure il est ? | L'heure, s'il te plaît |
            Il est quelle heure là ? | Quelle est l'heure ? | Quelle heure est il | Est-ce que tu as l'heure ? |
            Sais-tu quelle heure il est ?"""},
    "open_browser": {
        "ro": """Deschide broserul | Deschide browserul | Deschide browser-ul | Poți să deschizi browserul? |
            Deschide-mi browserul | Pornește browserul | Deschide navigatorul | Deschide un browser""",
        "fr": """Ouvre le navigateur | Ouvre mon navigateur | Tu peux ouvrir le navigateur ? | Lance le navigateur |
            Ouvre-moi le navigateur | Ouvre le navigateur web | Ouvre un navigateur | Démarre le navigateur"""},
    "open_spotify": {
        "ro": """Deschide Spotify | Pornește Spotify | Poți să deschizi Spotify? | Deschide-mi Spotify |
            Lansează Spotify | Deschide Spotify-ul | Vreau să deschizi Spotify | Dă drumul la Spotify |
            Deschide aplicația Spotify | Intră pe Spotify | Deschideți Spotify""",
        "fr": """Ouvre Spotify | Lance Spotify | Tu peux ouvrir Spotify ? | Peux-tu lancer Spotify ? |
            Démarre Spotify | Ouvre l'application Spotify | Ouvre l'appli Spotify | Ouvre-moi Spotify |
            Je voudrais que tu ouvres Spotify | Ouvrez Spotify | Est-ce que tu pourrais ouvrir Spotify ? |
            Ouvrir Spotify | Tu peux m'ouvrir Spotify ?"""},
    "open_app Discord": {
        "ro": """Deschide Discord | Poți să deschizi Discord? | Pornește aplicația Discord |
            Deschide-mi aplicația Discord | Deschide Discord-ul""",
        "fr": """Ouvre Discord | Tu peux ouvrir Discord ? | Lance l'application Discord | Ouvre l'appli Discord |
            Ouvre le programme Discord"""},
    "open_game_fc_27": {
        "ro": """Deschide FC 27 | Pornește FC 27 | Pornește jocul FC 27 | Poți să pornești FC 27? |
            Dă drumul la FC 27 | Lansează FC 27""",
        "fr": """Lance FC 27 | Ouvre FC 27 | Lance le jeu FC 27 | Tu peux lancer FC 27 ? | Démarre FC 27 |
            Démarre le jeu FC 27"""},
    "set_timer 5": {
        "ro": """Vreau să setez un timer de 5 minute | Pot să setez un timer de cinci minute |
            Pune un taimer de 5 minute | Setează un cronometru de cinci minute |
            Pune un cronometru de 5 minute | Pune un timer de 5 minute | Pune-mi un timer de 5 minute |
            Pune timer 5 minute | Poți să pui un cronometru de 5 minute? | Pornește un cronometru de 5 minute |
            Cronometru 5 minute | Timer 5 minute | Pune cronometrul la 5 minute | Setează timer-ul la 5 minute |
            Pune un timer pentru 5 minute | Cronometru de cinci minute |
            Dă drumul la un cronometru de 5 minute | Vreau un cronometru de 5 minute |
            Pune un cronometru pe 5 minute | Setează-mi un timer de 5 min | Setează un timer de cinci min |
            Fă un timer de 5 minute | Poți să setezi un timer de 5 minute, te rog? |
            Pune un temporizator de 5 minute | Cronometrează 5 minute""",
        "fr": """Je voudrais mettre un minuteur de 5 minutes | Mais un minuteur de 5 minutes |
            Mets un minuteur de 5 minutes | Règle un minuteur de cinq minutes | Lance un minuteur de 5 minutes |
            Tu peux mettre un minuteur de 5 minutes ? | Mets-moi un minuteur de 5 minutes | Minuteur 5 minutes |
            Un minuteur de 5 minutes | Mets un timer de 5 minutes | Peux-tu lancer un minuteur de 5 minutes ? |
            Démarre un minuteur de 5 minutes | Programme un minuteur de 5 minutes |
            Mets une minuterie de 5 minutes | Règle le minuteur sur 5 minutes |
            Mets un minuteur pour 5 minutes | Lance un chrono de 5 minutes | Mets un chronomètre de 5 minutes |
            Je voudrais un minuteur de 5 minutes | Mets un minuteur de 5 min | Mets 5 minutes au minuteur |
            Crée un minuteur de 5 minutes | Fais un minuteur de 5 minutes |
            Est-ce que tu peux régler un minuteur de 5 minutes ?"""},
    "set_timer 30": {
        "ro": """Pune un cronometru de o jumătate de oră | Pune un timer de jumătate de oră |
            Pune un cronometru de treizeci de minute | Cronometru de 30 de minute""",
        "fr": """Mets un minuteur d'une demi-heure | Mets un minuteur de trente minutes |
            Lance un minuteur d'une demi heure | Minuteur 30 minutes"""},
    "set_timer 15": {
        "ro": """Pune un cronometru de un sfert de oră | Pune un timer de cincisprezece minute |
            Pune un cronometru de cinsprezece minute""",
        "fr": """Mets un minuteur d'un quart d'heure | Mets un minuteur de quinze minutes"""},
    "set_timer 45": {
        "ro": """Pune un timer de trei sferturi de oră | Pune un cronometru de patruzeci și cinci de minute |
            Pune un timer de 45 de minute""",
        "fr": """Mets un minuteur de trois quarts d'heure | Mets un minuteur de quarante-cinq minutes |
            Mets un minuteur de 45 minutes"""},
    "set_timer 25": {
        "ro": """Pune un timer de douăzeci și cinci de minute | Cronometru 25 de minute""",
        "fr": """Lance un minuteur de vingt-cinq minutes | Minuteur de 25 minutes"""},
    "set_timer 60": {
        "ro": """Pune un cronometru de oră | Pune un cronometru de o oră | Pune un timer de 1 oră | Timer o oră""",
        "fr": """Mets un minuteur d'une heure | Lance un minuteur de 1 heure | Minuteur d'une heure |
            Mets un minuteur de 60 minutes | Mets un minuteur de 1h"""},
    "set_timer 90": {
        "ro": """Pune un cronometru de o oră și jumătate | Pune un timer de o oră și 30 de minute |
            Pune un timer de o oră jumate | Pune un cronometru de o oră și treizeci de minute""",
        "fr": """Mets un minuteur d'une heure et demie | Mets un minuteur d'une heure trente |
            Mets un minuteur de 1h30 | Mets un minuteur de 1 heure 30 |
            Mets un minuteur d'une heure et 30 minutes | Lance un minuteur de 1 h 30"""},
    "set_timer 0.5": {
        "ro": """Pune un cronometru de 30 de secunde | Timer treizeci de secunde""",
        "fr": """Mets un minuteur de 30 secondes | Lance un minuteur de trente secondes"""},
    "set_timer 1": {
        "ro": """Pune un cronometru de un minut | Timer un minut | Pune un timer de 1 minut""",
        "fr": """Mets un minuteur d'une minute | Mets un minuteur de 1 minute | Minuteur une minute"""},
    "set_timer 1.5": {
        "ro": """Pune un cronometru de un minut și jumătate | Pune un timer de un minut și 30 de secunde""",
        "fr": """Mets un minuteur d'une minute trente | Mets un minuteur d'une minute et demie |
            Mets un minuteur d'une minute et 30 secondes"""},
    "set_timer 2": {
        "ro": """Pune un cronometru de două minute | Pune un timer de 2 minute""",
        "fr": """Mets un minuteur de deux minutes"""},
    "set_timer 12": {
        "ro": """Pune un timer de douăsprezece minute | Pune un cronometru de 12 minute""",
        "fr": """Mets un minuteur de douze minutes"""},
    "list_alarms timer": {
        "ro": """Ce cronometre am? | Ce timere am? | Ce cronometre sunt pornite? | Am vreun cronometru pornit? |
            Am vreun timer? | Arată-mi cronometrele | Care sunt cronometrele mele? | Câte cronometre am? |
            Cât mai e la cronometru? | Cât a mai rămas din cronometru? | Cât timp mai e la timer? |
            Cât mai am la cronometru? | Cât mai are cronometrul? | Cât mai e din timer? |
            Cât mai durează cronometrul? | Când sună cronometrul? | Când se termină timer-ul? |
            Cât timp a mai rămas la cronometru? | Cât timp a rămas din timer? | Ce timer-e am? |
            Cât mai este până sună cronometrul? | Spune-mi cât a mai rămas din cronometru |
            Poți să-mi spui cât mai e la timer? | Cât mai e pe cronometru? | Cât a rămas din timer-ul meu? |
            Peste cât timp sună timerul? | Am cronometre active?""",
        "fr": """Quels minuteurs j'ai ? | Quels sont mes minuteurs ? | Est-ce que j'ai un minuteur ? |
            Est-ce que j'ai des minuteurs en cours ? | J'ai des minuteurs ? | Combien de minuteurs j'ai ? |
            Montre-moi mes minuteurs | Combien de temps reste-t-il sur le minuteur ? |
            Il reste combien de temps sur le minuteur ? | Combien de temps il reste sur le minuteur ? |
            Combien de temps il reste au minuteur ? | Il reste combien sur le minuteur ? |
            Quand sonne le minuteur ? | Quand est-ce que le minuteur sonne ? |
            Dans combien de temps sonne le minuteur ? | Quels minuteurs sont en cours ? |
            Tu peux me dire combien de temps il reste sur le minuteur ? |
            Combien de temps reste-t-il avant la fin du minuteur ? | Le minuteur sonne quand ? |
            Quand se termine le minuteur ? | Il reste combien au minuteur ? | Ai-je un minuteur ? |
            Combien de temps il reste pour le minuteur ?"""},
    "list_alarms reminder": {
        "ro": """Ce mementouri am? | Ce remindere am? | Ce remindere am setate? | Care sunt mementourile mele? |
            Am vreun memento? | Am vreun reminder? | Arată-mi mementourile | Citește-mi mementourile |
            Spune-mi ce mementouri am | Ce memento-uri am? | Am mementouri? | Ce reminder-uri am? |
            Listează mementourile | Ce mementouri mai am?""",
        "fr": """Quels sont mes rappels ? | Quels rappels j'ai ? | Est-ce que j'ai des rappels ? |
            J'ai des rappels ? | Montre-moi mes rappels | Lis mes rappels | Dis-moi mes rappels |
            C'est quoi mes rappels ? | Ai-je des rappels ? | Liste mes rappels | Combien de rappels j'ai ? |
            Lis-moi mes rappels | Tu peux me lire mes rappels ? | Dis-moi quels rappels j'ai"""},
    "list_alarms": {
        "ro": """Cât timp a mai rămas? | Cât timp mai am? | Cât a mai rămas? | Ce alarme am? | Am vreo alarmă? |
            Când sună alarma? | Cât timp mai e?""",
        "fr": """Combien de temps reste-t-il ? | Il reste combien de temps ? | Combien de temps il reste ? |
            Combien de temps il me reste ? | Quelles alarmes j'ai ? | J'ai une alarme ? |
            Il me reste combien de temps ?"""},
    "cancel_alarm timer": {
        "ro": """Pot să anulez cronometrul | Vreau să anulez cronometrul | Anulează cronometrul |
            Oprește cronometrul | Șterge cronometrul | Anulează timer-ul | Anulează timerul | Oprește timer-ul |
            Poți să anulezi cronometrul? | Poți să oprești timer-ul? | Anulează cronometrul meu |
            Anulează cronometrul ăsta | Anulează-mi cronometrul | Renunță la cronometru |
            Oprește cronometrul, te rog | Scoate cronometrul | Închide cronometrul | Anulează acest cronometru""",
        "fr": """Je veux annuler le minuteur | Je voudrais arrêter le minuteur | Annule le minuteur |
            Arrête le minuteur | Supprime le minuteur | Tu peux annuler le minuteur ? |
            Tu peux arrêter le minuteur ? | Annule mon minuteur | Annule ce minuteur | Annuler le minuteur |
            Enlève le minuteur | Stoppe le minuteur | Annule le timer | Annule la minuterie | Arrête le chrono |
            Annulez le minuteur | Coupe le minuteur"""},
    "cancel_alarm timer all": {
        "ro": """Anulează toate cronometrele | Oprește toate cronometrele | Șterge toate timerele |
            Anulează cronometrele | Anulează toate timer-ele | Poți să anulezi toate cronometrele? |
            Anulează toate cronometrele mele | Anulează toate timer-urile | Anulează-mi toate cronometrele""",
        "fr": """Annule tous les minuteurs | Arrête tous les minuteurs | Supprime tous mes minuteurs |
            Annule mes minuteurs | Tu peux annuler tous les minuteurs ? | Annule les minuteurs |
            Supprimer tous les minuteurs | Annule toutes les minuteries"""},
    "cancel_alarm reminder": {
        "ro": """Anulează mementul | Anulează mementoul | Șterge mementoul | Anulează reminderul |
            Anulează reminder-ul | Anulează memento-ul | Șterge reminder-ul | Poți să ștergi mementoul?""",
        "fr": """Annule le rappel | Supprime le rappel | Tu peux supprimer le rappel ? | Annule mon rappel |
            Enlève le rappel | Efface le rappel"""},
    "cancel_alarm reminder all": {
        "ro": """Anulează toate mementurile | Șterge toate mementourile | Anulează toate reminderele |
            Anulează toate memento-urile | Șterge toate reminder-ele""",
        "fr": """Annule tous mes rappels | Supprime tous les rappels | Efface tous mes rappels"""},
    "cancel_alarm all": {
        "ro": """Anulează toate alarmele | Oprește toate alarmele""",
        "fr": """Annule toutes les alarmes | Supprime toutes mes alarmes"""},
    "gaming_mode_on": {
        "ro": """Modul gaming | Pornește modul gaming | Activează modul gaming | Poți să pornești modul gaming? |
            Pune modul gaming | Intră în modul gaming | Modul de gaming | Pornește modul de joc | Mod gaming |
            Treci pe modul gaming | Treci în modul gaming | Vreau modul gaming | Dă drumul la modul gaming |
            Pornește gaming mode | Deschide modul gaming | Pornește modul gaming cu FC 27 |
            Poți să activezi modul gaming, te rog? | Modul gaming pornit""",
        "fr": """Mode jeu | Active le mode jeu | Lance le mode jeu | Mets le mode jeu |
            Tu peux activer le mode jeu ? | Passe en mode jeu | Mode gaming | Tu peux lancer le mode jeu ? |
            Est-ce que tu peux passer en mode jeu ? | Activer le mode jeu | Activez le mode jeu |
            Mets-toi en mode jeu | Allume le mode jeu | Démarre le mode jeu | Tu peux mettre le mode jeu ? |
            Je voudrais le mode jeu | Lance le mode jeu avec FC 27 | Mode jeu activé"""},
    "gaming_mode_off": {
        "ro": """Vreau să opresc modul gaming | Vreau să ies din modul gaming | Oprește modul gaming |
            Închide modul gaming | Dezactivează modul gaming | Poți să oprești modul gaming? |
            Ieși din modul gaming | Oprește modul de joc | Poți să dezactivezi modul gaming? |
            Modul gaming oprit | Vreau să ieși din modul gaming | Scoate modul gaming |
            Renunță la modul gaming | Modul gaming off | Stinge modul gaming""",
        "fr": """Je veux quitter le mode jeu | Arrête le mode jeu | Désactive le mode jeu | Quitte le mode jeu |
            Tu peux arrêter le mode jeu ? | Tu peux désactiver le mode jeu ? | Coupe le mode jeu |
            Sors du mode jeu | Désactivez le mode jeu | Éteins le mode jeu | Ferme le mode jeu |
            Tu peux couper le mode jeu ? | Enlève le mode jeu | Mode jeu désactivé |
            Peux-tu quitter le mode jeu ? | Fin du mode jeu | Stop le mode jeu"""},
    "coding_mode_on": {
        "ro": """Pornește modul coding | Modul coding | Activează modul coding | Poți să pornești modul coding? |
            Modul programare | Pornește modul de programare | Intră în modul coding | Pornește modul de codare |
            Treci pe modul coding | Pornește coding mode | Pornește modul cod""",
        "fr": """Active le mode code | Lance le mode code | Mode code | Tu peux activer le mode code ? |
            Passe en mode code | Mode programmation | Lance le mode programmation | Mode codage |
            Mode développement | Tu peux passer en mode code ? | Mode coding | Active le mode codage"""},
    "coding_mode_off": {
        "ro": """Oprește modul coding | Închide modul coding | Dezactivează modul coding |
            Poți să oprești modul coding? | Ieși din modul coding | Oprește modul de programare |
            Modul coding oprit""",
        "fr": """Arrête le mode code | Désactive le mode code | Quitte le mode code |
            Tu peux arrêter le mode code ? | Sors du mode code | Ferme le mode code |
            Arrête le mode programmation | Coupe le mode code"""},
    "stop": {
        "ro": """Stop | Taci | Gata | Ajunge | Oprește-te | Oprește | Lasă | Las-o baltă | Destul | Liniște |
            Anulează | Nu contează | Nimic | Renunță | Stai | Încetează | Taci din gură | Stop, te rog |
            Oprește-te, te rog | Ajunge, mulțumesc | Gata, mulțumesc | E destul | Lasă, nu contează |
            Nu mai contează | Termină | Lasă asta | Gata, ajunge""",
        "fr": """Stop | Arrête | Arrête-toi | Tais-toi | Ça suffit | Annule | Laisse tomber | Peu importe | Silence |
            Chut | Assez | Rien | C'est bon | Arrête, s'il te plaît | Stop, merci | Oublie | Laisse | Stoppe |
            Tais-toi, s'il te plaît | Non rien | C'est bon, merci | Ça suffit, merci | Arrête de parler |
            Oublie ça"""},
    "yes": {
        "ro": """Da | Da, sigur | Sigur | Da, te rog | Da, închide | Da, închide-l | Închide-l | Sunt sigur |
            Da, sunt sigur | Bineînțeles | Desigur | Confirm | Da, confirm | Da, da | Da, închide jocul |
            Sigur că da | Da, poți | Da, poți să-l închizi | Absolut | Da, vreau | Cu siguranță | Da, Nova |
            Da, desigur | Evident | Da, oprește-l | Hai, da | Da, chiar sunt sigur | Exact | Da, e în regulă |
            Da, vreau să-l închizi | Categoric""",
        "fr": """Oui | Oui, bien sûr | Bien sûr | Oui, s'il te plaît | Oui, ferme | Oui, ferme-le | Ferme-le |
            Je suis sûr | Oui, je suis sûr | Oui, je suis sûre | Oui, j'en suis sûr | J'en suis sûr | Certain |
            Oui, certain | Je confirme | Oui, vas-y | Vas-y, oui | Ouais | Oui oui | Oui, tu peux |
            Oui, tu peux le fermer | Absolument | Tout à fait | Évidemment | Oui, ferme le jeu | Oui, merci |
            Oui, arrête-le | Oui, absolument | Exactement | Affirmatif | Carrément | Oui, je veux |
            Ouais, vas-y | Bien sûr que oui | Mais oui"""},
}

# These are for the model, although they look like a command
NOT_INSTANT = """
    Mais non | Mais pourquoi ? | Mes amis | Pot să intru? | Vreau să mănânc | Je veux manger |
    Pot să te întreb ceva? | Modul coding gata? | Gata modul coding? | Dă tare | Dă încet | Cât mai e? |
    Ça va ? | Ça va | Mai încet cu asta | Nu opri muzica | Nu anula cronometrul | Nu șterge mementoul |
    Să nu pornești muzica | Nu da mai tare | Oprește muzica peste zece minute | Dă-mi un sfat |
    Spune-mi o glumă | Cât e ceasul în Tokyo? | Ce oră e la New York? | La ce oră e meciul? | Deschide ușa |
    Deschide gura | Pune o melodie de la Queen | Următoarea întrebare | Următoarea zi | Altă întrebare |
    Schimbă vocea | Schimbă limba | Schimbă subiectul | Spune-mi mai mult | Mai mult | Mai repede | Mai sus |
    Mai jos | Vorbește mai tare | Vorbește mai încet | De ce e cerul albastru? | Pornește calculatorul |
    Oprește calculatorul | Oprește jocul | Închide jocul | Închide Discord | Închide tot | Șterge tot |
    Șterge toate notițele | Șterge notița | Șterge fișierul | Anulează abonamentul | Anulează tot |
    Pune un cronometru | Pune un cronometru de 5 minute și unul de 10 minute | Pune un cronometru la ora 5 |
    Setează o alarmă la ora 7 | Trezește-mă la 7 | Amintește-mi peste 5 minute să sun |
    Amintește-mi mâine de lapte | Cât timp a mai rămas din meci? | Cât mai e până la Crăciun? |
    Cât mai e până la ora 5? | Cât mai costă? | Când sună telefonul? | Când se termină filmul? |
    Câte minute are o oră? | Ce e un cronometru? | Cum setez un cronometru? | Modul gaming e bun? |
    Ce face modul gaming? | Este pornit modul gaming? | Nu porni modul gaming | Nu opri modul gaming |
    Cum opresc modul gaming? | Care e cel mai bun mod de joc? | Ce este modul coding? | Nu opri modul coding |
    Pornește mașina | Dă play la o melodie de Smiley | Notează că trebuie să cumpăr lapte |
    Citește notițele mele | Am oprit muzica | A oprit muzica | Oprește microfonul |
    Anulează cronometrul și pune altul | Șterge mementoul despre lapte | Fă-mi o cafea | Pune masa | Da |
    Cântă ceva | Pune un film | Cum dau mai tare? | Muzica e prea tare | Vreau să știu ce oră e la Paris |
    Pune muzică rock | Pornește muzica lui Vivaldi | Oprește lumina | Ce muzică îmi recomanzi? | Pauza de masă |
    Mut masa | Stop cadru | Skip intro | O oră și jumătate | Cinci minute | Pune cinci minute de muzică |
    Reia povestea | Continuă | Continuă povestea | Treci peste | Anulează cronometrul de 7 lei |
    Nu mai da skip | Cronometrul e bun | Pune un cronometru de zero minute | Pune un cronometru de 5 kilometri |
    Dă-i înainte | Sari | Dă tare la mingea asta | Ne mets pas en pause | N'annule pas le minuteur |
    N'arrête pas la musique | Ne coupe pas le son | Ne supprime pas le rappel | Arrête pas la musique |
    Coupe pas le son | Annule pas le minuteur | Arrête la musique dans dix minutes |
    Quelle heure est-il à Tokyo ? | À quelle heure est le match ? | Ouvre la porte | Mets une chanson de Queen |
    Question suivante | La question suivante | La semaine prochaine | La prochaine fois | Change de voix |
    Change de langue | Change de sujet | Parle plus fort | Parle moins fort | Plus vite | Encore | Continue |
    Continue l'histoire | Plus | Moins | Ferme le jeu | Ferme Discord | Supprime tout |
    Supprime toutes mes notes | Supprime la note | Efface le fichier | Annule tout | Annule mon abonnement |
    Mets un minuteur | Mets un minuteur de 5 minutes et un de 10 minutes | Mets un minuteur à 5 heures |
    Mets un minuteur à une heure | Mets une alarme à 7 heures | Réveille-moi à 7 heures |
    Rappelle-moi dans 5 minutes d'appeler | Rappelle-moi demain | Combien de temps reste-t-il dans le match ? |
    Combien de temps avant Noël ? | Il reste combien de lait ? | Quand sonne le téléphone ? |
    Quand se termine le film ? | C'est quoi un minuteur ? | Comment régler un minuteur ? |
    Le mode jeu est bien ? | C'est quoi le mode jeu ? | Est-ce que le mode jeu est activé ? |
    N'active pas le mode jeu | N'arrête pas le mode jeu | Ne quitte pas le mode jeu |
    Comment arrêter le mode jeu ? | Quel est le meilleur mode de jeu ? | C'est quoi le mode code ? |
    N'arrête pas le mode code | Lance la balle | Note que je dois acheter du lait | Lis mes notes |
    J'ai arrêté la musique | Il a coupé le son | Coupe le micro | Annule le minuteur et mets-en un autre |
    Supprime le rappel du lait | Fais-moi un café | Oui | Chante une chanson | Mets un film |
    Comment monter le son ? | La musique est trop forte | Mets du rock | Mets la musique de Star Wars |
    Éteins la lumière | Une heure et demie | Cinq minutes | Reprends l'histoire | Pause café |
    Passe-moi le sel | La suite | Le code est bon ? | Mode d'emploi | Suivant la météo, je sors |
    Titre du film | Monte les escaliers | Baisse les bras | Active le Bluetooth | Coupe la viande |
    L'heure du match | Il est l'heure | C'est l'heure | Arrête de fumer | Mets un minuteur de zéro minute |
    Mets la table | Saute | Arrête le jeu | Quitte le jeu | Un minuteur
"""

# Answers to "are you sure?" that must leave the game open
NOT_A_YES = """
    Ferme-la | Ferme-la ! | Ferme-la, s'il te plaît | Ferme-la, merci | Oui, ferme-la, Nova | Închide-te | Oui, je suis en jeu | Da, sunt în joc | Nu | Nu, mulțumesc |
    Nu sunt sigur | Nu chiar | Mai bine nu | Stai | Stai puțin | Așteaptă | Lasă-l | Lasă-l deschis |
    Nu-l închide | Nu închide | Da, dar stai | Da... nu | Nu, nu | Normal că nu | Sigur că nu |
    Bineînțeles că nu | Desigur că nu | Absolut deloc | Nu vreau | Vreau să joc | Nu acum | Nu încă | Poate |
    Ce? | Ce jocul | Nu știu | Nu poți | Da de unde | Da' de ce | Oprește | Oprește-te | Da, oprește-te | Stop |
    Anulează | Eu sunt | Ok | Bine | Mulțumesc | E jocul | Poți să aștepți | Cu siguranță nu | Categoric nu |
    Exclus | Hai | În regulă | Sunt în joc | Te rog | Te rog nu | Închide Discord | Ești sigur? | Sigur? |
    Lasă | Mai târziu | Vreau să mai joc | Non | Non merci | Je ne suis pas sûr | Pas sûr | Je suis pas sûr |
    Pas vraiment | Attends | Attends un peu | Laisse | Laisse-le ouvert | Ne le ferme pas | Le ferme pas |
    Oui mais attends | Bien sûr que non | Mais non | Je suis sur le jeu | Je suis sur un jeu |
    Je suis sur le point de finir | Sur le jeu | Pas du tout | Absolument pas | Pas maintenant | Pas encore |
    Peut-être | Quoi ? | Je ne sais pas | Je veux jouer | Je veux pas | Arrête | Arrête-toi | Annule |
    D'accord | Merci | Je suis | C'est le jeu | Tu peux attendre | Certainement pas | Tu es sûr ? | Sûr ? |
    S'il te plaît | S'il te plaît non | Vas-y | Tout | Ferme Discord | Plus tard | Tu peux | Je peux ? |
    Sur ce jeu | Oui et non | Oui, arrête-toi | Sûrement pas | Évidemment que non | Je suis bien | C'est bien
"""


def split(sentences):
    return [s.strip() for s in sentences.split("|") if s.strip()]


def without_accents(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def understood(kind, text):
    """What Nova does with this sentence, written like in SENTENCES. None = ask the model."""
    if kind == "yes":
        return "yes" if wake.is_yes(text, "fc 27") else None
    if kind == "stop":
        return "stop" if wake.is_stop(text) else None
    data = commands.match(text)
    if data is None:
        return None
    details = [data["action"], data.get("kind"), data.get("app"),
               f"{data['minutes']:g}" if "minutes" in data else None, "all" if data.get("all") else None]
    return " ".join(filter(None, details))


class Sentences(test_commands.CommandTest):
    def test_every_way_to_say_it(self):
        for kind, languages in SENTENCES.items():
            for lang, sentences in languages.items():
                for text in split(sentences):
                    for heard in {text, without_accents(text)}:
                        if understood(kind, heard) != kind:
                            self.fail(f"{heard!r} ({lang}) should be {kind}, not {understood(kind, heard)}")

    def test_dont_never_does_it(self):
        """Also "in ten minutes", "if it rains" and "and close the game": that is more than the command."""
        for kind, languages in SENTENCES.items():
            for lang, sentences in languages.items():
                for text in split(sentences):
                    text = text.rstrip(" ?")
                    first, _, rest = text.partition(" ")
                    for other in {
                            "ro": (f"Nu {text}", f"Te rog nu {text}", f"Nu mai {text}", f"{text} nu", f"De ce {text}",
                                   f"{text} peste zece minute", f"{text} dacă plouă", f"{text} și închide jocul"),
                            "fr": (f"Ne {text} pas", f"N'{text} pas", f"{first} pas {rest}", f"{text} pas",
                                   f"Pourquoi {text}", f"{text} dans dix minutes", f"{text} s'il pleut",
                                   f"{text} et ferme le jeu")}[lang]:
                        if understood(kind, other):
                            self.fail(f"{other!r} should not be {understood(kind, other)}")

    def test_everything_else_goes_to_the_model(self):
        for text in split(NOT_INSTANT):
            for heard in {text, without_accents(text)}:
                self.assertIsNone(commands.match(heard), heard)
                self.assertFalse(wake.is_stop(heard), heard)

    def test_no_clear_yes(self):
        for text in split(NOT_A_YES):
            for heard in {text, without_accents(text)}:
                self.assertFalse(wake.is_yes(heard, "fc 27"), heard)

    def test_cancel_one_of_them(self):
        self.add(text="ia pastilele", left=5)
        self.add(text="prendre une pilule", left=5)
        for text, wanted in {
                "Anulează cronometrul de zece minute": {"kind": "timer", "minutes": 10},
                "Poți să anulezi timer-ul de o oră și jumătate?": {"kind": "timer", "minutes": 90},
                "Oprește cronometrul de douăzeci și cinci de minute": {"kind": "timer", "minutes": 25},
                "Annule le minuteur d'une heure": {"kind": "timer", "minutes": 60},
                "Tu peux annuler le minuteur de vingt-cinq minutes ?": {"kind": "timer", "minutes": 25},
                "Annule le minuteur de 1h30": {"kind": "timer", "minutes": 90},
                "Șterge mementoul despre pastile": {"kind": "reminder", "text": "pastile"},
                "Annule le rappel pour la pilule": {"kind": "reminder", "text": "la pilule"}}.items():
            with self.subTest(text=text):
                self.assertEqual(commands.match(text), {"action": "cancel_alarm", **wanted})
        for text in ("Șterge mementoul despre lapte", "Supprime le rappel pour le lait"):
            self.assertIsNone(commands.match(text), text)

    def test_what_nova_says_to_say(self):
        """Coding mode tells you what to say to turn it off."""
        for lang in ("ro", "fr"):
            said = re.search(r"(?:Spune|Dis) (.+?) (?:ca să|pour) ", phrases.lookup(coding.NOT_THERE, lang))[1]
            self.assertEqual(coding.command(said), "off", said)

    def test_yes_to_stopping_qwen(self):
        for reply in ("Da, oprește modul coding", "Da, oprește Qwen", "Oui, arrête le mode code", "Yes, stop it"):
            self.assertTrue(wake.is_yes(reply, "coding mode off"), reply)

    def test_numbers_in_words(self):
        for text, minutes in {"unsprezece": 11, "șaisprezece": 16, "douăzeci": 20, "douăzeci și două": 22,
                              "treizeci și una": 31, "cincizeci și nouă": 59}.items():
            self.assertEqual(understood("", f"Pune un cronometru de {text} de minute"), f"set_timer {minutes}")
        for text, minutes in {"onze": 11, "dix-sept": 17, "vingt et une": 21, "vingt-deux": 22, "quarante": 40,
                              "cinquante-neuf": 59, "soixante-dix": 70, "soixante et onze": 71, "quatre-vingts": 80,
                              "quatre-vingt-dix-neuf": 99}.items():
            self.assertEqual(understood("", f"Mets un minuteur de {text} minutes"), f"set_timer {minutes}")


class Hints(test_commands.CommandTest):
    def test_heard_in_silence_they_delete_nothing(self):
        for lang, hints in language.HINTS.items():
            for hint in re.split(r"(?<=[.!?,]) ", hints):
                action = (commands.match(hint) or {}).get("action", "")
                self.assertNotIn(action, {"cancel_alarm", "delete_notes"}, hint)


class Deleting(test_commands.CommandTest):
    def notes(self, *notes):
        self.addCleanup(lambda: os.path.exists("notes.json") and os.remove("notes.json"))
        actions._save_list("notes.json", list(notes))

    def test_all_notes_in_every_language(self):
        for query in ("toate", "toate notițele", "Toate notitele mele", "tot", "tout", "toutes", "toutes les notes",
                      "toutes mes notes", "all my notes"):
            self.notes("lapte", "pâine")
            self.assertEqual(actions.delete_notes(query), "All notes deleted.", query)
            self.notes("lapte", "pâine")
            self.assertIn("more than one", actions.delete_notes(query, said_all=False), query)
            self.assertEqual(actions._load_notes(), ["lapte", "pâine"])

    def test_the_last_note_in_every_language(self):
        for query in ("ultima", "ultima notiță", "Ultima notita", "la dernière", "derniere", "la dernière note",
                      "the last one"):
            self.notes("lapte", "pâine")
            self.assertEqual(actions.delete_notes(query), "Deleted the note: pâine.", query)

    def test_notes_without_accents(self):
        for notes, query, answer in (
                (["cumpără pâine", "sună-l pe Ion"], "cumpara paine", "Deleted the note: cumpără pâine."),
                (["acheter du café", "appeler maman"], "cafe", "Deleted the note: acheter du café."),
                (["spală fata", "crema de față"], "crema de fata", "Deleted the note: crema de față."),
                (["sună fata", "crema de față"], "față", "Deleted the note: crema de față."),      # exactly as written
                (["o mașină", "două mașini"], "masin", "I couldn't find a note about masin."),        # no whole word
                (["pâine", "păine"], "paine", "There is more than one, so I didn't delete anything: pâine, păine.")):
            with self.subTest(query=query):
                self.notes(*notes)
                self.assertEqual(actions.delete_notes(query), answer)

    def test_that_is_all_is_not_all(self):
        """"C'est tout" at the end of a sentence says that you are done, not that everything must go."""
        endings = {"Supprime la dernière note": ("c'est tout", "ce sera tout", "voilà tout"),
                   "Șterge ultima notiță": ("asta e tot", "asta-i tot", "atât tot"),
                   "Delete the last note": ("that's all", "that is all", "that'll be all", "that will be all",
                                            "that's everything")}
        for text in [f"{first}, {end}{more}" for first, ends in endings.items() for end in ends
                     for more in (".", ", Nova", ", merci", ", mulțumesc", ", thank you")]:
            self.assertFalse(commands.says_all_notes(text), text)
        for text in ("Annule le minuteur, c'est tout", "Anulează cronometrul, asta e tot", "Cancel the timer, that's all",
                     "All right, cancel the timer", "Annule le minuteur tout de suite, je suis prêt"):
            self.assertFalse(commands.says_all(text), text)
        for text in ("Șterge toate notițele, mulțumesc", "Tu peux supprimer toutes mes notes ?", "Șterge tot"):
            self.assertTrue(commands.says_all_notes(text), text)

    def test_reminder_with_the_in_another_place(self):
        """Romanian writes "the" at the end of a word, and "la pilule" can be "une pilule" in the reminder."""
        for reminder, words, found in (
                ("ia pastilele", "pastile", True), ("mergi la doctor", "doctorul", True),
                ("prendre une pilule", "la pilule", True), ("take the pills", "my pills", True),
                ("sună-o pe Ana", "anale", False), ("ia pastilele", "pasta", False), ("cumpără lapte", "pâine", False),
                ("ia masa", "mașina", False)):
            with self.subTest(reminder=reminder, words=words):
                actions._alarms.clear()
                self.add(text=reminder, left=5)
                self.assertEqual(bool(actions.find_alarms({"kind": "reminder", "text": words})), found)
        actions._alarms.clear()
        self.add(text="pastile pentru mama", left=5)
        self.add(text="ia pastilele", left=5)
        self.assertEqual([a["text"] for a in actions.find_alarms({"text": "pastilele"})], ["ia pastilele"])


class Answers(test_commands.CommandTest):
    def test_no_model_needed_to_translate(self):
        """Translating takes a second, and doesn't work when Ollama is off."""
        import mouth
        voices = {"Amy (American)": "a", "Alan (British)": "b"}
        said = ["Sorry, I can't do that one.", "I couldn't find any voices.", "you asked me to remind you"]
        with mock.patch.multiple(mouth, create=True, current_voice_path=lambda: "a", set_voice=mock.Mock(),
                                 available_voices=lambda: voices):
            said += [actions.change_voice("Alan"), actions.change_voice("Bob"), actions.list_voices()]
            voices.pop("Alan (British)")
            said.append(actions.change_voice())
        self.addCleanup(lambda: os.path.exists("personality.txt") and os.remove("personality.txt"))
        self.addCleanup(brain.apply_personality)
        said += [actions.change_personality(style) for style in ("?", *personality.STYLES)][::-1]
        for sentence in said:
            for lang in ("ro", "fr"):
                with self.subTest(sentence=sentence, lang=lang):
                    self.assertTrue(phrases.lookup(sentence, lang))

    def test_personalities(self):
        for lang, answers in {"ro": {"majordom": "Bine, de acum vorbesc așa: majordom.",
                                     "comentator de fotbal": "Bine, de acum vorbesc așa: comentator de fotbal."},
                              "fr": {"court et direct": "D'accord, je parle maintenant comme ça : court et direct.",
                                     "commentateur": "D'accord, je parle maintenant comme ça : commentateur de foot."}}.items():
            for wanted, answer in answers.items():
                self.addCleanup(lambda: os.path.exists("personality.txt") and os.remove("personality.txt"))
                self.addCleanup(brain.apply_personality)
                self.assertEqual(phrases.lookup(actions.change_personality(wanted), lang), answer)
        self.assertEqual(personality.find("normală"), "Normal")
        self.assertEqual(personality.find("normale"), "Normal")
        self.assertIsNone(personality.find("poet"))

    def test_reminder_without_a_text(self):
        with mock.patch.object(brain, "_lang", "ro"):
            actions.set_reminder({"minutes": 5})
        self.assertEqual(actions._alarms[0]["text"], "m-ai rugat să-ți amintesc")

    def test_settings_in_every_language(self):
        apps = {"settings": ("Settings", "s"), "file explorer": ("File Explorer", "f")}
        with mock.patch.dict(actions._installed_apps, apps, clear=True):
            for text, app in {"Deschide setările": "Settings", "Deschide Setari": "Settings",
                              "Ouvre les paramètres": "Settings", "Ouvre l'explorateur de fichiers": "File Explorer"}.items():
                self.assertEqual(commands.match(text), {"action": "open_app", "app": app}, text)
            self.assertEqual(actions.open_app("setări"), "Opening Settings.")
        with mock.patch.dict(actions._installed_apps, {"setări": ("Setări", "s")}, clear=True):
            self.assertEqual(actions.open_app("setări"), "Opening Setări.")       # Windows itself in Romanian


class Aloud(test_commands.CommandTest):
    def test_numbers_and_times(self):
        for lang, texts in {
                "ro": {"Este ora 14:30.": "Este ora 14 și 30.", "Este ora 9:00.": "Este ora 9.",
                       "Este ora 2:12.": "Este ora două și douăsprezece.", "La 22:00.": "La douăzeci și două.",
                       "Am pus un cronometru de 2 minute.": "Am pus un cronometru de două minute.",
                       "Mai sunt 21 de minute.": "Mai sunt douăzeci și una de minute.",
                       "Mai ai 1 oră și 1 minut.": "Mai ai o oră și un minut.", "Hmm, nu știu.": "nu știu.",
                       "Durează 5 minute.": "Durează 5 minute.", "Scor 2:1.": "Scor 2:1.", "2,5 ore": "2,5 ore",
                       "102 minute": "102 minute", "2 pași": "2 pași", "3.12 minute": "3.12 minute"},
                "fr": {"Il est 14:30.": "Il est 14 heures 30.", "Il est 9:00.": "Il est 9 heures.",
                       "Il est 1:00.": "Il est une heure.", "À 14h30.": "À 14 heures 30.", "À 9h, oui.": "À 9 heures, oui.",
                       "Encore 21 minutes.": "Encore vingt et une minutes.", "1 minute": "une minute",
                       "11 minutes": "11 minutes", "71 minutes": "71 minutes", "2 h de film": "2 heures de film",
                       "Score 2:1.": "Score 2:1.", "1,5 heures": "1,5 heures"},
                "en": {"It's 9:00.": "It's 9:00.", "Hmm, 2 minutes": "Hmm, 2 minutes"}}.items():
            for text, spoken in texts.items():
                self.assertEqual(aloud.for_voice(text, lang), spoken)

    def test_only_the_voice_gets_it(self):
        self.model = {}
        self.assertRegex(self.say("Cât e ceasul?", "ro"), r"^Este ora \d\d:\d\d\.$")


if __name__ == "__main__":
    test_nova.unittest.main()

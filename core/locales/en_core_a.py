"""Traductions anglaises de core/ (partie A) : envoi, clé, mises à jour, sauvegardes, alertes."""
from __future__ import annotations

EN = {
    # core/transfer.py
    'Gabarits de cadre indicatifs, non vérifiés sur la machine.':
        'Indicative hoop templates, not verified on the machine.',
    "La conversion en EXP n'est pas encore disponible.":
        'EXP conversion is not available yet.',
    'Aucun point cousu':
        'No stitches',
    'Fichier tronqué':
        'Truncated file',
    'Fichier vide':
        'Empty file',
    "Variante .exp du catalogue utilisée ; son contenu n'est pas vérifié par l'empreinte du motif choisi.":
        "Catalog .exp variant used; its content is not checked against the chosen design's fingerprint.",
    'Envoi impossible : {problems}':
        'Cannot send: {problems}',
    '{n} envoyé':
        '{n} sent',
    '{n} envoyés':
        '{n} sent',
    '{n} avertissement':
        '{n} warning',
    '{n} avertissements':
        '{n} warnings',
    'annulé':
        'cancelled',
    'envoyé':
        'sent',
    'échec':
        'failed',
    'ignoré':
        'skipped',
    'incertain':
        'uncertain',
    'refusé':
        'refused',
    'Fichier introuvable.':
        'File not found.',
    'Motif illisible : {error}':
        'Unreadable design: {error}',
    'Motif vide (aucun point).':
        'Empty design (no stitches).',
    'Avertissement bloquant : {warning}':
        'Blocking warning: {warning}',
    'Format VIP non envoyable (non pris en charge).':
        'VIP format cannot be sent (not supported).',
    "Format {fmt} : non envoyable en l'état. ":
        'Format {fmt}: cannot be sent as is. ',
    'Une variante .EXP du même nom existe dans le catalogue : {name}':
        'A .EXP variant with the same name exists in the catalog: {name}',
    'Conversion explicite en EXP possible (les couleurs des fils sont perdues).':
        'Explicit conversion to EXP is possible (thread colors are lost).',
    'Ce nom est déjà utilisé dans ce lot.':
        'This name is already used in this batch.',
    'Fichier illisible : {error}':
        'Unreadable file: {error}',
    "Fichier modifié depuis l'analyse : réanalysez le dossier.":
        'File changed since the analysis: analyze the folder again.',
    'Conversion impossible.':
        'Conversion failed.',
    'Fichier modifié pendant la conversion : réanalysez le dossier.':
        'File changed during the conversion: analyze the folder again.',
    'Fichier illisible pendant la conversion.':
        'Unreadable file during the conversion.',
    'Conversion refusée : le fichier converti est illisible ou vide.':
        'Conversion refused: the converted file is unreadable or empty.',
    'Conversion refusée : {name} différente après relecture ({a:.1f} mm → {b:.1f} mm).':
        'Conversion refused: {name} differs after re-reading ({a:.1f} mm → {b:.1f} mm).',
    'hauteur':
        'height',
    'largeur':
        'width',
    'Converti en EXP : les couleurs des fils sont perdues (les changements de couleur sont conservés).':
        'Converted to EXP: thread colors are lost (color changes are kept).',
    'Rotation / bobines impossibles':
        'Rotation / spools not possible',
    'Lecture impossible.':
        'Cannot read.',
    'EXP illisible : {error}':
        'Unreadable EXP: {error}',
    'Bobine supprimée : couleur du fichier utilisée pour la partie {part}.':
        "Spool deleted: the file's color is used for part {part}.",
    'Bloc {block} inexistant dans ce motif : attribution ignorée.':
        'Block {block} does not exist in this design: assignment ignored.',
    'Aperçu .BMP non envoyé (il ne correspondrait plus au motif modifié) : {error}':
        '.BMP preview not sent (it would no longer match the modified design): {error}',
    'Après correction : {issue} ({note})':
        'After correction: {issue} ({note})',
    'Après rotation : {issue} ({note})':
        'After rotation: {issue} ({note})',
    'La clé est hors ligne.':
        'The key is offline.',
    'La clé est occupée par un autre transfert : réessayez dans un instant.':
        'The key is busy with another transfer: try again in a moment.',
    'Aucune carte SD détectée dans la clé.':
        'No SD card detected in the key.',
    'Espace insuffisant sur la clé : {need} Kio nécessaires, {free} Kio libres.':
        'Not enough space on the key: {need} KiB needed, {free} KiB free.',
    '« {name} » dépasse la taille maximale acceptée par la clé ({max} Kio).':
        '“{name}” exceeds the maximum size accepted by the key ({max} KiB).',
    "Annulé avant l'envoi.":
        'Cancelled before sending.',
    'Format non-EXP : choisissez la variante .EXP ou la conversion.':
        'Non-EXP format: choose the .EXP variant or the conversion.',
    'Avertissements non confirmés.':
        'Warnings not confirmed.',
    'Déjà sur la clé (« {name} »).':
        'Already on the key (“{name}”).',
    'Ignoré : un fichier de ce nom existe déjà sur la clé.':
        'Skipped: a file with this name already exists on the key.',
    'Lot interrompu : {message}':
        'Batch interrupted: {message}',
    'aperçu non transmis':
        'preview not sent',
    'couleurs non transmises':
        'colors not sent',
    '{name} non envoyé (envoi interrompu) : {effect}':
        '{name} not sent (sending interrupted): {effect}',
    "La clé n'a pas accepté ce type de fichier plus tôt : {name} non envoyé, {effect}":
        'The key did not accept this file type earlier: {name} not sent, {effect}',
    '{name} illisible ({error}) : {effect}':
        '{name} unreadable ({error}): {effect}',
    '{name} existe déjà sur la clé avec un contenu différent : conservé, {effect}':
        '{name} already exists on the key with different content: kept, {effect}',
    "La clé n'a pas accepté {name} : {effect}":
        'The key did not accept {name}: {effect}',
    '{name} non envoyé ({msg}) : {effect}':
        '{name} not sent ({msg}): {effect}',
    'empreinte différente renvoyée par la clé':
        'different fingerprint returned by the key',
    'Reçu (vérifié après coup via la liste des fichiers).':
        'Received (verified afterwards via the file list).',
    "Non envoyé : l'ancien fichier est resté en place.":
        'Not sent: the old file was left in place.',
    'Un fichier de ce nom existe sur la clé mais son contenu diffère : vérifiez la clé.':
        'A file with this name exists on the key but its content differs: check the key.',
    'Non reçu : aucune trace du fichier sur la clé.':
        'Not received: no trace of the file on the key.',
    "Annulé en toute fin d'envoi : le fichier a pu arriver sur la clé, vérifiez-la.":
        'Cancelled at the very end of sending: the file may have reached the key, check it.',
    'Envoi annulé.':
        'Sending cancelled.',
    "Envoi annulé pendant l'attente.":
        'Sending cancelled while waiting.',
    'Ignoré : un fichier de ce nom existe déjà.':
        'Skipped: a file with this name already exists.',
    "Résultat incertain : la clé n'a pas répondu et la liste des fichiers est inaccessible. Vérifiez la clé.":
        'Uncertain result: the key did not answer and the file list is unreachable. Check the key.',
    'La clé a renvoyé une empreinte différente.':
        'The key returned a different fingerprint.',
    'Envoyé.':
        'Sent.',
    'Fichier déjà identique.':
        'File already identical.',
    # core/transfer.py (tuple de pluriels)
    '{n} ignoré':
        '{n} skipped',
    '{n} ignorés':
        '{n} skipped',
    '{n} échec':
        '{n} failure',
    '{n} échecs':
        '{n} failures',
    '{n} résultat incertain':
        '{n} uncertain result',
    '{n} résultats incertains':
        '{n} uncertain results',
    '{n} annulé':
        '{n} cancelled',
    '{n} annulés':
        '{n} cancelled',
    '{n} refusé':
        '{n} refused',
    '{n} refusés':
        '{n} refused',
    # core/key_client.py
    "Accès refusé : jeton d'authentification invalide.":
        'Access denied: invalid authentication token.',
    'Requête refusée par la clé.':
        'Request refused by the key.',
    'Fichier introuvable sur la clé.':
        'File not found on the key.',
    'Un fichier de ce nom existe déjà sur la clé.':
        'A file with this name already exists on the key.',
    'La clé est actuellement utilisée par la machine à broder.':
        'The key is currently in use by the embroidery machine.',
    'Une autre opération est déjà en cours sur la clé.':
        'Another operation is already in progress on the key.',
    'Nom de fichier invalide pour la clé.':
        'Invalid file name for the key.',
    'Requête refusée par la clé (HTTP 400).':
        'Request refused by the key (HTTP 400).',
    'Le fichier a été corrompu pendant le transfert.':
        'The file was corrupted during transfer.',
    'Paramètres Wi-Fi invalides.':
        'Invalid Wi-Fi settings.',
    'La carte SD de la clé est indisponible.':
        "The key's SD card is unavailable.",
    'Espace insuffisant sur la carte SD.':
        'Not enough space on the SD card.',
    'Fichier trop volumineux pour la clé.':
        'File too large for the key.',
    'La clé a refusé ce réglage : valeur hors limites.':
        'The key refused this setting: value out of range.',
    'La clé a refusé le logiciel : fichier incompatible ou incomplet.':
        'The key refused the software: incompatible or incomplete file.',
    'La clé ne répond pas (délai dépassé).':
        'The key is not responding (timed out).',
    "Impossible de joindre la clé. Vérifiez qu'elle est allumée et sur le même réseau.":
        'Cannot reach the key. Check that it is powered on and on the same network.',
    'Redirection refusée : réponse inattendue de la clé.':
        'Redirect refused: unexpected response from the key.',
    'Erreur renvoyée par la clé (HTTP {status}).':
        'Error returned by the key (HTTP {status}).',
    'Réponse illisible de la clé.':
        'Unreadable response from the key.',
    'Réponse inattendue de la clé.':
        'Unexpected response from the key.',
    'Réponse /status invalide.':
        'Invalid /status response.',
    "Version d'API de la clé non prise en charge.":
        'Key API version not supported.',
    'Réponse /files invalide.':
        'Invalid /files response.',
    "Connexion interrompue pendant l'envoi.":
        'Connection interrupted while sending.',
    "Réponse d'envoi inattendue.":
        'Unexpected send response.',
    "Réponse d'envoi invalide.":
        'Invalid send response.',
    'Réponse inattendue à la mise à jour.':
        'Unexpected response to the update.',
    'Le firmware de la clé est trop ancien : mettez-le à jour pour utiliser cette fonction.':
        "The key's firmware is too old: update it to use this feature.",
    'Connexion interrompue pendant la lecture.':
        'Connection interrupted while reading.',
    'Fichier trop volumineux.':
        'File too large.',
    'Réponse de renommage invalide.':
        'Invalid rename response.',
    'Réponse inattendue au redémarrage.':
        'Unexpected response to the restart.',
    'Réponse de vidage invalide.':
        'Invalid dump response.',
    'Le délai de veille doit être compris entre 15 et 3600 s.':
        'The sleep delay must be between 15 and 3600 s.',
    'Réponse /wake invalide.':
        'Invalid /wake response.',
    'Réponse /config invalide.':
        'Invalid /config response.',
    "Aucune commande d'écran.":
        'No screen command.',
    'Réponse /screen/info invalide.':
        'Invalid /screen/info response.',
    'Réponse inattendue à la configuration Wi-Fi.':
        'Unexpected response to the Wi-Fi configuration.',
    # core/key_setup.py
    "la carte est en lecture seule (verrou de l'adaptateur SD, ou carte protégée)":
        'the card is read-only (SD adapter lock, or protected card)',
    'la carte est pleine':
        'the card is full',
    'la clé a été débranchée':
        'the key was unplugged',
    'erreur de lecture/écriture de la carte (carte abîmée ou mal insérée)':
        'card read/write error (damaged or badly inserted card)',
    "macOS refuse l'écriture sur la carte":
        'macOS refuses to write to the card',
    "Impossible d'écrire sur la carte de la clé : {reason}.":
        "Cannot write to the key's card: {reason}.",
    "Le Mac n'a pas pu éjecter la clé : fermez les fenêtres qui l'utilisent, puis réessayez.":
        'The Mac could not eject the key: close any windows using it, then try again.',
    "Le port de la clé est déjà utilisé par un autre programme (moniteur série, Arduino IDE, autre fenêtre de l'app…) : fermez-le puis réessayez.":
        "The key's port is already in use by another program (serial monitor, Arduino IDE, another app window…): close it and try again.",
    "macOS refuse l'accès au port de la clé : débranchez-la et rebranchez-la.":
        "macOS refuses access to the key's port: unplug the key and plug it back in.",
    "La clé a disparu pendant l'opération : vérifiez le câble, puis rebranchez-la en maintenant BOOT.":
        'The key disappeared during the operation: check the cable, then plug it back in while holding BOOT.',
    'La clé ne répond pas en mode installation : débranchez-la, maintenez BOOT en la rebranchant, puis réessayez.':
        'The key is not responding in install mode: unplug it, hold BOOT while plugging it back in, then try again.',
    "Ce n'est pas une clé ESP32-S3 (T-Dongle-S3) : vérifiez la carte branchée.":
        'This is not an ESP32-S3 key (T-Dongle-S3): check the connected board.',
    'La clé a cessé de répondre : utilisez un autre câble ou un port USB du Mac (sans hub), puis réessayez.':
        'The key stopped responding: use another cable or a USB port directly on the Mac (no hub), then try again.',
    'esptool est introuvable : installez-le avec « brew install esptool ».':
        'esptool not found: install it with “brew install esptool”.',
    'La clé ne répond pas (60 s) : débranchez-la, maintenez BOOT en la rebranchant, puis réessayez.':
        'The key is not responding (60 s): unplug it, hold BOOT while plugging it back in, then try again.',
    'Aucune clé ESP32-S3 ne répond sur {port}. Débranchez-la, maintenez BOOT en la rebranchant, puis réessayez.':
        'No ESP32-S3 key is responding on {port}. Unplug it, hold BOOT while plugging it back in, then try again.',
    "Firmware non compilé : lancez « scripts/key_tool.sh build » (ou « Compiler » dans l'app).":
        'Firmware not built: run “scripts/key_tool.sh build” (or “Build” in the app).',
    'Fichier de firmware manquant : {name}.':
        'Missing firmware file: {name}.',
    'Les sources du logiciel de la clé ne sont pas dans cette application : impossible de le recompiler ici.':
        "The key's software sources are not included in this application: it cannot be rebuilt here.",
    'arduino-cli est introuvable : installez-le avec « brew install arduino-cli ».':
        'arduino-cli not found: install it with “brew install arduino-cli”.',
    'Préparation du logiciel interrompue.':
        'Software preparation interrupted.',
    ' Vérifiez la connexion Internet (première préparation : téléchargement des outils).':
        ' Check your Internet connection (first preparation: tools are downloaded).',
    'La préparation du logiciel a échoué.{hint} Détail : {detail}':
        'Software preparation failed.{hint} Details: {detail}',
    'Impossible de lancer esptool : {error}':
        'Cannot launch esptool: {error}',
    "Installation interrompue : la clé n'a plus de logiciel complet. Rebranchez-la en maintenant BOOT et relancez l'installation avant de l'utiliser.":
        'Installation interrupted: the key no longer has complete software. Plug it back in while holding BOOT and restart the installation before using it.',
    "L'installation a échoué : rebranchez la clé en maintenant BOOT et réessayez.":
        'Installation failed: plug the key back in while holding BOOT and try again.',
    " La clé n'a peut-être plus de logiciel complet : relancez l'installation. Détail : {detail}":
        ' The key may no longer have complete software: restart the installation. Details: {detail}',
    "La clé est branchée en mode installation (bouton BOOT) : elle n'a pas de Wi-Fi dans ce mode. Ouvrez « Configurer une nouvelle clé » et installez le logiciel, ou rebranchez-la sans appuyer sur BOOT.":
        'The key is plugged in in install mode (BOOT button): it has no Wi-Fi in this mode. Open “Set Up a New Key” and install the software, or plug it back in without pressing BOOT.',
    "La clé est branchée sur ce Mac mais ne répond pas sur le réseau : son Wi-Fi n'est pas configuré ou incorrect (écran « CONFIG WIFI »). Faites l'étape 2 de « Préparer une nouvelle clé ». La clé ne capte que le 2,4 GHz : vérifiez que votre box diffuse ce réseau en 2,4 GHz et que le mot de passe est exact.":
        'The key is plugged into this Mac but does not respond on the network: its Wi-Fi is not set up or is incorrect (“CONFIG WIFI” screen). Do step 2 of “Set Up a New Key”. The key only supports 2.4 GHz: check that your router broadcasts this network on 2.4 GHz and that the password is correct.',
    "Aucune clé trouvée. Vérifiez qu'elle est alimentée, que son écran affiche le nom de votre réseau, et que ce Mac est sur le même Wi-Fi. Attention : la clé ne capte que le 2,4 GHz : vérifiez que votre box diffuse ce réseau en 2,4 GHz et que le mot de passe est exact (l'écran de la clé affiche « CONFIG WIFI » si elle n'a pas pu se connecter).":
        "No key found. Check that it is powered, that its screen shows your network name, and that this Mac is on the same Wi-Fi. Note: the key only supports 2.4 GHz: check that your router broadcasts this network on 2.4 GHz and that the password is correct (the key's screen shows “CONFIG WIFI” if it could not connect).",
    # core/bernina_export.py
    'INF impossible : {n} couleurs (1 à {max} attendues).':
        'INF not possible: {n} colors (1 to {max} expected).',
    'Couleur invalide pour le fil {i}.':
        'Invalid color for thread {i}.',
    'INF : fichier trop court.':
        'INF: file too short.',
    'INF : en-tête invalide (1 et 8 attendus).':
        'INF: invalid header (1 and 8 expected).',
    'INF : taille déclarée incohérente avec la taille du fichier.':
        'INF: declared size inconsistent with the file size.',
    'INF : fichier tronqué.':
        'INF: truncated file.',
    "INF : longueur de l'entrée {k} invalide.":
        'INF: invalid length for entry {k}.',
    "INF : numéro d'entrée {number} au lieu de {k}.":
        'INF: entry number {number} instead of {k}.',
    "INF : textes de l'entrée {k} mal formés.":
        'INF: malformed text for entry {k}.',
    "INF : texte de l'entrée {k} illisible (cp1252).":
        'INF: text of entry {k} unreadable (cp1252).',
    'INF : octets en trop après la dernière entrée.':
        'INF: extra bytes after the last entry.',
    'Vignette impossible : aucun point cousu à dessiner.':
        'Thumbnail not possible: no stitches to draw.',
    'BMP : taille {size} octets au lieu de {expected}.':
        'BMP: size {size} bytes instead of {expected}.',
    'BMP : signature invalide.':
        'BMP: invalid signature.',
    'BMP : en-tête de fichier invalide (taille, réservé ou décalage des pixels).':
        'BMP: invalid file header (size, reserved field or pixel offset).',
    "BMP : en-tête d'image invalide (100x100, 8 bits, sans compression attendus).":
        'BMP: invalid image header (100x100, 8-bit, uncompressed expected).',
    'BMP : palette différente de la palette standard.':
        'BMP: palette differs from the standard palette.',
    "Contrôle de l'EXP produit : {error}":
        'Check of the produced EXP: {error}',
    "Contrôle de l'EXP produit : {details}":
        'Check of the produced EXP: {details}',
    "Contrôle de l'EXP produit : nombre de blocs différent de la source.":
        'Check of the produced EXP: block count differs from the source.',
    "Contrôle de l'EXP produit : boîte englobante différente de la source.":
        'Check of the produced EXP: bounding box differs from the source.',
    "Contrôle de l'EXP produit : dessin non centré.":
        'Check of the produced EXP: design not centered.',
    "Contrôle de l'EXP produit : points cousus perdus (bloc {i}).":
        'Check of the produced EXP: stitches lost (block {i}).',
    'Liste de fils vide.':
        'Empty thread list.',
    '{n} fils fournis pour {nb} blocs de couleur : nombre incohérent, export refusé.':
        '{n} threads provided for {nb} color blocks: inconsistent count, export refused.',
    '{n} fils fournis pour {nb} blocs : couleurs manquantes complétées par une palette approximative.':
        '{n} threads provided for {nb} blocks: missing colors filled in with an approximate palette.',
    'Fichier .inf compagnon ignoré : {error}':
        'Companion .inf file ignored: {error}',
    'Fichier .inf compagnon ignoré : {n} couleurs pour {nb} blocs.':
        'Companion .inf file ignored: {n} colors for {nb} blocks.',
    'Couleurs approximatives : aucune palette fiable trouvée, palette par défaut utilisée.':
        'Approximate colors: no reliable palette found, default palette used.',
    'Dossier de destination illisible : {error}':
        'Destination folder unreadable: {error}',
    "Les trois fichiers n'ont pas le même nom de base.":
        'The three files do not share the same base name.',
    '(aucune)':
        '(none)',
    'Extension {ext} au lieu de {expected}.':
        'Extension {ext} instead of {expected}.',
    'Nom de fichier incompatible avec le contrat (1 à 32 caractères [A-Za-z0-9_-]).':
        'File name not compatible with the contract (1 to 32 characters [A-Za-z0-9_-]).',
    'EXP : {error}':
        'EXP: {error}',
    'EXP : {warning}':
        'EXP: {warning}',
    "INF : {n} couleurs pour {nb} blocs dans l'EXP (changements de couleur + 1 attendus).":
        'INF: {n} colors for {nb} blocks in the EXP (color changes + 1 expected).',
    "Export annulé : aucun fichier n'a été créé.":
        'Export cancelled: no file was created.',
    'Contrôle SHA-256 échoué pour {name} : fichiers retirés.':
        'SHA-256 check failed for {name}: files removed.',
    'Aucun nom libre trouvé dans le dossier de destination.':
        'No free name found in the destination folder.',
    "Écriture impossible : {error}. Aucun fichier n'a été conservé.":
        'Cannot write: {error}. No file was kept.',
    'Dossier de destination introuvable : {dest}':
        'Destination folder not found: {dest}',
    'La destination ne doit pas être le dossier du fichier source.':
        "The destination must not be the source file's folder.",
    'Droits insuffisants pour écrire dans le dossier de destination.':
        'Insufficient permissions to write to the destination folder.',
    'Espace libre illisible : {error}':
        'Free space unreadable: {error}',
    'Espace libre insuffisant dans le dossier de destination.':
        'Not enough free space in the destination folder.',
    'Fichier source introuvable : {src}':
        'Source file not found: {src}',
    'Source inutilisable : {error}':
        'Source unusable: {error}',
    'Source illisible : format corrompu ou variante non prise en charge.':
        'Source unreadable: corrupted format or unsupported variant.',
    'Source trop volumineuse.':
        'Source too large.',
    'Source illisible : {error}':
        'Source unreadable: {error}',
    'Trop de blocs de couleur ({nb}).':
        'Too many color blocks ({nb}).',
    'Trio produit non conforme : {details}':
        'Produced trio not compliant: {details}',
    # core/send_report.py
    'Envoyé':
        'Sent',
    'Échec':
        'Failed',
    'Refusé':
        'Refused',
    'Incertain':
        'Uncertain',
    'Annulé':
        'Cancelled',
    'Ignoré':
        'Skipped',
    "La clé a refusé la requête. Causes fréquentes : nom de fichier refusé (accents, espaces, plus de 32 caractères), format autre que .EXP/.INF/.BMP, ou application et logiciel de la clé de versions incompatibles (mettez l'application à jour ; au besoin, réinstallez le logiciel de la clé avec « Configurer une nouvelle clé »).":
        "The key refused the request. Common causes: file name refused (accents, spaces, more than 32 characters), format other than .EXP/.INF/.BMP, or incompatible app and key software versions (update the app; if needed, reinstall the key's software with “Set Up a New Key”).",
    'Nom refusé par la clé : 1 à 32 caractères, lettres sans accents, chiffres, _ ou -, puis « .EXP ». Corrigez-le dans la colonne « Nom sur la machine ».':
        'Name refused by the key: 1 to 32 characters, letters without accents, digits, _ or -, then “.EXP”. Fix it in the “Name on the machine” column.',
    'Un fichier de ce nom est déjà sur la clé : choisissez « Remplacer » ou « Renommer ».':
        'A file with this name is already on the key: choose “Replace” or “Rename”.',
    "La machine lisait la clé à ce moment-là : attendez qu'elle ait fini, puis réessayez.":
        'The machine was reading the key at that moment: wait until it is done, then try again.',
    'Une autre opération était en cours sur la clé : réessayez dans quelques secondes.':
        'Another operation was in progress on the key: try again in a few seconds.',
    'La carte SD de la clé est pleine : supprimez des fichiers (« Voir le contenu de la clé »).':
        "The key's SD card is full: delete some files (“Show Key Contents”).",
    "La carte SD est absente ou illisible : vérifiez qu'elle est bien insérée dans la clé (FAT32), puis rebranchez la clé.":
        'The SD card is missing or unreadable: check that it is properly inserted in the key (FAT32), then plug the key back in.',
    'Fichier trop volumineux pour la clé (4 Mo au plus).':
        'File too large for the key (4 MB maximum).',
    'La clé a refusé le logiciel : fichier incompatible ou incomplet. Réessayez.':
        'The key refused the software: incompatible or incomplete file. Try again.',
    'Le fichier est arrivé abîmé (Wi-Fi instable) : réessayez, la clé près de la box si possible.':
        'The file arrived damaged (unstable Wi-Fi): try again, with the key close to the router if possible.',
    'La clé a mis trop de temps à recevoir le fichier (Wi-Fi faible) : réessayez.':
        'The key took too long to receive the file (weak Wi-Fi): try again.',
    "La clé a refusé la connexion : vérifiez l'adresse de la clé dans Réglages > Lien.":
        "The key refused the connection: check the key's address in Settings > Link.",
    "Aucune trace du fichier sur la clé : la connexion a sans doute été coupée pendant l'envoi. Réessayez.":
        'No trace of the file on the key: the connection was probably cut during sending. Try again.',
    "La clé n'a pas confirmé la réception : ouvrez « Voir le contenu de la clé » pour vérifier si le fichier y est, sinon réessayez.":
        'The key did not confirm reception: open “Show Key Contents” to check whether the file is there, otherwise try again.',
    'La clé a répondu par une erreur ({code}). {message}':
        'The key answered with an error ({code}). {message}',
    'Envoi impossible':
        'Cannot send',
    ' (simulation)':
        ' (simulation)',
    'Envoi annulé — {count}{sim}':
        'Sending cancelled — {count}{sim}',
    '{n} motif envoyé':
        '{n} design sent',
    '{n} motifs envoyés':
        '{n} designs sent',
    '{count} sur la clé{sim}':
        '{count} on the key{sim}',
    'Aucun motif envoyé{sim}':
        'No design sent{sim}',
    '{ok} sur {n} motifs envoyés{sim}':
        '{ok} of {n} designs sent{sim}',
    '{count}{sim}':
        '{count}{sim}',
    'Le détail de chaque fichier est ci-dessous ; « Réessayer » renvoie seulement ceux qui ont échoué.':
        'Details for each file are below; “Retry” only resends those that failed.',
    "Aucun fichier n'a été envoyé.":
        'No file was sent.',
    ' Lisez les avertissements ci-dessous.':
        ' Read the warnings below.',
    "Simulation : aucun fichier n'est parti vers une vraie clé.":
        'Simulation: no file was sent to a real key.',
    'Sur la machine, ouvrez-les depuis la clé USB.':
        'On the machine, open them from the USB key.',
    'Destination : {target}':
        'Destination: {target}',
    'Problème préalable : {problem}':
        'Prior problem: {problem}',
    '    avertissement : {warning}':
        '    warning: {warning}',
    # core/updater.py
    'Mise à jour disponible : relancez le build ou faites git pull.':
        'Update available: rebuild or run git pull.',
    'Serveur de mises à jour injoignable ({error}).':
        'Update server unreachable ({error}).',
    'Limite de requêtes du serveur atteinte : réessayez plus tard.':
        'Server request limit reached: try again later.',
    'Réponse inattendue du serveur de mises à jour (HTTP {status}).':
        'Unexpected response from the update server (HTTP {status}).',
    'Réponse illisible du serveur de mises à jour.':
        'Unreadable response from the update server.',
    'Annulé.':
        'Cancelled.',
    'Nom de fichier de mise à jour invalide.':
        'Invalid update file name.',
    'Aucun fichier de mise à jour pour cette architecture dans la release.':
        'No update file for this architecture in the release.',
    'Empreinte SHA-256 absente de la release : téléchargement refusé.':
        'SHA-256 fingerprint missing from the release: download refused.',
    'Adresse de téléchargement non reconnue.':
        'Download address not recognized.',
    'Fichier de mise à jour trop volumineux : refusé.':
        'Update file too large: refused.',
    'Redirection vers un hôte non reconnu : téléchargement refusé.':
        'Redirect to an unrecognized host: download refused.',
    'Trop de redirections : téléchargement refusé.':
        'Too many redirects: download refused.',
    'Reprise impossible : relancez le téléchargement.':
        'Cannot resume: restart the download.',
    'Téléchargement refusé par le serveur (HTTP {status}).':
        'Download refused by the server (HTTP {status}).',
    'Téléchargement annulé.':
        'Download cancelled.',
    "Téléchargement interrompu ({error}) : il reprendra où il s'est arrêté.":
        'Download interrupted ({error}): it will resume where it stopped.',
    'Écriture impossible : {error}':
        'Cannot write: {error}',
    'Empreinte SHA-256 incorrecte : le fichier téléchargé est refusé et supprimé.':
        'Incorrect SHA-256 fingerprint: the downloaded file is refused and deleted.',
    "L'image disque ne contient pas l'application attendue.":
        'The disk image does not contain the expected application.',
    'Fichier de mise à jour introuvable : relancez le téléchargement.':
        'Update file not found: restart the download.',
    "Impossible de remplacer l'application dans « {folder} » (droits insuffisants). Ouvrez l'image disque et lancez « Installer Broderie Catalogue.command ».":
        'Cannot replace the application in “{folder}” (insufficient permissions). Open the disk image and run “Installer Broderie Catalogue.command”.',
    "Impossible d'ouvrir l'image disque téléchargée (fichier corrompu ?).":
        'Cannot open the downloaded disk image (corrupted file?).',
    'Signature de la nouvelle version invalide : mise à jour refusée.':
        'Invalid signature for the new version: update refused.',
    "L'application contenue dans l'image n'est pas la bonne : mise à jour refusée.":
        'The application in the image is not the right one: update refused.',
    'La copie de la nouvelle version a échoué (espace disque ?).':
        'Copying the new version failed (disk space?).',
    'La copie de la nouvelle version est incomplète : mise à jour refusée.':
        'The copy of the new version is incomplete: update refused.',
    'Installation impossible : {error}':
        'Cannot install: {error}',
    # core/updater.py : mode sources
    'Aucune archive des sources dans la release.':
        'No source archive in the release.',
    'git est introuvable : mise à jour automatique impossible.':
        'git was not found: automatic update not possible.',
    'Dépôt git illisible : mise à jour automatique impossible.':
        'Unreadable git repository: automatic update not possible.',
    'Le dossier des sources contient des modifications non enregistrées : mise à jour refusée pour ne rien perdre. Enregistrez-les (git commit ou git stash) puis réessayez.':
        'The source folder has uncommitted changes: update refused so nothing is lost. Save them (git commit or git stash) and try again.',
    'Impossible de récupérer la version {tag} depuis le dépôt git (réseau ou accès).':
        'Cannot fetch version {tag} from the git repository (network or access).',
    'La branche actuelle a divergé de la version {tag} : fusionnez-la à la main (git merge).':
        'The current branch has diverged from version {tag}: merge it manually (git merge).',
    "Python trop ancien pour extraire l'archive en sécurité : mettez Python à jour.":
        'Python is too old to extract the archive safely: update Python.',
    'Impossible de modifier le dossier des sources « {folder} » (droits insuffisants).':
        'Cannot modify the source folder “{folder}” (insufficient permissions).',
    "L'archive des sources est incomplète ou n'est pas la version {version} : mise à jour refusée.":
        'The source archive is incomplete or is not version {version}: update refused.',
    "Extraction de l'archive impossible : {error}":
        'Cannot extract the archive: {error}',
    # core/backup.py
    'La base de données est endommagée : sauvegarde impossible.':
        'The database is damaged: backup not possible.',
    'Copie de la base impossible ({error}).':
        'Cannot copy the database ({error}).',
    'Pas de sauvegarde en mode démonstration.':
        'No backup in demo mode.',
    'Sauvegarde annulée.':
        'Backup cancelled.',
    'Réglages et bobines':
        'Settings and spools',
    'Bibliothèque « {name} »':
        'Library “{name}”',
    'Sauvegarde impossible : {error}':
        'Cannot back up: {error}',
    "Ce fichier n'est pas une sauvegarde de Broderie Catalogue (manifeste absent).":
        'This file is not a Broderie Catalogue backup (manifest missing).',
    'Manifeste de sauvegarde invalide.':
        'Invalid backup manifest.',
    'Manifeste de sauvegarde illisible.':
        'Unreadable backup manifest.',
    "Ce fichier n'est pas une sauvegarde de Broderie Catalogue.":
        'This file is not a Broderie Catalogue backup.',
    "Cette sauvegarde vient d'une version plus récente de l'application : mettez-la à jour.":
        'This backup comes from a newer version of the application: update it.',
    'Sauvegarde invalide (entrée inattendue).':
        'Invalid backup (unexpected entry).',
    'Sauvegarde incomplète : « {name} » manque.':
        'Incomplete backup: “{name}” is missing.',
    'Sauvegarde altérée : taille de « {name} » incorrecte.':
        'Altered backup: incorrect size for “{name}”.',
    'Sauvegarde corrompue ({name}).':
        'Corrupted backup ({name}).',
    'Sauvegarde altérée : empreinte de « {name} » incorrecte.':
        'Altered backup: incorrect fingerprint for “{name}”.',
    'Fichier de sauvegarde introuvable.':
        'Backup file not found.',
    "Ce fichier n'est pas une sauvegarde valide (archive illisible).":
        'This file is not a valid backup (unreadable archive).',
    'Réglages de la sauvegarde illisibles.':
        'Unreadable backup settings.',
    'Réglages de la sauvegarde invalides.':
        'Invalid backup settings.',
    'Mode de restauration inconnu.':
        'Unknown restore mode.',
    'Pas de restauration en mode démonstration.':
        'No restore in demo mode.',
    'Action de bibliothèque inconnue : {action}.':
        'Unknown library action: {action}.',
    '« {name} » est la bibliothèque ouverte : ouvrez-en une autre, ou restaurez-la comme nouvelle bibliothèque.':
        '“{name}” is the open library: open another one, or restore it as a new library.',
    'Remplacement de « {name} » non confirmé : ignoré.':
        'Replacement of “{name}” not confirmed: skipped.',
    "Sauvegarde de l'état actuel":
        'Backing up the current state',
    'Restauration annulée : la sauvegarde de sécurité a échoué ({error}).':
        'Restore cancelled: the safety backup failed ({error}).',
    'Réglages':
        'Settings',
    'Bobines':
        'Spools',
    '« {name} » : {error}':
        '“{name}”: {error}',
    'Bobine {label} : {error}':
        'Spool {label}: {error}',
    'base de données de la sauvegarde endommagée':
        'backup database damaged',
    'dossier de la bibliothèque introuvable : restaurez-la comme nouvelle':
        'library folder not found: restore it as a new one',
    # core/firmware_update.py
    'Préparation du logiciel…':
        'Preparing the software…',
    'Mise à jour annulée.':
        'Update cancelled.',
    "Le logiciel de la clé n'est pas disponible dans cette application.":
        "The key's software is not available in this application.",
    'Envoi du logiciel à la clé…':
        'Sending the software to the key…',
    'Mise à jour annulée : la clé garde son logiciel actuel.':
        'Update cancelled: the key keeps its current software.',
    '{message} La clé garde son logiciel actuel.':
        '{message} The key keeps its current software.',
    'La clé redémarre…':
        'The key is restarting…',
    'Vérification de la nouvelle version…':
        'Checking the new version…',
    "La nouvelle version n'a pas démarré correctement ; la clé est revenue à l'ancienne (aucune perte).":
        'The new version did not start correctly; the key went back to the old one (nothing lost).',
    'Vérification de la version…':
        'Checking the version…',
    'La clé tourne sur « {current} » au lieu de « {expected} » : relancez la mise à jour.':
        'The key is running “{current}” instead of “{expected}”: restart the update.',
    "La clé n'a pas redémarré : relancez la mise à jour.":
        'The key did not restart: restart the update.',
    'La clé ne répond plus : débranchez-la de la brodeuse et rebranchez-la, puis vérifiez sa version.':
        'The key is no longer responding: unplug it from the embroidery machine and plug it back in, then check its version.',
    # core/contract.py
    'Préréglage inconnu.':
        'Unknown preset.',
    '{field} doit être un entier entre {lo} et {hi}.':
        '{field} must be an integer between {lo} and {hi}.',
    "Puissance d'émission non prise en charge.":
        'Transmit power not supported.',
    'Valeur invalide pour {field}.':
        'Invalid value for {field}.',
    'Réglage inconnu : {field}.':
        'Unknown setting: {field}.',
    'Nom invalide : 1 à 32 caractères (lettres, chiffres, _ ou -), commençant par une lettre ou un chiffre, extension .EXP.':
        'Invalid name: 1 to 32 characters (letters, digits, _ or -), starting with a letter or a digit, .EXP extension.',
    'Nom invalide : nom réservé par le système.':
        'Invalid name: name reserved by the system.',
    "Nom d'hôte vide.":
        'Empty host name.',
    "Nom d'hôte invalide (lettres, chiffres et tirets, 63 caractères maximum).":
        'Invalid host name (letters, digits and hyphens, 63 characters maximum).',
    'Le nom du réseau (SSID) doit faire de 1 à 32 octets.':
        'The network name (SSID) must be 1 to 32 bytes long.',
    'Mot de passe invalide.':
        'Invalid password.',
    'Le mot de passe doit faire de 8 à 63 caractères ASCII imprimables (ou être vide).':
        'The password must be 8 to 63 printable ASCII characters (or empty).',
    # core/discovery.py
    'Test de {host}…':
        'Testing {host}…',
    'Analyse du réseau… {i}/{total}':
        'Scanning the network… {i}/{total}',
    # core/models.py
    # core/key_files.py
    'Aperçu':
        'Preview',
    'Couleurs':
        'Colors',
    'Motif':
        'Design',
    "Ce n'est pas un fichier.":
        'This is not a file.',
    'Fichier trop gros ({size} Ko, maximum {max} Ko).':
        'File too large ({size} KB, maximum {max} KB).',
    'Lecture impossible ({error}).':
        'Cannot read ({error}).',
    'Cette clé ne permet pas de supprimer des fichiers à distance (logiciel trop ancien).':
        'This key does not support deleting files remotely (software too old).',
    # core/machine.py
    'Dessin de {w:.1f} × {h:.1f} mm hors de tous les cadres (maximum {mw:g} × {mh:g} mm).':
        'Design of {w:.1f} × {h:.1f} mm does not fit in any hoop (maximum {mw:g} × {mh:g} mm).',
    'À tourner de 90° pour entrer dans le cadre {name}.':
        'Rotate 90° to fit the {name} hoop.',
    'Fichier vide.':
        'Empty file.',
    'Fichier tronqué : longueur impaire.':
        'Truncated file: odd length.',
    'Fichier trop gros ({size} octets, maximum {max}).':
        'File too large ({size} bytes, maximum {max}).',
    '{msg} Renommage nécessaire.':
        '{msg} Renaming required.',
    'Fichier tronqué : enregistrement de contrôle incomplet.':
        'Truncated file: incomplete control record.',
    'Code 80 {c:02X} présent (toléré dans des EXP existants, non garanti).':
        'Code 80 {c:02X} present (tolerated in existing EXP files, not guaranteed).',
    'Code de contrôle inconnu 80 {c:02X}.':
        'Unknown control code 80 {c:02X}.',
    'Aucun point cousu.':
        'No stitches.',
    '{n} points : au-delà du maximum observé ({max}) ; aucune limite machine documentée.':
        '{n} stitches: above the observed maximum ({max}); no documented machine limit.',
    'Dessin non centré (décalage {cx:.1f} ; {cy:.1f} mm).':
        'Design not centered (offset {cx:.1f}; {cy:.1f} mm).',
    # core/alerts.py
    'Convertir au format de la machine':
        'Convert to EXP',
    "La {name} ne lit que l'EXP. Aucune taille de la famille n'en a.":
        'The {name} only reads EXP. No size in the family has one.',
    "La {name} ne lit que l'EXP.":
        'The {name} only reads EXP.',
    'Aucun fichier EXP':
        'No EXP file',
    'Les couleurs affichées par la machine peuvent être fausses : vérifiez ou remplacez le .INF':
        'The colors shown by the machine may be wrong: check or replace the .INF',
    "Le fichier .INF compagnon n'a pas pu être lu.":
        'The companion .INF file could not be read.',
    'Palette .INF illisible':
        'Unreadable .INF palette',
    'Palette .INF incomplète':
        'Incomplete .INF palette',
    'Le fichier .INF ne décrit pas toutes les couleurs du motif.':
        "The .INF file does not describe all of the design's colors.",
    '{w:.0f} × {h:.0f} mm : ne tient dans aucun cerceau.':
        '{w:.0f} × {h:.0f} mm: does not fit in any hoop.',
    'Ne tient dans aucun cerceau':
        'Does not fit in any hoop',
    'Choisissez une taille plus petite':
        'Choose a smaller size',
    'Corrigez-le dans Bibliothèque › Corrections (réduction, cadre à ajouter)':
        'Fix it in Library › Corrections (reduce, add a hoop)',
    'Lecture partielle':
        'Partial read',
    "Vérifiez l'aperçu et le nombre de points avant de broder, ou réexportez le fichier.":
        'Check the preview and the stitch count before embroidering, or re-export the file.',
    'Fichier introuvable':
        'File not found',
    "Un fichier de ce motif n'existe plus sur le disque.":
        'A file of this design no longer exists on disk.',
    'Restaurez le fichier, ou relancez un scan pour le retirer du catalogue.':
        'Restore the file, or run a scan again to remove it from the catalog.',
    # core/exporter.py
    'Le dossier de destination est introuvable.':
        'The destination folder was not found.',
    "Le dossier de destination n'est pas accessible en écriture.":
        'The destination folder is not writable.',
    'Espace insuffisant sur la destination : {need} Kio nécessaires, {free} Kio libres.':
        'Not enough space on the destination: {need} KiB needed, {free} KiB free.',
    'Impossible de trouver un nom libre.':
        'Cannot find a free name.',
    'Copie annulée.':
        'Copy cancelled.',
    "Erreur d'écriture ou de lecture : {error}":
        'Write or read error: {error}',
    'Échec : {error}':
        'Failed: {error}',
    "la copie ne correspond pas à l'original (SHA-256 différent)":
        'the copy does not match the original (SHA-256 differs)',
    # core/source_guard.py
    "Écriture refusée : « {name} » se trouve dans le dossier source « {root} ». L'application ne modifie jamais vos dossiers sources : choisissez un autre emplacement.":
        'Write refused: “{name}” is inside the source folder “{root}”. The application never modifies your source folders: choose another location.',
    'Conversion refusée : fichier source introuvable.':
        'Conversion refused: source file not found.',
    'Conversion refusée : « {name} » doit être dans le dossier de la source.':
        "Conversion refused: “{name}” must be in the source's folder.",
    "Conversion refusée : « {name} » n'est pas un fichier .EXP, .INF ou .BMP.":
        'Conversion refused: “{name}” is not a .EXP, .INF or .BMP file.',
    'Conversion refusée : la source ne peut pas être modifiée.':
        'Conversion refused: the source cannot be modified.',
    'Conversion refusée : dossier illisible ({error}).':
        'Conversion refused: folder unreadable ({error}).',
    'Conversion refusée : « {name} » existe déjà (aucun écrasement).':
        'Conversion refused: “{name}” already exists (no overwriting).',
}

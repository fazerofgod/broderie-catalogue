"""Traductions de core/ (partie B) : lecture/conversion/contrôle des motifs, bobines, bibliothèques, dépôts, raccourcis."""
from __future__ import annotations

EN = {
    # core/analyzer.py
    "Aucun emplacement accessible.": "No accessible location.",
    "Fichier .inf invalide.": "Invalid .inf file.",
    "Nuancier .inf partiel : {details}": "Partial .inf color chart: {details}",
    "Nuancier .{ext} ignoré : {colors} couleurs pour {blocks} blocs.":
        ".{ext} color chart ignored: {colors} colors for {blocks} blocks.",
    "Nuancier .{ext} ignoré : {reason}": ".{ext} color chart ignored: {reason}",
    # core/autotag_job.py
    "Modèle de reconnaissance visuelle introuvable : tags tirés du nom seulement.":
        "Visual recognition model not found: tags taken from the name only.",
    "{reason} Tags tirés du nom seulement.": "{reason} Tags taken from the name only.",
    "aperçu impossible : fichier absent ou illisible": "preview unavailable: file missing or unreadable",
    "empreinte déjà calculée": "fingerprint already computed",
    # core/convert.py
    "Conversion impossible : mémoire insuffisante.": "Conversion failed: not enough memory.",
    "Conversion impossible : {kind}.": "Conversion failed: {kind}.",
    "Déjà au format EXP.": "Already in EXP format.",
    "VIP non convertible.": "VIP cannot be converted.",
    "Format non lisible : extension non prise en charge.": "Unreadable format: unsupported extension.",
    "Fichier trop volumineux pour être converti.": "File too large to convert.",
    "Fichier illisible : {reason}": "Unreadable file: {reason}",
    "Format non lisible : fichier corrompu ou variante non prise en charge.":
        "Unreadable format: corrupted file or unsupported variant.",
    "Séquins non pris en charge.": "Sequins are not supported.",
    "Aucun point cousu dans ce fichier.": "No stitches in this file.",
    "{n} point de plus de 12,7 mm découpé en points réguliers.":
        "{n} stitch longer than 12.7 mm split into regular stitches.",
    "{n} points de plus de 12,7 mm découpés en points réguliers.":
        "{n} stitches longer than 12.7 mm split into regular stitches.",
    "Vérification de la conversion échouée : {detail}": "Conversion check failed: {detail}",
    "Fichier vide.": "Empty file.",
    "Longueur impaire.": "Odd length.",
    "Le fichier ne commence pas par un saut.": "The file does not start with a jump.",
    "Enregistrement de contrôle tronqué.": "Truncated control record.",
    "Code de contrôle interdit 0x{code}.": "Forbidden control code 0x{code}.",
    "Changement de couleur avec déplacement.": "Color change with movement.",
    "Déplacement de -128 interdit.": "Movement of -128 is forbidden.",
    "Saut ou changement de couleur en fin de fichier.": "Jump or color change at the end of the file.",
    "Bloc de couleur vide.": "Empty color block.",
    "Nombre de blocs différent ({got} au lieu de {expected}).": "Different number of blocks ({got} instead of {expected}).",
    "Position cousue absente ou déplacée (bloc {block}).": "Stitch position missing or moved (block {block}).",
    "Point inséré hors du segment d'origine (bloc {block}).": "Stitch inserted outside the original segment (block {block}).",
    "Dimensions différentes de la source.": "Dimensions differ from the source.",
    "Dessin non centré.": "Design not centered.",
    # core/convert_job.py
    "Cette carte a déjà un EXP.": "This card already has an EXP.",
    "Fichier source introuvable sur le disque.": "Source file not found on disk.",
    "Format VIP non convertible.": "VIP format cannot be converted.",
    "Format illisible : fichier corrompu ou variante non prise en charge.":
        "Unreadable format: corrupted file or unsupported variant.",
    "Dossier en lecture seule : conversion impossible à côté de l'original.":
        "Read-only folder: cannot convert next to the original.",
    "Conversion refusée : le fichier converti est illisible ou vide.": "Conversion refused: the converted file is unreadable or empty.",
    "Conversion refusée : largeur différente après relecture ({a} mm → {b} mm).":
        "Conversion refused: width differs after re-reading ({a} mm → {b} mm).",
    "Conversion refusée : hauteur différente après relecture ({a} mm → {b} mm).":
        "Conversion refused: height differs after re-reading ({a} mm → {b} mm).",
    "Préparation": "Preparing",
    "Conversion": "Conversion",
    "Couleurs": "Colors",
    "Lecture": "Reading",
    "Vérification": "Checking",
    "Le fichier source a changé pendant la conversion : rien n'a été écrit.":
        "The source file changed during conversion: nothing was written.",
    "Écriture": "Writing",
    "Contrôle d'écriture échoué pour {name}.": "Write check failed for {name}.",
    "Annulé : aucun fichier n'a été conservé.": "Cancelled: no file was kept.",
    "Conversion refusée : « {name} » existe déjà (aucun écrasement).":
        "Conversion refused: “{name}” already exists (no overwriting).",
    "Écriture impossible : {reason}.": "Cannot write: {reason}.",
    "Annulé.": "Cancelled.",
    # core/converted_store.py
    "La source a changé : empreinte différente de celle demandée.": "The source changed: fingerprint differs from the requested one.",
    "La source a changé pendant la conversion.": "The source changed during conversion.",
    "Écriture du cache impossible : {reason}": "Cannot write to the cache: {reason}",
    # core/corrections.py
    "Retirer {n} point isolé": "Remove {n} stray stitch",
    "Retirer {n} points isolés": "Remove {n} stray stitches",
    "Retire {n} point isolé qui gonfle l'encombrement ; motif recentré.":
        "Removes {n} stray stitch that inflates the size; design recentered.",
    "Retire {n} points isolés qui gonflent l'encombrement ; motif recentré.":
        "Removes {n} stray stitches that inflate the size; design recentered.",
    "Même nombre de points sur une surface réduite : densité +{pct} %.":
        "Same number of stitches on a smaller area: density +{pct}%.",
    "Réduction forte : risque de points trop serrés et de casse du fil ; testez sur une chute.":
        "Strong reduction: risk of stitches too tight and thread breaks; test on scrap fabric.",
    "Réduire à {pct} % — cadre {hoop} (tourné de 90°)": "Reduce to {pct}% — {hoop} hoop (rotated 90°)",
    "Réduire à {pct} % — cadre {hoop}": "Reduce to {pct}% — {hoop} hoop",
    "Taille finale {w} × {h} mm.": "Final size {w} × {h} mm.",
    "Vous avez un cadre d'au moins {w}×{h} mm ? Ajoutez-le à vos cadres":
        "Do you have a hoop of at least {w}×{h} mm? Add it to your hoops",
    "Ajoutez ce cadre dans les Réglages : le motif n'est alors plus hors cadre.":
        "Add this hoop in Settings: the design will then fit.",
    "Cette correction ne modifie pas le fichier.": "This fix does not change the file.",
    "Motif illisible ou vide.": "Design unreadable or empty.",
    "Contrôle de l'EXP corrigé : {detail}": "Corrected EXP check: {detail}",
    "Contrôle de l'EXP corrigé : {got} points au lieu de {expected}.": "Corrected EXP check: {got} stitches instead of {expected}.",
    "Contrôle de l'EXP corrigé : dimensions {w} x {h} mm au lieu de {ew} x {eh} mm.":
        "Corrected EXP check: dimensions {w} x {h} mm instead of {ew} x {eh} mm.",
    "Correction enregistrée": "Saved fix",
    "Cette correction ne s'enregistre pas.": "This fix cannot be saved.",
    # core/db.py
    "La base de données a été créée par une version plus récente de l'application (schéma {current}, supporté {latest}). Mettez l'application à jour.":
        "The database was created by a newer version of the application (schema {current}, supported {latest}). Please update the application.",
    "Échec de la migration {name} : {reason}": "Migration {name} failed: {reason}",
    # core/deps.py
    "absent ou illisible : {files}": "missing or unreadable: {files}",
    "absent": "missing",
    "L'installation de dépendances est désactivée dans l'application packagée.":
        "Installing dependencies is disabled in the packaged application.",
    "{package} : composant absent": "{package}: component missing",
    "Reconnaissance visuelle indisponible : composant absent de cette version":
        "Visual recognition unavailable: component missing from this version",
    "Partage natif indisponible : composant absent de cette version (Copier et .zip restent disponibles)":
        "Native sharing unavailable: component missing from this version (Copy and .zip remain available)",
    "Modèle de reconnaissance visuelle": "Visual recognition model",
    "L'application est incomplète ou endommagée : reconstruisez-la ou réinstallez-la.":
        "The application is incomplete or damaged: rebuild or reinstall it.",
    "Cette version de {app} nécessite macOS {minimum} ou plus récent (version installée : {current}).":
        "This version of {app} requires macOS {minimum} or later (installed version: {current}).",
    # core/design_check.py
    "Dessin de {w} × {h} mm : trop grand pour la carte de densité (maximum {max} mm par côté).":
        "Design of {w} × {h} mm: too large for the density map (maximum {max} mm per side).",
    "Dessin trop grand pour la carte de densité.": "Design too large for the density map.",
    "{label} : valeur très élevée, {value} {unit} (seuil indicatif {threshold}). {advice}":
        "{label}: very high value, {value} {unit} (indicative threshold {threshold}). {advice}",
    "{label} : valeur élevée, {value} {unit} (seuil indicatif {threshold}). {advice}":
        "{label}: high value, {value} {unit} (indicative threshold {threshold}). {advice}",
    "Densité maximale": "Maximum density",
    "Réduire la densité ou le nombre de couches à cet endroit.": "Reduce the density or the number of layers here.",
    "Nombre de pénétrations": "Number of penetrations",
    "Risque de perforer le tissu : espacer les points.": "Risk of perforating the fabric: space the stitches out.",
    "Part de points courts (< 0,3 mm)": "Share of short stitches (< 0.3 mm)",
    "Supprimer les points parasites ou fusionner les doublons.": "Remove stray stitches or merge duplicates.",
    "Point très long : {value} mm (seuil indicatif {threshold} mm). Risque d'accroche : ajouter des points intermédiaires.":
        "Very long stitch: {value} mm (indicative threshold {threshold} mm). Risk of snagging: add intermediate stitches.",
    "Part de points > 7 mm : {value} % (seuil indicatif {threshold} %). Ces points longs peuvent accrocher : les raccourcir.":
        "Share of stitches > 7 mm: {value}% (indicative threshold {threshold}%). These long stitches may snag: shorten them.",
    "{n} couleurs (seuil indicatif {threshold}) : beaucoup de changements de fil, à vérifier.":
        "{n} colors (indicative threshold {threshold}): many thread changes, worth checking.",
    "{n} points : au-delà du maximum observé ({threshold}), ce n'est pas une limite machine documentée.":
        "{n} stitches: above the highest observed ({threshold}); this is not a documented machine limit.",
    "{n} point à coordonnées invalides (non finies) : fichier corrompu, ne pas l'envoyer.":
        "{n} stitch with invalid (non-finite) coordinates: corrupted file, do not send it.",
    "{n} points à coordonnées invalides (non finies) : fichier corrompu, ne pas l'envoyer.":
        "{n} stitches with invalid (non-finite) coordinates: corrupted file, do not send it.",
    "Contrôle impossible ({kind}) : fichier non analysable.": "Check failed ({kind}): file cannot be analyzed.",
    "Aucun point cousu : rien à broder.": "No stitches: nothing to embroider.",
    "{reason} Fichier aberrant : ne pas l'envoyer.": "{reason} Abnormal file: do not send it.",
    "Dessin de {w} × {h} mm hors de tous les cadres (maximum {mw} × {mh} mm) : réduire le dessin.":
        "Design of {w} × {h} mm exceeds every hoop (maximum {mw} × {mh} mm): reduce the design.",
    "{detail} Cadre retenu : {hoop}.": "{detail} Hoop selected: {hoop}.",
    "Le fichier .inf compte {colors} pour {blocks} dans le motif : régénérer le .inf.":
        "The .inf file has {colors} for {blocks} in the design: regenerate the .inf.",
    "{n} couleur": "{n} color",
    "{n} couleurs": "{n} colors",
    "{n} bloc": "{n} block",
    "{n} blocs": "{n} blocks",
    ".inf compagnon illisible ({kind}) : régénérer le .inf.": "Companion .inf unreadable ({kind}): regenerate the .inf.",
    # core/embroidery.py
    "Bobine insuffisante": "Not enough thread on spool",
    "Bobine presque vide": "Spool almost empty",
    "{head} : {name} (reste {left} m, il faut {need} m)": "{head}: {name} ({left} m left, {need} m needed)",
    "Motif introuvable.": "Design not found.",
    "Aucune bobine attribuée : aucun fil déduit.": "No spool assigned: no thread deducted.",
    "Fichier illisible : aucun fil déduit.": "Unreadable file: no thread deducted.",
    "Une bobine attribuée n'existe plus.": "An assigned spool no longer exists.",
    "{label} : longueur de bobine inconnue, restant non suivi.": "{label}: spool length unknown, remaining thread not tracked.",
    "Pas de dossier pour la photo : non copiée.": "No folder for the photo: not copied.",
    "Photo non copiée : {reason}": "Photo not copied: {reason}",
    # core/formats/exp.py
    "Fichier tronqué : fin de données incomplète.": "Truncated file: incomplete end of data.",
    "Code de contrôle EXP inconnu 0x{code} ignoré ({count} fois).": "Unknown EXP control code 0x{code} ignored ({count} times).",
    "Code de contrôle EXP inconnu 0x{code} ignoré.": "Unknown EXP control code 0x{code} ignored.",
    # core/formats/reader.py
    "Palette du fichier incomplète ({threads} fils pour {colors} couleurs) : couleurs manquantes approximatives.":
        "Incomplete file palette ({threads} threads for {colors} colors): missing colors are approximate.",
    "Format {fmt} non pris en charge : le fichier est listé mais ne peut pas être prévisualisé.":
        "{fmt} format not supported: the file is listed but cannot be previewed.",
    "Fichier trop volumineux pour être analysé.": "File too large to analyze.",
    "Format non lisible : {kind}.": "Unreadable format: {kind}.",
    # core/hoops.py
    "Donnez un nom au cerceau.": "Give the hoop a name.",
    "Le nom est limité à {max} caractères.": "The name is limited to {max} characters.",
    "Les dimensions doivent être des nombres.": "Dimensions must be numbers.",
    "Les dimensions doivent être comprises entre 0 et {max} mm.": "Dimensions must be between 0 and {max} mm.",
    "Un cerceau porte déjà ce nom.": "A hoop already has this name.",
    # core/inf.py
    "Fichier .inf trop court.": ".inf file too short.",
    "Fichier tronqué : entrées manquantes.": "Truncated file: missing entries.",
    "Entrée {n} incohérente (longueur {length}) : lecture arrêtée.": "Entry {n} inconsistent (length {length}): reading stopped.",
    "Entrée {n} tronquée : lecture arrêtée.": "Entry {n} truncated: reading stopped.",
    "{n} octet en trop à la fin du fichier.": "{n} extra byte at the end of the file.",
    "{n} octets en trop à la fin du fichier.": "{n} extra bytes at the end of the file.",
    "{n} entrées annoncées, {read} lues.": "{n} entries announced, {read} read.",
    "Aucun fil dans le fichier.": "No thread in the file.",
    "Ligne {n} ignorée (syntaxe).": "Line {n} ignored (syntax).",
    "Ligne {n} ignorée (couleur ou numéro illisible).": "Line {n} ignored (unreadable color or number).",
    "Fichier .inf illisible (format non reconnu).": "Unreadable .inf file (unrecognized format).",
    "Fichier .inf vide.": "Empty .inf file.",
    "Fichier .inf trop volumineux.": ".inf file too large.",
    "Fichier .inf illisible : {reason}": "Unreadable .inf file: {reason}",
    # core/libraries.py
    "Démonstration": "Demo",
    "Le mode démonstration n'a pas de gestion de bibliothèques.": "Demo mode has no library management.",
    "Bibliothèque introuvable.": "Library not found.",
    "Le nom de la bibliothèque est vide.": "The library name is empty.",
    "Une bibliothèque s'appelle déjà « {name} ».": "A library is already named “{name}”.",
    "Cet emplacement est dans le dossier source « {path} ».": "This location is inside the source folder “{path}”.",
    "Cet emplacement contient le dossier source « {path} ».": "This location contains the source folder “{path}”.",
    "Impossible de créer la bibliothèque : {reason}": "Cannot create the library: {reason}",
    "Ce dossier ne contient pas de bibliothèque.": "This folder does not contain a library.",
    "Cette bibliothèque est déjà dans la liste.": "This library is already in the list.",
    "Impossible de retirer la dernière bibliothèque.": "Cannot remove the last library.",
    "Choisissez d'abord une autre bibliothèque : celle-ci est ouverte.": "Choose another library first: this one is open.",
    "La bibliothèque de remplacement doit être différente.": "The replacement library must be different.",
    # core/naming.py
    "Aucun nom libre.": "No free name.",
    "Nom trop long : {max} caractères au plus avant .EXP (format 8.3).": "Name too long: {max} characters at most before .EXP (8.3 format).",
    "Ce nom existe déjà sur la clé.": "This name already exists on the key.",
    "Ce nom est déjà utilisé dans ce lot.": "This name is already used in this batch.",
    # core/nuancier.py
    "Rouges": "Reds", "Roses": "Pinks", "Oranges": "Oranges", "Jaunes": "Yellows", "Verts": "Greens",
    "Bleus": "Blues", "Violets": "Purples", "Bruns": "Browns", "Gris & neutres": "Grays & neutrals",
    "{what} invalide.": "{what} is invalid.",
    "Fichier trop volumineux.": "File too large.",
    "JSON illisible.": "Unreadable JSON.",
    "Format non reconnu (« {name} » attendu).": "Unrecognized format (“{name}” expected).",
    "Version {ver} non prise en charge.": "Version {ver} is not supported.",
    "Liste de couleurs absente ou trop longue (max {max}).": "Color list missing or too long (max {max}).",
    "Marque": "Brand",
    "Couleur {n} invalide.": "Color {n} is invalid.",
    "Couleur {n} : hex illisible.": "Color {n}: unreadable hex.",
    "Code (couleur {n})": "Code (color {n})",
    "Nom (couleur {n})": "Name (color {n})",
    "Écriture impossible : {reason}": "Cannot write: {reason}",
    "Non renseigné": "Not specified",
    "Fibre": "Fiber",
    "Brins": "Strands",
    "Conditionnement": "Packaging",
    # core/orientation.py
    "modèle de reconnaissance indisponible": "recognition model unavailable",
    "motif jugé à l'endroit": "design judged upright",
    "confiance insuffisante : rien n'est tourné": "not confident enough: nothing is rotated",
    "haut du motif détecté ({deg}° horaire)": "top of the design detected ({deg}° clockwise)",
    "rien de net : rien n'est tourné": "nothing clear: nothing is rotated",
    "estimation par libellés (peu fiable)": "estimate from labels (unreliable)",
    "rien à analyser": "nothing to analyze",
    "analyse impossible": "analysis failed",
    # core/palettes.py
    "Fichier .inf incohérent : {detail}": "Inconsistent .inf file: {detail}",
    "partiel": "partial",
    "Fichier .edr invalide.": "Invalid .edr file.",
    "Fichier .col invalide.": "Invalid .col file.",
    "Type de palette non pris en charge.": "Palette type not supported.",
    "Palette illisible : {reason}": "Unreadable palette: {reason}",
    # core/repos/collections.py
    "Le nom ne peut pas être vide.": "The name cannot be empty.",
    "« {name} » existe déjà.": "“{name}” already exists.",
    # core/repos/merges.py
    "Motif conservé introuvable.": "Kept design not found.",
    "Le motif conservé est lui-même fusionné.": "The kept design is itself merged.",
    # core/repos/motifs.py
    "Couleur invalide.": "Invalid color.",
    "Ce bloc de couleur n'existe pas.": "This color block does not exist.",
    # core/repos/tag_families.py et tags.py
    "Cette famille n'existe plus.": "This family no longer exists.",
    "Couleur invalide (attendu : #RRGGBB).": "Invalid color (expected: #RRGGBB).",
    "La famille « {name} » existe déjà.": "The family “{name}” already exists.",
    "Une famille d'origine ne peut pas être supprimée.": "A built-in family cannot be deleted.",
    "Ce tag n'existe plus.": "This tag no longer exists.",
    "Impossible de fusionner un tag avec lui-même.": "Cannot merge a tag with itself.",
    "Impossible de fusionner une famille avec elle-même.": "Cannot merge a family with itself.",
    "Le tag « {name} » existe déjà.": "The tag “{name}” already exists.",
    "Le nom du tag est vide.": "The tag name is empty.",
    "Le nom du tag dépasse {max} caractères.": "The tag name exceeds {max} characters.",
    # core/repositories.py
    "Les mots de passe et jetons ne peuvent pas être enregistrés dans les réglages.":
        "Passwords and tokens cannot be saved in the settings.",
    "Le dossier « {path} » est introuvable.": "The folder “{path}” was not found.",
    "Ce dossier est déjà dans la liste.": "This folder is already in the list.",
    "Ce dossier est déjà inclus dans « {path} ».": "This folder is already included in “{path}”.",
    "Ce dossier contient déjà « {path} » : retirez-le d'abord.": "This folder already contains “{path}”: remove it first.",
    # core/rotate.py
    "Aucun point cousu à tourner.": "No stitches to rotate.",
    "Motif illisible : {reason}": "Unreadable design: {reason}",
    "Motif illisible : format corrompu ou non pris en charge.": "Unreadable design: corrupted or unsupported format.",
    "Motif vide : rien à tourner.": "Empty design: nothing to rotate.",
    "Contrôle de l'EXP tourné : {detail}": "Rotated EXP check: {detail}",
    "Contrôle de l'EXP tourné : {got} points au lieu de {expected} (points perdus ou ajoutés).":
        "Rotated EXP check: {got} stitches instead of {expected} (stitches lost or added).",
    "Contrôle de l'EXP tourné : nombre de blocs de couleur différent.": "Rotated EXP check: different number of color blocks.",
    "Contrôle de l'EXP tourné : dimensions {w} x {h} mm au lieu de {ew} x {eh} mm.":
        "Rotated EXP check: dimensions {w} x {h} mm instead of {ew} x {eh} mm.",
    "Contrôle de l'EXP tourné : bloc {block} : {got} points au lieu de {expected}.":
        "Rotated EXP check: block {block}: {got} stitches instead of {expected}.",
    "Contrôle de l'EXP tourné : point déplacé dans le bloc {block}.": "Rotated EXP check: stitch moved in block {block}.",
    # core/shopping.py
    "oui": "yes",
    # core/shortcuts.py
    "Affichage": "View",
    "Envoi et machine": "Sending and machine",
    "Fichiers et dossiers": "Files and folders",
    "Panneaux": "Panels",
    "Sélection et recherche": "Selection and search",
    "Application": "Application",
    "Ajouter un dossier": "Add Folder",
    "Rescanner les dossiers": "Rescan Folders",
    "Tout réanalyser": "Reanalyze All",
    "Voir la source": "Show Source",
    "Copier sur clé USB": "Copy to USB Key",
    "Enregistrer en PDF": "Save as PDF",
    "Imprimer le catalogue": "Print Catalog",
    "Affichage Dossiers": "Folders View",
    "Affichage Grille": "Grid View",
    "Dossier parent": "Parent Folder",
    "Zoom arrière": "Zoom Out",
    "Zoom avant": "Zoom In",
    "Taille par défaut": "Default Size",
    "Grand aperçu": "Large Preview",
    "Rechercher": "Search",
    "Effacer les filtres": "Clear Filters",
    "Tout sélectionner dans la grille": "Select All in Grid",
    "Ajouter aux favoris": "Add to Favorites",
    "Valider et suivant": "Validate and Next",
    "Passer (À valider)": "Skip (To Validate)",
    "Envoyer vers la machine": "Send to Machine",
    "Panneau gauche": "Left Panel",
    "Panneau droit": "Right Panel",
    "Onglet Propriétés": "Properties Tab",
    "Onglet Favoris": "Favorites Tab",
    "Onglet Activité": "Activity Tab",
    "Onglet Clé USB": "USB Key Tab",
    "Paramètres…": "Settings…",
    "Aide-mémoire des raccourcis": "Shortcuts Cheat Sheet",
    "Quitter": "Quit",
    "Aperçu : tourner à gauche": "Preview: Rotate Left",
    "Aperçu : tourner à droite": "Preview: Rotate Right",
    # core/spool_inf.py
    "Source de motif non reconnue.": "Design source not recognized.",
    "INF impossible : aucun bloc de couleur.": "Cannot create INF: no color block.",
    "INF produit non conforme : {detail}": "Generated INF is not compliant: {detail}",
    "INF produit non conforme : relecture incohérente.": "Generated INF is not compliant: inconsistent re-read.",
    "INF produit non conforme : couleur {i} différente.": "Generated INF is not compliant: color {i} differs.",
    "INF produit non conforme : {field} de l'entrée {i} différent.": "Generated INF is not compliant: {field} of entry {i} differs.",
    # core/spools.py
    "{n} ajoutée": "{n} added",
    "{n} ajoutées": "{n} added",
    "{n} mise à jour": "{n} updated",
    "{n} mises à jour": "{n} updated",
    "{n} ignorée": "{n} skipped",
    "{n} ignorées": "{n} skipped",
    "{n} couleur différente ignorée pour des bobines existantes": "{n} different color ignored for existing spools",
    "{n} couleurs différentes ignorées pour des bobines existantes": "{n} different colors ignored for existing spools",
    "{n} erreur": "{n} error",
    "{n} erreurs": "{n} errors",
    "Couleur invalide (attendu #RRGGBB).": "Invalid color (expected #RRGGBB).",
    "Collection pleine.": "Collection full.",
    "Bobine introuvable.": "Spool not found.",
    "Export impossible : {reason}": "Cannot export: {reason}",
    "Ce fichier n'est pas une liste de couleurs valide (JSON illisible).": "This file is not a valid color list (unreadable JSON).",
    "Ce fichier n'est pas une liste de couleurs valide (JSON trop imbriqué).": "This file is not a valid color list (JSON too deeply nested).",
    "Ce fichier n'est pas une liste de couleurs valide (JSON inexploitable).": "This file is not a valid color list (unusable JSON).",
    "Format « {fmt} » non reconnu (« {name} » attendu).": "Format “{fmt}” not recognized (“{name}” expected).",
    "Version {ver} non prise en charge (version {max} maximum).": "Version {ver} is not supported (version {max} at most).",
    "Ce fichier ne contient pas de liste de bobines.": "This file does not contain a spool list.",
    "Plafond de {max} bobines atteint : {rest}.": "Limit of {max} spools reached: {rest}.",
    "{n} entrée non importée": "{n} entry not imported",
    "{n} entrées non importées": "{n} entries not imported",
    "Entrée {n} ignorée : objet attendu.": "Entry {n} ignored: object expected.",
    "Entrée {n} ignorée : couleur manquante ou illisible.": "Entry {n} ignored: missing or unreadable color.",
    # core/thread_usage.py
    "{label} (bobine la plus proche)": "{label} (closest spool)",
    "Fil peut-être insuffisant sur {who} : ~{need} cm nécessaires, {left} cm restants.":
        "Thread may be insufficient on {who}: ~{need} cm needed, {left} cm left.",
    "Fil peut-être juste sur {who} : ~{need} cm nécessaires, {left} cm restants.":
        "Thread may be tight on {who}: ~{need} cm needed, {left} cm left.",
    "Fil insuffisant sur {who} : ~{need} cm nécessaires, {left} cm restants.":
        "Insufficient thread on {who}: ~{need} cm needed, {left} cm left.",
    "Fil juste sur {who} : ~{need} cm nécessaires, {left} cm restants.":
        "Thread is tight on {who}: ~{need} cm needed, {left} cm left.",
    # core/vision.py
    "Vocabulaire visuel illisible : {reason}": "Unreadable visual vocabulary: {reason}",
    "Vocabulaire visuel incohérent (dimensions).": "Inconsistent visual vocabulary (dimensions).",
    "Modèle de reconnaissance visuelle introuvable.": "Visual recognition model not found.",
    "Modèle de reconnaissance visuelle inutilisable : {reason}": "Visual recognition model unusable: {reason}",
    "Échec de l'inférence : {reason}": "Inference failed: {reason}",
    # core/changelog.py (clés de données, affichées via display_type / display_component)
    "Ajout": "Addition",
    "Mise à jour": "Update",
    "Correction": "Fix",
    "Refactoring": "Refactoring",
    "App": "App",
    "Clé": "Key",
    "Doc": "Docs",
    # core/explore.py
    "Taille d'origine": "Original size",
    "Licence : voir la page":
        "License: see the page",
    "{site} : adresse non autorisée.":
        "{site}: address not allowed.",
    "{site} : redirection vers un hôte non reconnu, téléchargement refusé.":
        "{site}: redirect to an unrecognised host, download refused.",
    "{site} : trop de redirections.":
        "{site}: too many redirects.",
    "{site} : réponse inattendue du serveur (HTTP {status}).":
        "{site}: unexpected server response (HTTP {status}).",
    "{site} : fichier trop volumineux, refusé.":
        "{site}: file too large, refused.",
    "{site} : site injoignable ({error}).":
        "{site}: site unreachable ({error}).",
    "{site} : réponse illisible.":
        "{site}: unreadable response.",
    "Usage personnel (conditions Bunnycup)":
        "Personal use (Bunnycup terms)",
    "Gratuit avec compte (voir la page)":
        "Free with an account (see the page)",
    "{site} : source indisponible ({error}).":
        "{site}: source unavailable ({error}).",
    "{site} : archive corrompue.":
        "{site}: corrupt archive.",
    "{site} : archive trop volumineuse, refusée.":
        "{site}: archive too large, refused.",
    "{site} : aucun fichier de broderie dans cet élément.":
        "{site}: no embroidery file in this item.",
    "Source inconnue.":
        "Unknown source.",
    "Ce motif ne se télécharge que depuis le site : ouvrez sa page.":
        "This design can only be downloaded from the site: open its page.",
    "{site} : aucun fichier de broderie exploitable.":
        "{site}: no usable embroidery file.",
}

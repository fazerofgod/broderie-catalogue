# Seed i18n FR → EN

Paires **vérifiées** par recherche dans `core/locales/` (clé = chaîne française exacte, valeur = anglais de l'app). Les clés proposées (`nav.properties`…) sont des suggestions stables pour `fr.ts` / `en.ts`.
Convention EN de l'app : **Title Case** pour menus, onglets et boutons ; phrase normale pour les messages.

## Navigation et structure
| Clé proposée | FR | EN |
|---|---|---|
| `nav.allDesigns` | Tous les motifs | All Designs |
| `nav.favorites` | Favoris | Favorites |
| `nav.recents` | Récents | Recents |
| `nav.alerts` | Alertes | Alerts |
| `nav.toConvert` | À convertir | To Convert |
| `nav.fixes` | Corrections | Fixes |
| `nav.spools` | Bobines | Spools |
| `nav.folders` | Dossiers | Folders |
| `nav.tags` | Tags | Tags |
| `nav.collections` | Collections | Collections |
| `nav.machine` | Machine | Machine |
| `nav.libraries` | Bibliothèques | Libraries |
| `nav.setupKey` | Configurer ma clé Bernina | Set Up My Bernina Key |
| `nav.wifiRelay` | Relais Wi-Fi USB | USB Wi-Fi Relay |
| `tabs.properties` | Propriétés | Properties |
| `tabs.activity` | Activité | Activity |
| `tabs.key` | Clé USB | USB Key |
| `tabs.favorites` | Favoris | Favorites |

## Grille, filtres, états vides
| Clé proposée | FR | EN |
|---|---|---|
| `filter.search` | Rechercher… | Search… |
| `filter.emptyThumb` | Vignette vide | Empty Thumbnail |
| `tags.none` | Sans tag | No Tag |
| `tags.toReview` | À valider | To Review |
| `tags.confirmAll` | Tout confirmer | Confirm All |
| `common.skip` | Passer | Skip |
| `empty.noCollections` | Aucune collection | No collections |
| `empty.noFavorites` | Aucun favori.\n⌘D ajoute le motif sélectionné. | No favorites.\n⌘D adds the selected design. |
| `empty.noSends` | Aucun envoi dans cette session. | No sends in this session. |
| `empty.noDuplicates` | Aucun doublon trouvé | No duplicates found |
| `similar.none` | Aucun motif ne ressemble à « {title} » | No design looks like “{title}” |
| `empty.nothingToEmbroider` | Rien à broder pour l'instant : ajoutez des motifs depuis le catalogue. | Nothing to embroider yet: add designs from the catalog. |
| `common.cancel` | Annuler | Cancel |
| `common.close` | Fermer | Close |
| `common.save` | Enregistrer | Save |

## Inspecteur et envoi
| Clé proposée | FR | EN |
|---|---|---|
| `inspector.empty` | Sélectionnez un motif pour voir ses propriétés. | Select a design to see its properties. |
| `inspector.file` / `.size` / `.stitches` / `.formats` | Fichier / Taille / Points / Formats | File / Size / Stitches / Formats |
| `inspector.colors` / `.sizes` / `.variants` / `.notes` | Couleurs / Tailles / Variantes / Notes | Colors / Sizes / Variants / Notes |
| `inspector.thread` | Fil | Thread |
| `inspector.addToAll` | Ajouter à tous | Add to All |
| `send.toMachine` | Envoyer vers ma machine | Send to My Machine |
| `send.convertThenSend` | Convertir en EXP puis envoyer ce motif (⌘↩) | Convert to EXP, then send this design (⌘↩) |
| `send.step.hoop` | Cadre et couleurs | Hoop and Colors |
| `send.step.files` | Fichiers | Files |
| `send.step.sending` | Envoi | Sending |
| `send.step.onMachine` | Sur la machine | On the Machine |
| `send.nameOnMachine` | Nom sur la machine | Name on the machine |
| `send.ready` | Prête — {parts} | Ready — {parts} |
| `send.checkingKey` | Vérification de la clé… | Checking the key… |
| `send.blocked` | Envoi bloqué : {reason} | Sending blocked: {reason} |
| `send.inProgress` | Envoi en cours — ne débranchez pas la clé. | Sending — do not unplug the key. |
| `send.interrupted` | Envoi interrompu : {error} | Send interrupted: {error} |
| `send.overwrite` | Fichier déjà sur la clé | File already on the key |
| `send.alreadyRunning` | Envoi indisponible : un envoi est déjà en cours | Sending unavailable: a send is already in progress |
| `activity.toEmbroider` | À broder ({n}) | To Embroider ({n}) |
| `activity.suggestedOrder` | Ordre conseillé | Suggested Order |
| `activity.sendAll` | Tout envoyer… | Send All… |
| `activity.clearAll` | Tout vider | Clear All |
| `activity.recentSends` | Derniers envois | Recent Sends |
| `activity.markEmbroidered` | Marquer comme brodé… | Mark as Embroidered… |
| `send.status.waiting` | En attente | Waiting |
| `send.status.running` | Envoi en cours | Sending |
| `send.status.ok` | Envoyé | Sent |
| `send.status.failed` | Échec | Failed |
| `send.status.cancelled` | Annulé | Cancelled |
| `send.status.unknown` | Résultat incertain | Uncertain result |
| `shopping.title` | Liste de courses | Shopping List |
| `pdf.workshopSheet` | Fiche atelier | Workshop Sheet |
| `classify.next` / `.all` | Valider et suivant / Tout valider | Validate and Next / Validate All |
| `similar.title` / `duplicates.title` | Motifs similaires / Doublons | Similar Designs / Duplicates |
| `color.chart` | Nuancier | Color Chart |

## Clé USB
| Clé proposée | FR | EN |
|---|---|---|
| `key.status.unconfigured` | Non configurée | Not configured |
| `key.status.offline` | Clé injoignable | Key unreachable |
| `key.status.online` | Clé en ligne | Key online |
| `key.status.offlineShort` | Hors ligne | Offline |
| `key.connected` / `key.notConnected` | Connecté / Non connecté | Connected / Not connected |
| `key.retry` | Réessayer | Try Again |
| `key.wake` | Réveiller | Wake Up |
| `key.sleep` | Mettre en veille | Put to Sleep |
| `key.openContents` | Ouvrir le contenu | Open Contents |
| `key.restart` | Redémarrer | Restart |
| `key.erase` | Vider la clé | Erase the Key |
| `key.resetWifi` | Réinitialiser le Wi-Fi | Reset Wi-Fi |
| `key.identify` | Identifier la clé | Identify the Key |
| `key.dropZone` | Glissez ici des fichiers .EXP, .INF ou .BMP | Drop .EXP, .INF or .BMP files here |
| `key.newKey` | Nouvelle clé… | New Key… |
| `key.setupNew` | Configurer une nouvelle clé | Set Up a New Key |
| `key.installSoftware` | Installer le logiciel | Install Software |
| `app.updateAvailable` | Version {version} disponible — Voir | Version {version} available — View |
| `app.simulationMode` | Mode simulation | Simulation Mode |

## Énergie
| Clé proposée | FR | EN |
|---|---|---|
| `energy.preset.reactive` | Réactif | Responsive |
| `energy.preset.balanced` | Équilibré | Balanced |
| `energy.preset.cool` | Fraîcheur max | Max Cool |
| `energy.preset.custom` | Personnalisé | Custom |
| `energy.autoSleep` | Veille automatique après | Auto sleep after |
| `energy.brightness` | Luminosité de l'écran | Screen brightness |
| `energy.dimmed` | Luminosité tamisée | Dimmed brightness |
| `energy.screenMode.auto` | Automatique | Automatic |
| `energy.screenMode.always` | Toujours allumé | Always on |
| `energy.screenMode.off` | Éteint | Off |
| `energy.txPower` | Puissance d'émission | Transmit power |
| `energy.led` | Voyant | Indicator |
| `energy.offlineHint` | Clé injoignable : les réglages seront lus à sa reconnexion. | Key unreachable: the settings will be read when it reconnects. |

## Réglages, apparence, langue
| Clé proposée | FR | EN |
|---|---|---|
| `settings.title` | Réglages | Settings |
| `settings.search` | Rechercher un réglage | Search settings |
| `settings.general` | Général | General |
| `settings.appearance` | Apparence | Appearance |
| `settings.theme` | Thème | Theme |
| `settings.language` | Langue | Language |
| `settings.languageLabel` | Langue de l'interface | Interface language |
| `settings.interface` | Interface | Interface |
| `settings.density` | Densité | Density |
| `settings.textSize` | Taille du texte | Text size |
| `settings.advanced` | Avancé | Advanced |
| `settings.changelog` | Changelog | Changelog |
| `settings.about` | À propos | About |
| `theme.jour` | Atelier de jour | Daylight Studio |
| `theme.nuit` | Atelier feutré | Soft Night Studio |
| `theme.auto` | Système | System |
| `lang.auto` | Automatique (système) | Automatic (system) |
| `settings.backupNow` | Sauvegarder maintenant | Back Up Now |
| `settings.autoBackup` | Sauvegarde automatique | Automatic backup |
| `settings.monitorFolders` | Surveiller les dossiers sources | Monitor source folders |
| `settings.checkUpdates` | Rechercher automatiquement les mises à jour | Check for updates automatically |

## Non traduites (autonymes)
« Français » et « English » : **pas d'entrée** dans `core/locales` ; à afficher tels quels dans les deux langues.

## À confirmer (absentes ou formulation différente dans `core/locales`)
Ne pas citer comme EN officiel ; proposer et faire valider :
- « Convertir en EXP puis envoyer » (forme courte) — seule la forme « …ce motif (⌘↩) » existe.
- « Couleurs approximatives » (forme courte) — existe en phrase longue : « Couleurs approximatives : le fichier ne fournit pas de palette fiable. Double-cliquez une couleur pour la corriger. » → « Approximate colors: the file does not provide a reliable palette. Double-click a color to correct it. »
- « Rien à broder pour l'instant » seul — voir phrase complète ci-dessus.
- « Veille auto » (forme courte), « Identifier » (court ; existe « Identifier la clé »), « Réduire les animations » (libellé exact non trouvé), « Prête pour la machine », « Un envoi est déjà en cours » (seule la variante « Envoi indisponible : … » existe), « Annuler et quitter », « Classement », « Journal de broderie », « Voir contenu » / « Voir le contenu de la clé… » (EN : « Show Key Contents… »), « Surveillance » seul (existe « Surveillance des dossiers » → « Folder Monitoring »), « Stockage » seul, « Dépendances », « Espace libre », « · simulation » (existe « (simulation) »), « Activité · {n} » (badge construit par le code), « Veille », « Énergie », « Étiquettes », « Aucun résultat ».
- Les libellés d'onglets de réglages « Paramètres › Général » du brief correspondent dans l'app à « Réglages » (`Réglages` et `Paramètres` → « Settings »).

## Catalogues complets
- `core/i18n.py` : `tr()` / `trn()`, **la chaîne française est la clé** ; `{n}`, `{name}`… en interpolation ; `trn(n, one, many)` : **FR singulier si n ≤ 1, EN singulier si n == 1**.
- Catalogues EN (dict `EN`, clé FR → valeur EN), agrégés par `core/locales/en.py` :
  `core/locales/en_main.py`, `en_catalogue.py`, `en_key_widgets.py`, `en_send.py`, `en_settings_key.py`, `en_core_a.py`, `en_core_b.py`, `en_ui_root.py`, `en_common.py`, `en_misc.py`, `en_theme.py`.
- **Règle : le français source est la référence.** En cas de doute, la phrase française gagne ; l'anglais s'y aligne (jamais l'inverse).

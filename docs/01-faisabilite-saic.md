# Étude de faisabilité : MG3 Hybrid+ et API SAIC / MG iSMART

Étude menée le 16 décembre 2026 sur le code source de `saic_ismart` 2.0.1 (Dart), de
`saic-python-client-ng` 0.16.2 (Python), de `saic-python-mqtt-gateway`, et sur des retours de
propriétaires de MG3 Hybrid+.

**Depuis, l'application a été essayée sur une vraie MG3 Hybrid+, en décembre 2026 : tout fonctionne.**
Cette étude explique sur quoi elle repose. Les niveaux de preuve ci-dessous sont ceux de l'étude, avant
cet essai. Sur une autre voiture, la commande `mgc saic-probe` (voir la fin de ce document) montre ce
qu'elle transmet, en lecture seule.

Le client Python embarqué est aujourd'hui en version **0.17.0**, relue le 30 décembre 2026. Rien n'y change
dans ce qui est envoyé à MG ou à la voiture.

## Conclusion

Le projet est faisable. Votre voiture fait partie des mieux documentées : `saic_ismart` a été écrit par
un propriétaire de MG3 Hybrid européenne, et un second relevé complet de MG3 Hybrid+ est public.

| Besoin | Verdict | Niveau de preuve |
|---|---|---|
| Carburant (%), autonomie, kilométrage | Oui | Deux relevés réels de MG3 Hybrid |
| Verrouillage (état) | Oui | Deux relevés réels |
| Portes, coffre | Oui | Config `DOOR=1111`, `BOOT=1` |
| Capot | Non | Config `BONNUT=0` : pas de capteur |
| Vitres | Conducteur seulement | Config `WINDOW=1000` (lecture des positions supposée) |
| Température extérieure | Non | Config `EXTEMP=0`, valeur `-128` |
| Température intérieure, pneus, batterie 12 V | Oui | Deux relevés réels |
| Batterie hybride | Non établi | `extendedData1`, sens jamais confirmé |
| Position GPS | Dernière position connue | Relevé réel, pas de temps réel |
| Historique des trajets | Absent de l'API | À reconstruire depuis le kilométrage |
| Consommation | Absente de l'API | À estimer depuis la jauge |
| Verrouiller, déverrouiller | Oui | Propriétaires, dont un MY25.5 |
| Ventilation, sièges chauffants | Oui | Propriétaire MY25.5 |
| Chaud, froid à distance | Oui, à contrôler sur MY25.5 | Voir « Climatisation » |
| Dégivrage avant | Non proposé | Accepté mais sans effet sur MG3 |
| Lunette arrière | Non proposé | Essayé sur votre voiture : ne fonctionne pas |
| Appel lumineux et sonore | Oui | Essayé sur votre voiture |
| Alertes d'anomalie | Oui | Un propriétaire : défaut de capteur de pneus |
| Démarrages | Oui | Reçus de votre voiture, parfois en double |
| Alertes d'alarme, de déplacement | Exposées par l'API | Aucun retour sur MG3 |

## Accès à l'API

Passerelle européenne : `https://gateway-mg-eu.soimt.com/api.app/v1/`.

| Endpoint | Méthode | Usage dans MG Companion |
|---|---|---|
| `/oauth/token` | POST | Connexion |
| `/vehicle/list` | GET | Identité et équipements |
| `/vehicle/status/cache` | GET | Synchronisation régulière, **ne réveille pas la voiture** |
| `/vehicle/status` | GET | Lecture directe, **réveille la voiture** |
| `/vehicle/control` | POST | Commandes |
| `/message/list` | GET | Messages de MG, **ne réveille pas la voiture** |
| `/vehicle/alarmSwitch` | GET, PUT | Types d'alerte activés chez MG |

Les endpoints de charge existent aussi. Ils ne sont pas utilisés : la MG3 n'est pas rechargeable.

### Authentification et session

- OAuth `password`, mot de passe haché en SHA-1 par le client, jeton envoyé dans l'en-tête `blade-auth`.
- Corps chiffrés en AES-128-CBC, requêtes signées en HMAC-SHA-256, avec des clés dérivées de l'horodatage.
- Il n'existe pas de renouvellement : à l'expiration (`expires_in`), il faut se reconnecter.
- **Une seule session par compte.** Se connecter ici déconnecte l'application officielle, et inversement.
- Le VIN n'est jamais envoyé en clair, seulement son empreinte SHA-256.
- L'auteur d'une application tierce signale que l'app officielle ignore les symboles du mot de passe et
  tout ce qui dépasse 16 caractères. En cas de refus, essayez un mot de passe de 16 lettres et chiffres.

### Requêtes asynchrones

Les lectures directes et les commandes passent par un `event-id` : le serveur répond d'abord « en
cours », puis le client redemande jusqu'à la réponse de la voiture. Le client abandonne après 30 s.
Passé ce délai, **on ne sait pas si la commande a été exécutée**. MG Companion relit alors l'état de la
voiture au lieu d'annoncer un échec ou un succès.

### Erreurs

| Code | Sens | Traitement |
|---|---|---|
| 401, 403 | Session perdue | Pause de 15 min, sauf si vous agissez vous-même |
| 403 « time setting » | Horloge du serveur décalée | Expliqué, reprise dès qu'elle est juste |
| 5 | Fonctions à distance restreintes par MG | Échec avec le message de MG |
| 5xx, réponse illisible | Panne de MG | Nouvel essai, identifiants hors de cause |
| 3 | Autre commande en cours (climatisation active, par exemple) | Échec expliqué |
| 4 | Voiture injoignable | « Véhicule indisponible » |
| 6 | Service MG indisponible | Nouvel essai plus tard |
| 8 | Commande refusée (non prise en charge, voiture non verrouillée, quota) | Échec avec le message de MG |

### Fréquence et batterie 12 V

MG ne publie aucune limite. La contrainte réelle est la batterie 12 V : une lecture directe réveille la
voiture. Un propriétaire de MG3 Hybrid+ a reçu des alertes de batterie faible après des lectures
répétées. La passerelle MQTT limite le réveil d'une voiture garée à **une fois par jour** et prévient
qu'une valeur plus basse peut affecter la batterie.

MG Companion suit cette règle : lecture du cache toutes les 15 min, ou 5 min pendant un trajet, sans jamais
réveiller la voiture. Le réveil a lieu une fois par jour, jamais si la batterie 12 V est sous 12,2 V. Sans
réponse, il est retenté deux heures plus tard, deux fois au plus. S'y ajoute au plus un réveil par arrêt,
seulement si la voiture semble restée ouverte : il évite une fausse alerte. Deux actualisations manuelles sont espacées d'au moins 2 min.

## Particularités de la MG3 Hybrid+

La série renvoyée par l'API est `ZP22` (`ZP22 EU` en Europe). Les clients communautaires s'en servent
pour reconnaître une voiture non rechargeable.

### Valeurs brutes

| Champ | Conversion | Remarque |
|---|---|---|
| `mileage`, `fuelRange`, `currentJourneyDistance` | ÷ 10 → km | |
| `batteryVoltage` | ÷ 10 → V | |
| Pneus | × 0,04 → bar | Réglable : `TYRE_BAR_PER_UNIT` |
| Latitude, longitude | ÷ 1 000 000 | |
| Toute valeur à `-128` | Absente | Valeur sentinelle |
| `sunroofStatus = 1` | Ignorée | La MG3 n'a pas de toit ouvrant |

Pour les pneus, les sources divergent. La passerelle MQTT, l'intégration Home Assistant et le client
Java utilisent 0,04 bar par unité. L'auteur de `saic_ismart` retient PSI × 2 (0,0345), en supposant une
pression recommandée de 2,3 bar, alors qu'un propriétaire lit 2,5 bar sur l'étiquette de sa MG3 Hybrid+.
MG Companion retient **0,04**. Comparez une fois avec le tableau de bord : si l'application affiche
environ 15 % de plus, mettez `TYRE_BAR_PER_UNIT=0.0345` dans `.env`.

### Batterie hybride

`extendedData1` vaut 77, 69 et 65 sur trois relevés de MG3 Hybrid. Sur l'un d'eux la jauge de carburant
était à 45 %, ce n'est donc pas le carburant. La passerelle MQTT l'interprète comme un niveau de
batterie, mais personne ne l'a confirmé sur MG3. La valeur est donc **masquée par défaut**, activable
dans les paramètres et présentée comme non vérifiée.

### Climatisation

Un propriétaire de MG3 a testé chaque commande debout à côté de sa voiture
([ticket 258](https://github.com/townsmcp/mg-saic-ha/issues/258)) :

- la commande simple, ventilation 2 et température, fait souffler la climatisation ;
- la commande complète, avec le marche/arrêt du compresseur, est acceptée mais ignorée ;
- le dégivrage avant est accepté mais sans effet. MG Companion ne le propose donc pas sur MG3.

MG Companion envoie la commande simple. « Froid » demande 16 °C, « Chaud » 30 °C.

**Quota.** MG n'accepte qu'environ trois commandes de climatisation à distance, puis les refuse jusqu'au
prochain démarrage de la voiture.

**MY25.5.** Deux propriétaires en logiciel 25.5 rapportent que « chaud » et « froid », lancés depuis
l'application officielle, allument le voyant sans souffler, et que lancer d'abord la ventilation seule
règle le problème. **Réglages > Ventiler avant de chauffer ou refroidir** applique cette séquence. Elle est
désactivée par défaut, car elle consomme deux commandes du quota.

Le statut « confirmé » signifie que **la voiture déclare la climatisation active**. Il ne prouve pas
qu'elle souffle. Tant qu'elle tourne, les autres commandes peuvent être refusées (code 3).

**Le moteur peut démarrer.** C'est constaté en chauffage sur le MG ZS Hybrid+, qui partage le même système
hybride. L'application avertit donc de ne jamais lancer la climatisation dans un local fermé.

### Chauffage programmé

MG ne propose pas de programmation de la climatisation sur la MG3. **C'est votre serveur qui envoie la
commande « Chaud » à l'heure choisie**, exactement comme si vous la lanciez depuis l'application. Il en
découle :

- **la confirmation se donne à l'activation.** Le moteur peut démarrer : n'activez jamais une
  programmation pour une voiture garée dans un local fermé ;
- **chaque chauffage compte dans le quota** d'environ trois commandes de climatisation à distance. Si MG
  le refuse, la notification reprend son motif ;
- un chauffage part au plus une fois par jour et par programmation, même si le serveur redémarre. Si le
  serveur était arrêté à l'heure prévue, il ne part pas plus de 10 minutes en retard ;
- il ne part pas si la voiture roule.

**Seulement s'il fait froid.** La MG3 ne mesure pas la température extérieure (`EXTEMP=0`). La prévision
vient d'[Open-Meteo](https://open-meteo.com/), un service gratuit et sans compte, pour l'heure prévue, à la
dernière position connue de la voiture arrondie au centième de degré, soit environ 1 km. Si la prévision
ne peut pas être lue, le chauffage ne part pas et vous êtes prévenu. Un matin plus doux que le seuil reste
dans l'historique, sans notification. `WEATHER_URL` permet d'utiliser un autre serveur compatible.

### Sièges chauffants

Les deux sièges partent dans **la même requête**, avec 3 pour « allumé » et 0 pour « éteint ». La voiture
répond ensuite 1 ou 0. C'est ce qu'envoie l'application officielle sur le MG ZS Hybrid+, qui partage le
système hybride et la même configuration `HeatedSeat=2`
([ticket 441](https://github.com/townsmcp/mg-saic-ha/issues/441)).

Envoyer un siège par requête, comme le demande une MG4 électrique, ne convient pas : constaté sur une vraie
MG3 Hybrid+, un seul siège restait allumé.

### Alertes et démarrages

MG dépose ses messages dans une boîte liée au compte. MG Companion la lit chaque minute, sans marquer
les messages comme lus ni les supprimer : ils restent visibles dans l'application officielle.

- Le type `323` signale un démarrage. Les autres codes ne sont pas documentés : tout autre message est
  présenté comme une alerte, avec le titre de MG, en anglais. Rien n'est ignoré en silence.
- MG n'envoie que les alertes activées sur le compte : anomalie (0), déplacement (1), zone (2),
  démarrage (3). **Réglages > Activer chez MG** active les trois utiles, sans toucher aux autres.
- L'heure des messages est en heure d'Europe centrale, sans indication de fuseau. La passerelle MQTT
  [fait de même](https://github.com/SAIC-iSmart-API/saic-python-mqtt-gateway/commit/d06430d1) depuis
  décembre 2026.
- D'après les auteurs du client, MG ne commence à envoyer certains messages que lorsqu'une alerte passe
  d'éteinte à allumée ([PR 85](https://github.com/SAIC-iSmart-API/saic-python-client-ng/pull/85)). Si une
  alerte activée n'arrive jamais, décochez-la puis recochez-la dans l'application officielle.

**Sur MG3.** Votre voiture envoie bien les démarrages, constaté en décembre 2026. Aucun témoignage n'a été
trouvé sur une alarme antivol. Le plus sûr est de comparer avec ce que l'application officielle vous envoie.

**Limites.** Le délai est d'environ une minute, en plus de celui de MG. Quand l'application officielle
reprend la session, les alertes attendent jusqu'à 15 minutes : elles arrivent ensuite, avec leur heure.
Ce service ne remplace ni une alarme ni un traceur.

## Choix d'intégration

| Option | Pour | Contre |
|---|---|---|
| Réécrire le protocole en Python | Contrôle total | Refaire un travail déjà fait, à maintenir seul |
| Microservice Dart avec `saic_ismart` | Testé sur MG3 | Second langage et second service, pas de lecture du cache |
| **Client Python `saic-ismart-client-ng`** | Source dont `saic_ismart` est le portage, maintenu, licence MIT, lit le cache | Traite surtout des voitures électriques |

Choix : **le client Python**. `saic_ismart` documente lui-même qu'il en est le portage. Le client Python
est aujourd'hui plus avancé, et `/vehicle/status/cache`, absent de la version Dart, est ce qui permet de
suivre la voiture sans la réveiller. Les connaissances propres à la MG3 viennent de la documentation de
`saic_ismart` et sont isolées dans `backend/mgc/providers/saic/mapper.py`.

## Vérifier sur votre voiture

```powershell
docker compose exec app mgc saic-probe
```

La commande se connecte, lit la liste des véhicules et l'état en cache, puis affiche les valeurs brutes
sans VIN, position ni jeton. Elle n'envoie aucune commande. Avec `--live`, elle fait aussi une lecture
directe, qui réveille la voiture.

## Sources

- [saic_ismart](https://github.com/tanguymossion/saic_ismart) et sa référence technique
- [saic-python-client-ng](https://github.com/SAIC-iSmart-API/saic-python-client-ng)
- [saic-python-mqtt-gateway](https://github.com/SAIC-iSmart-API/saic-python-mqtt-gateway), PR [262](https://github.com/SAIC-iSmart-API/saic-python-mqtt-gateway/pull/262) et [549](https://github.com/SAIC-iSmart-API/saic-python-mqtt-gateway/pull/549)
- [Climatisation sur MG3 25.5, mgevs.com](https://mgevs.com/threads/mg3-hybrid-25-5-ac-heating-not-working-in-mg-ismart-app.27354/)
- [iSMART sur MG3 Hybrid+, mgevs.com](https://mgevs.com/threads/mg-ismart-app-on-mg3-hybrid.19138/)
- [Intégration MG/SAIC, Home Assistant](https://community.home-assistant.io/t/mg-saic-custom-integration/754590) (relevé complet d'une MG3 Hybrid+)
- [App MG iSMART pour Homey](https://community.homey.app/t/app-pro-mg-ismart-battery-range-charging-and-climate-of-your-mg-in-homey/160703)

Projet personnel, sans lien avec SAIC Motor ni MG. Une API non officielle peut changer ou fermer sans
préavis.

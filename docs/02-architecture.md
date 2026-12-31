# Architecture

```
 iPhone / navigateur          Votre serveur
┌────────────────────┐        ┌─────────────────────────────────────────────────┐
│ PWA React          │ HTTPS  │ votre reverse proxy                             │
│ service worker     │───────▶│      │ HTTP                                     │
└────────────────────┘        │      ▼                                          │
                              │ app : FastAPI, un seul processus                │
                              │   interface · auth · commandes · synchronisation│
                              │      │                    │                     │
                              │      ▼                    ▼                     │
                              │ VehicleProvider      db : PostgreSQL            │
                              │   ├─ Demo            mgc_demo ou mgc_live       │
                              │   └─ SAIC ─────────────────────────────────────────▶ passerelle MG
                              └─────────────────────────────────────────────────┘
```

Le navigateur ne parle jamais à MG. Il ne connaît que l'API de votre serveur.

## Découpage du backend

| Module | Rôle |
|---|---|
| `mgc/core` | Configuration, base, chiffrement, erreurs, journaux, limitation de débit, service de l'interface |
| `mgc/auth` | Utilisateur, sessions, protection CSRF |
| `mgc/vehicle` | Modèle métier du véhicule, synchronisation, état consolidé |
| `mgc/providers` | Contrat `VehicleProvider`, `DemoVehicleProvider`, `SaicVehicleProvider` |
| `mgc/commands` | Cycle de vie et vérification des commandes |
| `mgc/history` | Détection des trajets et des pleins, statistiques, journal |
| `mgc/notifications` | Événements, préférences, Web Push |
| `mgc/settings` | Compte MG chiffré, préférences |
| `mgc/schedules` | Chauffage programmé et prévision météo |
| `mgc/shortcuts` | Clés et réponses des raccourcis Siri |

Les services dépendent du contrat `VehicleProvider`, jamais d'un fournisseur précis.

## Décisions

### Un seul processus pour l'API

MG n'accepte qu'une session par compte. Le client SAIC vit donc dans un unique processus, et un verrou
`asyncio` sérialise ses appels. Un verrou consultatif PostgreSQL empêche une seconde instance de démarrer
sur la même base. Pour un utilisateur, un processus suffit largement.

### Un conteneur, sans serveur web intégré

L'application sert elle-même l'interface compilée et pose les en-têtes de sécurité. Le TLS revient au
reverse proxy du serveur. Pour un utilisateur, un Nginx ou un Caddy de plus n'apporterait rien.

### Interrogation plutôt que WebSocket

L'API MG ne pousse rien. Le client interroge l'API toutes les 60 s, et chaque seconde pendant une
commande ou une synchronisation. Un WebSocket n'apporterait pas de données plus fraîches, et iOS le coupe dès que
la PWA passe en arrière-plan.

### Isolation du mode DEMO

- `APP_MODE` est lu au démarrage et ne change pas ensuite.
- En DEMO, le module SAIC n'est pas importé et ses routes n'existent pas.
- Chaque mode a sa base (`mgc_demo`, `mgc_live`). La base mémorise son mode, et l'application refuse de
  démarrer sur celle de l'autre.
- L'interface affiche en permanence que les données sont fictives.

### Cycle de vie d'une commande

```
queued ─▶ sent ─▶ processing ─┬─▶ confirmed    l'état relu correspond à la demande
                              ├─▶ received     la voiture a répondu, effet non mesurable (appel lumineux)
                              ├─▶ unconfirmed  délai dépassé, ou état inchangé
                              └─▶ failed       refus explicite
```

- Aucune commande n'est rejouée après un délai dépassé, car elle a pu être exécutée.
- Un jeton expiré est le seul cas de renvoi, et seulement si MG n'avait pas encore accepté la commande.
- Si la réponse du serveur se perd en route, l'interface cherche la commande par sa clé. Elle ne la renvoie pas.
- Un état antérieur à la commande ne la confirme jamais.
- Une clé d'idempotence évite les doubles envois quand le réseau mobile coupe.
- Au redémarrage, une commande restée en cours devient `unconfirmed`.

### État consolidé

La lecture du cache est partielle : elle ne contient pas les portes. Chaque champ garde donc sa propre
date d'observation, et une lecture partielle n'efface jamais une valeur connue. L'interface date les
portes séparément.

Après une lecture directe, le cache de MG reprend parfois sa date avec l'état d'avant. À la même seconde,
la lecture directe l'emporte donc, et le cache ne donne que les champs qui lui manquaient. Dès une seconde
d'écart, le relevé le plus récent gagne : MG répète le même pendant des heures, et un vrai changement
écarté une fois le resterait.

Quand la voiture ne capte pas le GPS à l'arrivée, le cache recopie l'ancienne position, au millionième de
degré près : c'était le cas de 20 arrivées sur 70 en décembre 2026. Une position du cache déjà vue garde
donc la date de sa première observation. Si le compteur a avancé depuis, la page Localisation la dit **non
confirmée**, et non fausse : après un aller-retour, elle peut être juste. Une nouvelle position, ou une
lecture directe qui capte le GPS, lève le doute. Le relevé est gardé tel que reçu, pour être reconnu s'il
revient.

L'autonomie a le même défaut : MG tarde parfois à la recalculer, et donne à l'arrivée celle du départ. Si
elle n'a pas changé après 5 km, l'accueil et Siri disent « d'autonomie avant le dernier trajet ». Elle n'est
pas corrigée d'après la distance : le résultat serait parfois plus faux que la valeur de MG.

Un kilométrage qui recule, ou saute plus vite qu'une voiture ne roule, dénonce un relevé faux. Il est
écarté en entier, car la jauge, les pneus et le verrouillage y sont faux aussi : il ne change pas
l'affichage, ne déclenche aucune alerte et ne confirme aucune commande. Les huit relevés faux de
décembre 2026 valaient 64 ou 128 fois le vrai kilométrage : MG décale le message, souvent au démarrage.

Quand ce kilométrage se décode exactement et donne une valeur plausible, le relevé est gardé, marqué
`discarded`. Seuls sa date et son compteur servent, et seulement à borner un trajet : au kilométrage du
départ, la voiture n'était pas encore partie ; à celui de l'arrivée, elle était déjà arrivée. Une borne qui
donnerait plus de 150 km/h de moyenne est ignorée.

Si trois relevés écartés, impossibles à décoder, concordent à une heure d'intervalle au moins, c'est la
référence qui était fausse : le dernier la remplace. Relire le même relevé ne compte pas. Pendant deux
jours, un seul relevé conforme à l'ancienne référence suffit à y revenir. Les relevés faux acceptés
entre-temps restent en base, marqués `discarded` et ignorés partout ; les trajets et les pleins qui en
venaient sont supprimés.

### Lecture directe quotidienne

Le cache ne donne ni les portes ni la batterie 12 V. Une lecture directe a donc lieu toutes les
`SAIC_WAKE_HOURS`. Sans réponse, elle est retentée deux fois, à deux heures d'écart, puis le rythme normal
reprend : un essai raté laissait sinon deux jours sans lecture. Un essai arrêté par l'application officielle
ne compte pas, car la voiture n'a pas été appelée : il a lieu après la pause.

### Voiture restée déverrouillée

Pendant un trajet, le cache de MG répète souvent le relevé capté au démarrage : moteur allumé, voiture
déverrouillée. L'affichage oublie « moteur allumé » après 20 minutes, mais pas la surveillance : tant que
MG n'a pas transmis l'arrêt, la voiture est tenue pour en route. Un verrouillage observé avant le dernier
démarrage signalé ne compte pas non plus. Le délai de l'alerte court depuis le relevé, moteur éteint, qui
montre la voiture ouverte. Si MG ne transmet rien après l'arrêt, l'alerte attend le relevé suivant.

Le cache garde aussi l'état de l'arrivée, d'avant le verrouillage à la clé : du 19 au 26 décembre 2026, les
six voitures « ouvertes » vérifiées ensuite étaient fermées. Le délai écoulé, une lecture directe demande donc
son état à la voiture :

- fermée : pas d'alerte, et l'affichage est corrigé ;
- toujours ouverte : alerte, avec l'heure de cette lecture ;
- sans réponse, MG en panne ou relevé faux : alerte prudente, avec l'heure du dernier contact ;
- session prise par l'application officielle : rien, nouvel essai après la pause.

La voiture n'est ainsi réveillée qu'une fois par arrêt, même si elle n'a pas répondu ou si un nouveau relevé
la montre ouverte ensuite. Une lecture directe de moins de 15 minutes (`UNLOCKED_ALERT_MINUTES`) suffit et
n'est pas refaite. Sans réveil automatique (`SAIC_WAKE_HOURS=0`) ou sous 12,2 V, l'alerte prudente part
sans vérification.

Le cache est lu toutes les 5 minutes pendant le trajet, et jusqu'à 4 heures après le relevé du départ.
Ces lectures ne réveillent pas la voiture.

### Messages de MG

Une tâche séparée lit la boîte de messages. Chaque message est enregistré une fois, reconnu par son
identifiant. À la première lecture, les anciens rejoignent l'historique sans être notifiés. Ensuite,
une alerte est notifiée même reçue en retard, un démarrage seulement s'il a moins de 30 minutes.

Un démarrage avance la prochaine synchronisation et date le départ du trajet. MG en envoie parfois
plusieurs messages, d'identifiants différents : à 5 secondes ou moins d'un démarrage déjà connu, un autre
est ignoré. Cette règle ne vaut pas pour les alarmes.

### Trajets et consommation

L'API ne fournit ni trajets ni consommation. Tout est **dérivé** de relevés réels :

- un trajet est une hausse du kilométrage entre deux relevés ; ses horaires sont approximatifs, et l'écart
  possible est enregistré. MG capte un relevé au démarrage et le répète pendant la route : le départ est
  la date de ce relevé, pas celle de sa dernière lecture ;
- si aucun démarrage n'est signalé et que le relevé précédent ne montre pas le moteur allumé, le départ est
  **inconnu** (`start_unknown`), et affiché comme tel. Il l'est aussi quand la vitesse moyenne dépasserait
  150 km/h, sauf si un démarrage signalé plus tôt l'explique ;
- un redémarrage signalé sépare deux trajets, même si le moteur n'a jamais été vu éteint. Le relevé capté à
  ce moment termine le premier : il donne le kilométrage de l'arrêt. Sans lui, ce kilométrage est inconnu
  et les deux trajets restent comptés ensemble ;
- un plein est une hausse de la jauge d'au moins 5 points depuis le dernier niveau connu. Ses litres sont
  cette hausse, plus le carburant brûlé depuis ce niveau : la distance parcourue, à la consommation moyenne
  des 30 derniers jours. Sans moyenne assez sûre, seule la hausse est donnée, avec « au moins » ;
- la consommation vient de la baisse de la jauge, au pas de 1 % (0,36 L pour 36 L). L'incertitude est
  calculée et affichée. Sous 3 points d'écart, aucune valeur n'est donnée. Pour un trajet, il n'y en a
  pas non plus si l'incertitude dépasse 1,5 L/100 km (moins de 24 km environ) : un cran de jauge y
  pèserait plus que le trajet lui-même.

L'historique commence à la première synchronisation. Rien n'est reconstitué avant.

## Sécurité

| Risque | Mesure |
|---|---|
| Vol des identifiants MG | AES-256-GCM, clé hors de la base, jamais renvoyés au navigateur |
| Vol de session | Jeton aléatoire de 256 bits, seul son SHA-256 est stocké, cookie `__Host-`, `HttpOnly`, `Secure`, `SameSite=Strict` |
| CSRF | `SameSite=Strict`, contrôle de `Origin` et en-tête dédié obligatoire. Seules exceptions, les routes `/api/shortcuts/` : elles ignorent le cookie et exigent la clé dans l'en-tête `Authorization`, qu'un autre site ne peut pas ajouter |
| Force brute | Argon2id, limitation par réseau et par compte, refus annoncé après 3 à 5 s, Cloudflare Turnstile en option |
| Téléphone perdu | Appareil déconnecté depuis Réglages, notifications coupées avec lui, mot de passe en option pour déverrouiller |
| Commande non voulue | Session obligatoire, confirmation exigée aussi côté serveur, limitation de débit |
| Clé de raccourci volée | Actions limitées à celles confiées, déverrouillage décoché par défaut et refusé si le mot de passe le protège, empreinte seule en base, retrait dans Réglages et à chaque changement de mot de passe |
| Fuite dans les journaux | Journaux du client SAIC coupés, filtre de masquage global |
| Injection de script | CSP stricte. Deux scripts tiers, de Cloudflare : la mesure d'audience sur toutes les pages, et Turnstile, s'il est activé, sur la page de connexion |
| Requêtes vers des hôtes arbitraires | Abonnements push limités aux services d'Apple, Google, Mozilla et Microsoft |

Les jetons MG restent en mémoire. Un redémarrage entraîne une reconnexion.

Le délai avant un refus est imposé par le serveur, que l'adresse existe ou non. L'essai est compté avant
l'attente : lancer plusieurs demandes à la fois n'en donne pas davantage.

Turnstile est vérifié par le serveur avant le compteur d'essais du compte : sans jeton valide, un robot
ne peut ni deviner le mot de passe, ni bloquer votre connexion en multipliant les échecs. Si Cloudflare ne
répond pas, les nouvelles connexions sont refusées ; les sessions ouvertes continuent.

## Ce que voient les tiers

| Service | Quand | Ce qu'il apprend |
|---|---|---|
| MG | En permanence | Tout ce que la voiture lui envoie déjà, plus vos commandes |
| OpenFreeMap | À l'ouverture de la carte | L'adresse IP de l'appareil, celle de votre site, et le quartier affiché |
| Apple Plans | Si vous touchez « Y aller à pied » | La position exacte |
| Open-Meteo | À chaque chauffage programmé « seulement s'il fait froid » | L'adresse IP de votre serveur, la position de la voiture arrondie à environ 1 km, et l'heure du chauffage |
| Apple, Google, Mozilla, Microsoft | À chaque notification | L'heure et votre contact `VAPID_SUBJECT`. Le contenu est chiffré |
| Cloudflare Turnstile | Sur la page de connexion, s'il est activé | L'adresse IP et le navigateur |
| Cloudflare Web Analytics | À chaque page ouverte | L'adresse IP, le navigateur, la page visitée et son temps de chargement |

## Risques acceptés

- L'API n'est pas officielle et peut changer du jour au lendemain.
- La carte charge ses fonds chez OpenFreeMap, qui voit donc la zone affichée. `MAP_STYLE_URL` permet
  d'utiliser votre propre serveur de tuiles.
- Perdre `MASTER_KEY` oblige à ressaisir les identifiants MG.

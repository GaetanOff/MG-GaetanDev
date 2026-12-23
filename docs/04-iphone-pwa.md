# Sur iPhone

## Installer

1. Ouvrez l'adresse de votre serveur dans **Safari**, en https avec un certificat valide.
2. Touchez **Partager**, puis **Sur l'écran d'accueil**.
3. Ouvrez l'application depuis sa nouvelle icône, et connectez-vous.

L'application installée a son propre stockage : il faut s'y connecter même si vous l'étiez dans Safari.

## Notifications

Elles demandent, dans cet ordre :

1. les clés `VAPID_*` dans `.env`, générées par `mgc gen-keys` ;
2. iOS 16.4 ou plus récent ;
3. l'application **installée sur l'écran d'accueil** et ouverte depuis son icône ;
4. **Réglages > Activer sur cet appareil**, puis l'autorisation d'iOS.

Le bouton **Envoyer un test** vérifie toute la chaîne.

La **pastille de l'icône** compte les notifications non lues. Chaque notification la met à jour, même
application fermée, et elle disparaît quand vous les lisez dans l'application. Comme les notifications,
elle demande l'application installée et autorisée.

### Limites de Safari

- Aucune notification n'est possible depuis un onglet Safari.
- iOS ne demande l'autorisation qu'une fois. Après un refus, il faut passer par Réglages > Notifications,
  ou réinstaller l'application.
- Supprimer l'icône annule l'abonnement. Il est effacé du serveur au premier envoi refusé.
- iOS peut retarder les notifications, notamment en économie d'énergie ou en mode Concentration.
- Il n'y a ni widget, ni bouton dans la notification, ni exécution en arrière-plan. C'est le serveur qui
  surveille la voiture, pas le téléphone.

## Siri et Raccourcis

« Dis Siri, verrouille la voiture », « Combien d'essence ? », « Où est garée ma voiture ? » : l'app
**Raccourcis** d'iOS appelle votre serveur avec une clé. Disponible avec votre voiture, pas en démo.

### Créer la clé

**Réglages > Votre compte > Siri et Raccourcis > Créer une clé.** Choisissez les actions confiées à la
clé et confirmez avec votre mot de passe. La clé et les adresses s'affichent **une seule fois** : gardez
cette fenêtre ouverte pendant que vous créez les raccourcis.

| Action | Méthode | Adresse, après `https://votre-serveur/api/shortcuts/` | Dernière action du raccourci |
|---|---|---|---|
| État : verrouillage, carburant, autonomie | GET | `status` | Énoncer le texte |
| Position | GET | `location` | Ouvrir les URL |
| Verrouiller | POST | `commands/lock` | Énoncer le texte |
| Chauffer, refroidir, ventiler | POST | `commands/heat`, `commands/cool`, `commands/fan` | Énoncer le texte |
| Arrêter la climatisation | POST | `commands/climate-stop` | Énoncer le texte |
| Feux, feux et klaxon | POST | `commands/lights`, `commands/horn` | Énoncer le texte |
| Déverrouiller | POST | `commands/unlock` | Énoncer le texte |

### Créer un raccourci

1. Dans **Raccourcis**, touchez **+**.
2. Ajoutez l'action **Obtenir le contenu de l'URL** et collez l'adresse.
3. Touchez la flèche de l'action. Choisissez la **Méthode**, puis dans **En-têtes**, ajoutez la clé
   `Authorization` avec la valeur copiée, qui commence par `Bearer mgc_`.
4. Ajoutez l'action indiquée dans la dernière colonne du tableau.
5. Nommez le raccourci avec la phrase à dire à Siri, par exemple « Verrouille la voiture ».

Une commande attend la réponse de la voiture, jusqu'à 40 secondes. Siri ne dit « c'est fait » que si la
voiture l'a confirmé, comme l'application.

### Sécurité

- Une clé ne fait que ce qu'on lui a confié. Le déverrouillage n'est pas coché par défaut, et il est
  refusé à toutes les clés si **Mot de passe pour déverrouiller** est activé.
- Le serveur ne garde que l'empreinte de la clé. Elle se retire dans **Réglages**, et **changer de mot
  de passe retire toutes les clés**.
- La clé est rangée dans le raccourci : quiconque peut lancer le raccourci sur votre iPhone, y compris
  par Siri, peut faire ce que la clé permet. Ne confiez le déverrouillage qu'en connaissance de cause.

## Hors ligne

L'interface s'ouvre sans réseau, mais **les données de la voiture ne sont jamais mises en cache**. Un
état de verrouillage ou une position périmés, affichés sans avertissement, seraient trompeurs. Sans
réseau, l'application le dit et propose de réessayer.

## Vérifié, et à vérifier

Testé automatiquement avec WebKit, le moteur de Safari, au format iPhone 15 Pro et iPhone SE :
affichage, commandes, accessibilité. Les marges de l'encoche ont été simulées.

Non testé sur un véritable iPhone : l'installation, la réception des notifications et le comportement
au retour d'arrière-plan.

### Barre de navigation décalée

iOS place parfois mal les éléments fixes d'une application installée, après la fermeture du clavier
([WebKit 297779](https://bugs.webkit.org/show_bug.cgi?id=297779)) ou au retour dans l'application
([WebKit 313800](https://bugs.webkit.org/show_bug.cgi?id=313800)). `frontend/src/lib/viewport.ts` recale
la barre, l'en-tête et les feuilles. La correction est testée en simulant ces décalages, pas sur un
véritable iPhone. Si la barre reste mal placée, fermer puis rouvrir l'application la remet en général en place.

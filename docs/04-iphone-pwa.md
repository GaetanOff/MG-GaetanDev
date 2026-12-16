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

### Limites de Safari

- Aucune notification n'est possible depuis un onglet Safari.
- iOS ne demande l'autorisation qu'une fois. Après un refus, il faut passer par Réglages > Notifications,
  ou réinstaller l'application.
- Supprimer l'icône annule l'abonnement. Il est effacé du serveur au premier envoi refusé.
- iOS peut retarder les notifications, notamment en économie d'énergie ou en mode Concentration.
- Il n'y a ni widget, ni bouton dans la notification, ni exécution en arrière-plan. C'est le serveur qui
  surveille la voiture, pas le téléphone.

## Hors ligne

L'interface s'ouvre sans réseau, mais **les données de la voiture ne sont jamais mises en cache**. Un
état de verrouillage ou une position périmés, affichés sans avertissement, seraient trompeurs. Sans
réseau, l'application le dit et propose de réessayer.

## Vérifié, et à vérifier

Testé automatiquement avec WebKit, le moteur de Safari, au format iPhone 15 Pro et iPhone SE :
affichage, commandes, accessibilité. Les marges de l'encoche ont été simulées.

Non testé sur un véritable iPhone : l'installation, la réception des notifications et le comportement
au retour d'arrière-plan.

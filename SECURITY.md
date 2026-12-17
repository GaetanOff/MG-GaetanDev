# Sécurité

Cette application déverrouille une voiture. Si vous trouvez une faille, **ne l'écrivez pas dans un ticket
public** : signalez-la en privé, depuis l'onglet
[Security](https://github.com/GaetanOff/MG-GaetanDev/security/advisories/new) de ce dépôt.

Seule la dernière version de la branche `main` est suivie.

## Ce qui est contrôlé

À chaque changement, puis chaque semaine : bibliothèques, image Docker et workflows, par
[`.github/workflows/securite.yml`](.github/workflows/securite.yml), et le code, par l'analyse CodeQL de
GitHub.

Une faille sans correctif publié, et sans effet sur l'application, est listée dans
[`.grype.yaml`](.grype.yaml) avec sa raison. Chaque exception ne vise qu'une version précise : elle
tombe d'elle-même quand l'image change.

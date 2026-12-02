# CRM SOLA (nouvelle version, Django)

Cette nouvelle appli remplace petit à petit l'appli Streamlit (`app.py`, à la racine du dépôt).
Les deux vivent côte à côte : **l'ancienne appli continue de tourner** sur Scalingo tant que la
nouvelle n'est pas validée.

## Ce qu'il y a dedans (lot 1)

| Écran | Ce qu'on y fait |
|---|---|
| Tableau de bord | Ma journée (échéances < 10 j, avis prioritaires, documents, relances) et Pilotage (objectif 4/mois, résultats, période au calendrier) |
| Clients | Liste, fiche « Où en est ce client », coffre de documents avec alertes, brouillon de mail de relance |
| Marchés publics › Veille | Avis (saisis à la main pour l'instant), rapprochement par mots-clés, règle prioritaire, « Retenir → créer le dossier » |
| Marchés publics › Dossiers | Liste des dossiers à travailler ; un dossier ouvert = Analyser → Rédiger → Déposer, avec pastilles et check-list créée au « Go » |
| Marchés publics › Suivi | Tous les dossiers et leurs 10 étapes, journal, pièces rangées, import d'un dossier déjà déposé (ZIP), compte rendu client |

**Règle clé : le Suivi fait foi.** Un dossier Déposé, Gagné ou Perdu a toutes ses pastilles au vert
et n'apparaît plus dans « Dossiers ». Le calcul est dans `marches/regles.py` (testé).

## Organisation du code

```
crm/
  sola/        réglages (settings.py) et adresses (urls.py)
  noyau/       comptes, pôles, tableau de bord, chiffrement
  clients/     clients et coffre de documents
  marches/     veille, dossiers, suivi
    regles.py    toutes les règles métier (statuts, pastilles, priorité…)
    services.py  toutes les actions qui modifient les données
    tests/       tests automatiques
  templates/   les pages (HTML)
  static/      style (app.css) et HTMX
```

## Variables d'environnement (Scalingo)

| Variable | Rôle |
|---|---|
| `PROJECT_DIR=crm` | indique à Scalingo que l'appli est dans le dossier `crm/` |
| `SECRET_KEY` | clé interne de Django (longue chaîne aléatoire) |
| `CLE_CHIFFREMENT` | clé qui chiffre notes, contacts et journal. **La perdre = ces textes deviennent illisibles.** |
| `ADMIN_IDENTIFIANT`, `ADMIN_PASSWORD` | ton compte, créé au premier déploiement |
| `ALLOWED_HOSTS` | adresse de l'appli, ex. `sola-crm.osc-fr1.scalingo.io` |
| `DATABASE_URL` / `SCALINGO_POSTGRESQL_URL` | fournie par l'addon PostgreSQL |
| `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | stockage des fichiers en France (sinon disque local, qui s'efface au redémarrage sur Scalingo) |

Aucune de ces valeurs ne doit être écrite dans le code ou envoyée par mail / chat.

## Lancer les tests

```
cd crm
pip install -r requirements.txt
DEBUG=1 python manage.py test
```

## Essayer en local avec des données fictives

```
cd crm
export DEBUG=1 ADMIN_IDENTIFIANT=moi ADMIN_PASSWORD=un-mot-de-passe-local
python manage.py migrate && python manage.py creer_admin && python manage.py donnees_demo
python manage.py runserver
```

## Lots suivants

1. ✅ **Lot 1** — socle, modèle de données, 6 écrans, règle « Suivi fait foi », import ZIP, tests.
2. **Lot 2** — sources de veille (BOAMP, TED, journal FMM), reprise des données de l'ancienne appli, mise en ligne sur Scalingo + stockage S3 en France.
3. **Lot 3** — IA Mistral (analyse du DCE, aide à la rédaction), DC1/DC2, mémoire, devis, export Word.
4. **Plus tard** — comptes par personne et droits par pôle, « mot de passe oublié », note de capacités, RH / Juridique / Compta.

# CRM SOLA (nouvelle version, Django)

Cette nouvelle appli remplace petit à petit l'appli Streamlit (`app.py`, à la racine du dépôt).
Les deux vivent côte à côte : **l'ancienne appli continue de tourner** sur Scalingo tant que la
nouvelle n'est pas validée.

## Ce qu'il y a dedans (lots 1 et 2)

| Écran | Ce qu'on y fait |
|---|---|
| Tableau de bord | Ma journée (échéances < 10 j, avis prioritaires, documents, relances) et Pilotage (objectif 4/mois, résultats, période au calendrier) |
| Clients | Liste, fiche « Où en est ce client », coffre de documents avec alertes, brouillon de mail de relance |
| Marchés publics › Veille | Avis BOAMP + TED (Mayotte) chaque nuit à 6 h et bouton « Actualiser », lecture du journal FMM (PDF) par l'IA, saisie à la main, doublons BOAMP/TED fusionnés, rapprochement par mots-clés, règle prioritaire, « Retenir → créer le dossier » |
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
| `BUILDPACK_URL` | `https://github.com/Scalingo/python-buildpack` (la nouvelle appli n'a besoin que de Python) |
| `SECRET_KEY` | clé interne de Django (longue chaîne aléatoire) |
| `CLE_CHIFFREMENT` | clé qui chiffre notes, contacts et journal. **La perdre = ces textes deviennent illisibles.** |
| `ADMIN_IDENTIFIANT`, `ADMIN_PASSWORD` | ton compte, créé au premier déploiement |
| `ALLOWED_HOSTS` | adresse de l'appli, ex. `sola-crm.osc-fr1.scalingo.io` |
| `DATABASE_URL` / `SCALINGO_POSTGRESQL_URL` | fournie par l'addon PostgreSQL |
| `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | stockage des fichiers en France (sinon disque local, qui s'efface au redémarrage sur Scalingo) |
| `MISTRAL_API_KEY` | clé Mistral (lecture du journal FMM ; plus tard analyse du DCE) |
| `ANCIENNE_DATABASE_URL`, `ANCIENNE_CLE_CHIFFREMENT` | seulement le temps de la reprise des données (voir plus bas), à supprimer ensuite |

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

## Mettre en ligne sur Scalingo (nouvelle appli, l'ancienne ne bouge pas)

Tout se fait sur le site de Scalingo, depuis l'iPad. Région : **osc-fr1 (France)**.

1. **Créer l'appli** : « Create an app » → nom `sola-crm` → relier le dépôt GitHub
   `prototype-ao`, branche **`claude/vigilant-noether-ehda19`** (pas `main`, qui reste l'ancienne appli).
2. **Ajouter la base** : onglet *Addons* → PostgreSQL, plus petite offre. La variable
   `SCALINGO_POSTGRESQL_URL` est créée toute seule.
3. **Stockage des fichiers en France** : créer un « bucket » chez Scaleway Object Storage, région
   **Paris (fr-par)**, privé. Garder le nom du bucket et une clé d'accès (Access key + Secret key).
4. **Variables** : onglet *Environment*, ajouter une par une :
   - `PROJECT_DIR` = `crm`
   - `BUILDPACK_URL` = `https://github.com/Scalingo/python-buildpack`
   - `SECRET_KEY` = une longue suite de caractères au hasard (au moins 50)
   - `CLE_CHIFFREMENT` = une clé Fernet. **Nouvelle clé, différente de l'ancienne appli.** Je peux
     t'indiquer comment la générer ; ne me l'envoie jamais. **Garde-la dans le coffre de mots de passe :
     la perdre = notes, contacts et journal illisibles.**
   - `ADMIN_IDENTIFIANT` et `ADMIN_PASSWORD` = ton compte
   - `ALLOWED_HOSTS` = `sola-crm.osc-fr1.scalingo.io`
   - `S3_BUCKET`, `S3_ENDPOINT_URL` = `https://s3.fr-par.scw.cloud`, `S3_REGION` = `fr-par`,
     `S3_ACCESS_KEY`, `S3_SECRET_KEY`
   - `MISTRAL_API_KEY` = la même clé que l'ancienne appli
5. **Déployer** : onglet *Deploy* → « Manual deploy » de la branche. Au premier déploiement, la base
   est préparée et ton compte créé automatiquement.
6. **Veille de nuit** : rien à faire, le fichier `cron.json` lance BOAMP + TED chaque jour à 3 h UTC (6 h à Mayotte).
7. **Vérifier** : ouvrir `https://sola-crm.osc-fr1.scalingo.io/sante/` → doit afficher « ok ».

## Reprendre les données de l'ancienne appli

La reprise **lit seulement** l'ancienne base (rien n'y est modifié). Elle reprend : clients et fiche
détaillée, coffre (avec fichiers), dossiers (statut, étapes, journal, pièces), avis de veille, et met de
côté les analyses et réglages (catalogue, infos devis) pour le lot 3. La relancer ne crée pas de doublon.

1. Sur la nouvelle appli, ajouter deux variables provisoires :
   - `ANCIENNE_DATABASE_URL` = la valeur de `SCALINGO_POSTGRESQL_URL` de l'appli `sola-pole-ao`
   - `ANCIENNE_CLE_CHIFFREMENT` = la valeur de `CLE_CHIFFREMENT` de l'appli `sola-pole-ao`
2. Dans la nouvelle appli, connecté avec le compte administrateur : lien **« Reprise des données »**
   en haut à droite. Les deux variables doivent avoir un ✅.
3. **« Faire l'essai »** : rien n'est enregistré, la page affiche le bilan (clients, dossiers, fichiers,
   avertissements). Si c'est juste : **« Lancer la reprise réelle »**.
4. Vérifier quelques clients et dossiers à l'écran, puis **supprimer les deux variables provisoires**.

(Pour qui a un ordinateur : la commande `python manage.py reprendre_ancienne_base --essai` fait la même chose.)

## Lots suivants

1. ✅ **Lot 1** — socle, modèle de données, 6 écrans, règle « Suivi fait foi », import ZIP, tests.
2. ✅ **Lot 2** — sources de veille (BOAMP, TED, journal FMM), reprise des données de l'ancienne appli, mise en ligne sur Scalingo + stockage S3 en France.
3. **Lot 3** — IA Mistral (analyse du DCE, aide à la rédaction), DC1/DC2, mémoire, devis, export Word.
4. **Plus tard** — comptes par personne et droits par pôle, « mot de passe oublié », note de capacités, RH / Juridique / Compta.

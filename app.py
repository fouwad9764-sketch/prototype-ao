"""Prototype Sola Conseil — analyse d'un DCE avec Mistral.

Lancement : streamlit run app.py
"""

import os
from datetime import datetime, timedelta

import importlib

import streamlit as st
from dotenv import load_dotenv

import clients_io, coherence, controle, depot, devis, dossier_io, fiche_client, formulaires, export_word, extraction, llm_client, mail_client, matrice, memoire, prompts_ao, qualification, relances, rendu, stockage, veille, veille_en_ligne, veille_ted, coffre, suivi, pilotage
for _module in (export_word, extraction, llm_client, mail_client, matrice, prompts_ao, dossier_io, stockage,
                qualification, devis, memoire, rendu, relances, controle, fiche_client, formulaires, depot,
                coherence, veille, clients_io, veille_en_ligne, veille_ted, coffre, suivi, pilotage):
    importlib.reload(_module)  # toujours la version la plus récente déposée sur GitHub

import base64
import copy
import hashlib
import json
import re
import time
from datetime import date

import pandas as pd

from devis import CATALOGUE_DEFAUT, INFOS_DEFAUT, NIVEAU_VERS_LIGNE, UNITES, est_variable
from memoire import (P8A_CRITERES, P8B_SECTION, P8C_NOTATION, compter_a_completer, corpus_memoire,
                     grille_texte, plan_depuis_criteres, separer_sources)
from rendu import P11_SYNTHESE_CLIENT, donnees_synthese, sections_compte_rendu
from qualification import P7_TYPE_MARCHE, estimer_charge, jours_ouvres_restants, lire_json, valeur_courte
from stockage import ROLES, STATUTS_DOSSIER, Base, nouvelle_cle, url_base

from dossier_io import exporter_client, exporter_dossier, importer_client, importer_dossier, nom_fichier
from export_word import markdown_vers_docx
from extraction import EXT_PHOTOS, Piece, decouper, deviner_type, lire_capture, lire_fichier
from llm_client import LLMError, appeler_ia, cle_depuis_env
from mail_client import envoyer, lien_mailto, separer_objet, smtp_configure
from matrice import (COLONNES_MATRICE, checklist_vers_excel, compter, lignes_checklist,
                     lignes_de_tableaux, lignes_matrice, vers_excel, vers_markdown)
from prompts_ao import (EXEMPLE_CLIENT_FICTIF, P1_FICHE_FLASH, P2_GO_NO_GO, P3_EXIGENCES,
                        P3B_CONSOLIDATION, P4_MATRICE, P5_MAIL_CLIENT, P6_DC1_DC2)

VERSION = "v20.2 (02/12/2026)"
LOGO = "logo_sola.png"

load_dotenv()

BUDGET_FICHE_FLASH = 200_000  # caractères envoyés pour la fiche flash
BUDGET_CLIENT = 150_000       # caractères du dossier client envoyés à la matrice
EXIGENCES_PAR_LOT = 25        # exigences envoyées par appel pour la matrice
ORDRE_PIECES = ["Avis", "RC", "Cadre de réponse", "CCAP", "AE", "CCTP", "DQE", "BPU", "DPGF", "Annexe",
                "Autre", "Plan", "Photo"]

st.set_page_config(page_title="Pôle Marchés Publics — Sola Conseils", page_icon=LOGO, layout="wide")

STATUT_STYLE = {"CONFORME": ("#DDF3E4", "#1E6B3A"), "PARTIEL": ("#FFF1D6", "#8A5A00"),
                "NON CONFORME": ("#FDE2E2", "#9B1C1C"), "À VÉRIFIER": ("#E2ECF8", "#1F4E8C"),
                "SANS OBJET": ("#EEF0F2", "#4B5563")}

TURQUOISE, MARINE, VERT, ORANGE, ROUGE, BLEU, GRIS = ("#00788A", "#004269", "#2E9E3E", "#FA7F0B",
                                                     "#C62828", "#1F4E8C", "#6B7A83")

st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
@import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@24,500,0..1,0&display=block');
html {font-size: 17.5px;}
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp h1, .stApp h2, .stApp h3,
.stApp h4, .stApp button, .stApp td, .stApp th {font-family: 'Plus Jakarta Sans', sans-serif !important;}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 {font-weight: 800 !important; color: #004269;}
.stApp h4 {margin-top: .8rem;}
.stApp h4 span[data-testid="stIconMaterial"] {color: #00788A;}
button[data-baseweb="tab"] p {font-size: 1.02rem !important; font-weight: 700 !important;}
.stButton button, .stDownloadButton button, .stLinkButton a, .stFormSubmitButton button {
  min-height: 3rem; border-radius: 12px !important; font-weight: 700 !important;}
div[data-testid="stVerticalBlockBorderWrapper"], div[data-testid="stExpander"] details {border-radius: 16px !important;}
.ms {font-family: 'Material Symbols Rounded'; font-weight: normal; font-style: normal; line-height: 1;
  letter-spacing: normal; text-transform: none; display: inline-block; white-space: nowrap;
  font-feature-settings: 'liga'; -webkit-font-smoothing: antialiased; vertical-align: middle;}
.bandeau {background: linear-gradient(120deg, #004269 0%, #00788A 100%); color: #fff; border-radius: 20px;
  padding: 1.1rem 1.4rem; display: flex; justify-content: space-between; align-items: center; gap: .8rem;
  flex-wrap: wrap; margin-bottom: .6rem;}
.bandeau .titre {font-size: 1.55rem; font-weight: 800; line-height: 1.2; font-family: 'Plus Jakarta Sans', sans-serif;}
.bandeau .sous {opacity: .85; font-size: .92rem; font-family: 'Plus Jakarta Sans', sans-serif;}
.puce {background: rgba(255,255,255,.16); border-radius: 999px; padding: .4rem .85rem; font-weight: 700;
  font-size: .9rem; display: inline-flex; align-items: center; gap: .35rem; margin: .15rem;
  font-family: 'Plus Jakarta Sans', sans-serif;}
.grille {display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: .75rem; margin: .4rem 0 1rem;}
.carte {background: #fff; border: 1px solid #E3EAEE; border-radius: 16px; padding: .9rem 1rem; display: flex;
  gap: .8rem; align-items: center; box-shadow: 0 1px 3px rgba(0,66,105,.07);
  font-family: 'Plus Jakarta Sans', sans-serif;}
.carte .ico {width: 2.7rem; height: 2.7rem; border-radius: 12px; display: flex; align-items: center;
  justify-content: center; flex-shrink: 0;}
.carte .ico .ms {font-size: 1.55rem;}
.carte > div:last-child {min-width: 0;}
.carte .val {font-size: 1.3rem; font-weight: 800; color: #0F2B3A; line-height: 1.2; overflow-wrap: anywhere;
  hyphens: auto;}
.carte .lib {font-size: .82rem; color: #5B6B75; font-weight: 700; text-transform: uppercase; letter-spacing: .02em;}
.carte.petite .val {font-size: 1rem; font-weight: 700;}
.carte .note {font-size: .78rem; color: #5B6B75; font-weight: 600;}
.etapes {display: flex; flex-wrap: wrap; gap: .45rem; margin: .1rem 0 .9rem;}
.etape {display: inline-flex; align-items: center; gap: .35rem; padding: .4rem .8rem; border-radius: 999px;
  font-weight: 700; font-size: .86rem; border: 1.5px solid #D5DEE3; color: #6B7A83; background: #fff;
  font-family: 'Plus Jakarta Sans', sans-serif;}
.etape.ok {background: #E6F4EA; border-color: #2E9E3E; color: #1E6B2E;}
.etape .ms {font-size: 1.15rem;}
.stApp [data-testid="stMarkdownContainer"] table {display: block; max-width: 100%; overflow-x: auto;
  border-collapse: collapse;}
.stApp [data-testid="stMarkdownContainer"] td, .stApp [data-testid="stMarkdownContainer"] th {
  overflow-wrap: anywhere; min-width: 7rem; vertical-align: top;}
.stApp div[data-testid="stCheckbox"] label p {line-height: 1.35;}
</style>""", unsafe_allow_html=True)


def _h(texte) -> str:
    return (str(texte if texte is not None else "—").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def ms(nom: str) -> str:
    return '<span class="ms">' + nom + '</span>'


def cartes(elements, petite: bool = False) -> None:
    """elements : liste de (icône, libellé, valeur, couleur). Affiche des tuiles encadrées."""
    classe = "carte petite" if petite else "carte"
    html = "".join(
        f'<div class="{classe}"><div class="ico" style="background:{c}1F;color:{c}">{ms(i)}</div>'
        f'<div><div class="val">{_h(v)}</div><div class="lib">{_h(l)}</div></div></div>'
        for i, l, v, c in elements)
    st.markdown(f'<div class="grille" lang="fr">{html}</div>', unsafe_allow_html=True)


def alerte_inventions(texte: str, *autres_sources: str) -> None:
    """Affiche les dates, années, références ou montants du texte absents de tous les documents."""
    sources = [p.texte for p in (st.session_state.get("pieces") or [])]
    sources += [d.texte for d in (st.session_state.get("docs_client") or [])]
    sources += [st.session_state.get("fiche_client_txt", ""), *autres_sources]
    absents = controle.elements_absents(texte, sources, ignorer=(datetime.now().strftime("%d/%m/%Y"),))
    if absents:
        st.warning("À vérifier : l'IA a écrit des éléments introuvables dans les documents du dossier : "
                   + ", ".join(f"**{a}**" for a in absents[:12]) + ". Corrige-les ou supprime-les.",
                   icon=":material/report:")


def entete(icone: str, titre: str) -> None:
    st.markdown(f"#### :material/{icone}: {titre}")


def style_statut(valeur):
    fond, texte = STATUT_STYLE.get(valeur, ("", ""))
    return f"background-color: {fond}; color: {texte}; font-weight: 600" if fond else ""


def tableau_statuts(lignes, colonnes):
    """Tableau avec la colonne Statut en pastilles de couleur (le mot reste affiché)."""
    import pandas as pd
    df = pd.DataFrame(lignes)[colonnes]
    return df.style.map(style_statut, subset=["Statut"])


def secret(nom: str) -> str:
    """Lit un secret : d'abord les secrets de l'hébergement en ligne, sinon le fichier .env."""
    try:
        valeur = st.secrets.get(nom, "")
    except Exception:  # pas de fichier de secrets en local
        valeur = ""
    return str(valeur or os.getenv(nom, "")).strip()


# ---------- Base de données sécurisée ----------
CHAMPS_ANALYSE = ("pieces", "fiche_flash", "go_no_go", "exigences", "exigences_brutes", "matrice",
                  "checklist", "mail_brouillon", "journal_mails", "chronos", "dc1_dc2",
                  "type_marche", "devis_lignes", "devis_infos", "memoire_criteres", "memoire_plan",
                  "memoire_sections", "memoire_notation", "rendu_infos", "demandes", "suivi")


@st.cache_resource
def cle_de_test() -> str:
    return nouvelle_cle()


@st.cache_resource
def ouvrir_base(url: str, cle_chiffrement: str) -> Base:
    return Base(url, cle_chiffrement)


CLE_CHIFFREMENT = secret("CLE_CHIFFREMENT")
if url_base() and not CLE_CHIFFREMENT:
    st.image(LOGO, width=120)
    st.title("Installation : clé de chiffrement")
    st.warning("La base de données est branchée, mais la clé de chiffrement n'est pas encore configurée.")
    st.markdown("1. Copie la clé ci-dessous **et garde-en une copie en lieu sûr** (coffre de mots de passe "
                "de l'entreprise). Sans elle, les données enregistrées seront définitivement illisibles.\n"
                "2. Dans Scalingo, ajoute la variable d'environnement **CLE_CHIFFREMENT** avec cette valeur.\n"
                "3. Redémarre l'application.")
    st.code(nouvelle_cle(), language=None)
    st.caption("Une nouvelle clé est proposée à chaque affichage : n'en enregistre qu'une seule.")
    st.stop()
MODE_TEST = not (url_base() and CLE_CHIFFREMENT)
try:
    BASE = ouvrir_base(url_base(), CLE_CHIFFREMENT or cle_de_test())
except Exception as exc:
    st.error(f"Base de données inaccessible : {exc}")
    st.stop()


def ecran_titre():
    """Écran centré avec le logo ; renvoie la colonne centrale."""
    _, centre, _ = st.columns([1, 1.4, 1])
    with centre:
        st.image(LOGO, width=130)
        st.markdown("### Pôle Marchés Publics")
        st.caption("Sola Conseils")
    return centre


# ---------- Premier lancement : création du compte administrateur ----------
if BASE.nb_utilisateurs() == 0:
    admin_email, admin_mdp = secret("ADMIN_EMAIL"), secret("ADMIN_PASSWORD")
    if admin_email and admin_mdp:
        BASE.creer_utilisateur(admin_email, secret("ADMIN_NOM") or "Responsable du pôle",
                               admin_mdp, "admin", "système")
    else:
        with ecran_titre(), st.form("premier_admin"):
            st.markdown("#### :material/admin_panel_settings: Créer le compte administrateur")
            code = st.text_input("Code d'installation", type="password", help="Le mot de passe APP_PASSWORD des Secrets.")
            nom_admin = st.text_input("Nom et prénom")
            email_admin = st.text_input("Adresse e-mail professionnelle")
            mdp_admin = st.text_input("Mot de passe", type="password", help="10 caractères minimum, lettres et chiffres.")
            if st.form_submit_button("Créer le compte", type="primary", icon=":material/person_add:",
                                     use_container_width=True):
                if not secret("APP_PASSWORD") or code != secret("APP_PASSWORD"):
                    st.error("Code d'installation incorrect.")
                else:
                    try:
                        BASE.creer_utilisateur(email_admin, nom_admin, mdp_admin, "admin", "installation")
                        st.success("Compte créé. Tu peux te connecter.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        st.stop()

# ---------- Connexion ----------
if not st.session_state.get("utilisateur"):
    echecs = st.session_state.get("echecs_connexion", 0)
    with ecran_titre():
        if echecs >= 5:
            st.error("Trop de tentatives. Recharge la page dans quelques minutes.", icon=":material/lock:")
            st.stop()
        formulaire = st.form("connexion")
    with formulaire:
        email_saisi = st.text_input("E-mail", placeholder="prenom.nom@…")
        mdp_saisi = st.text_input("Mot de passe", type="password")
        if st.form_submit_button("Se connecter", type="primary", icon=":material/login:", use_container_width=True):
            utilisateur = BASE.connecter(email_saisi, mdp_saisi)
            if utilisateur:
                st.session_state.utilisateur = utilisateur
                st.rerun()
            st.session_state.echecs_connexion = echecs + 1
            st.error("Adresse ou mot de passe incorrect.")
    st.stop()

UTILISATEUR = st.session_state.utilisateur
QUI = UTILISATEUR["email"]

for k in CHAMPS_ANALYSE + ("docs_client",):
    st.session_state.setdefault(k, None)
st.session_state.setdefault("fiche_client_txt", "")


def vider_analyse():
    for k in CHAMPS_ANALYSE:
        st.session_state[k] = None
    for k in [k for k in st.session_state if str(k).startswith(("chk_", "qui_"))]:
        del st.session_state[k]


def charger_client(client_id: str):
    contenu = BASE.lire_client(client_id)
    fiche, docs = importer_client(json.dumps({"format": "sola-fiche-client", "fiche": contenu.get("fiche", ""),
                                              "documents": contenu.get("documents", [])}).encode())
    structure = contenu.get("structure")
    if not structure:  # ancienne fiche en texte libre : reprise dans les notes (sauf client fictif de test)
        structure = fiche_client.structure_vide()
        if fiche and "Client FICTIF pour test" not in fiche:
            structure["notes"] = fiche
    st.session_state.fiche_structure = structure
    st.session_state.fiche_client_txt = fiche_client.vers_texte(structure)
    st.session_state.docs_client = docs
    st.session_state.pop("fiche_marqueur", None)
    st.session_state.client_charge = client_id
    st.session_state.empreinte_client = None


def charger_dossier(client_id: str, dossier_id: str):
    contenu = BASE.lire_dossier(client_id, dossier_id)
    vider_analyse()
    if contenu:
        etat = importer_dossier(json.dumps(contenu).encode())["etat"]
        for k in CHAMPS_ANALYSE:
            st.session_state[k] = etat.get(k)
    st.session_state.dossier_charge = dossier_id
    st.session_state.empreinte_dossier = None


def creer_client_cb():
    st.session_state.client_choisi = BASE.creer_client(st.session_state.nom_nouveau_client, QUI)
    st.session_state.nom_nouveau_client = ""


def creer_dossier_cb(client_id: str):
    st.session_state.dossier_choisi = BASE.creer_dossier(client_id, st.session_state.nom_nouveau_dossier, QUI)
    st.session_state.nom_nouveau_dossier = ""


def ouvrir_dossier_cb(cid: str, did: str | None, aller_mp: bool = False):
    st.session_state.client_choisi, st.session_state.dossier_choisi = cid, did
    if aller_mp:
        st.session_state.espace = "mp"
        st.session_state.mp_vue = "dossiers"


def fermer_dossier_cb():
    st.session_state.dossier_choisi = None


def nouveau_dossier_cb():
    ss = st.session_state
    cid = ss.get("nd_client")
    if cid == "__nouveau__":
        nom_c = (ss.get("nd_nouveau_client") or "").strip()
        cid = BASE.creer_client(nom_c, QUI) if nom_c else None
    nom_d = (ss.get("nd_nom") or "").strip()
    if not (cid and nom_d):
        ss.msg_nd = "Choisis (ou crée) le client et donne un nom au dossier."
        return
    did = BASE.creer_dossier(cid, nom_d, QUI)
    ss.client_choisi, ss.dossier_choisi = cid, did
    ss.nd_nom, ss.nd_nouveau_client, ss.msg_nd = "", "", ""


def changer_client_cb(did: str):
    ss = st.session_state
    nouveau = ss.get(f"cc_{did}")
    if nouveau and nouveau != ss.get("client_choisi"):
        BASE.changer_client_dossier(did, nouveau, QUI)
        ss.client_choisi, ss.dossier_choisi = nouveau, did


def renommer_dossier_cb(did: str):
    nom_r = (st.session_state.get(f"rn_{did}") or "").strip()
    if nom_r:
        BASE.renommer_dossier(did, nom_r, QUI)


# ---------- Barre latérale ----------
with st.sidebar:
    st.image(LOGO, width=96)
    st.markdown(f":material/account_circle: **{UTILISATEUR['nom']}**  \n:gray[{UTILISATEUR['role']}]")
    if st.button("Se déconnecter", icon=":material/logout:"):
        BASE.tracer(QUI, "Déconnexion")
        st.session_state.clear()
        st.rerun()
    if MODE_TEST:
        st.warning("Mode test : données effacées au redémarrage. DCE publics et clients fictifs uniquement.",
                   icon=":material/science:")

    st.divider()
    ESPACES = {"tdb": ":material/space_dashboard: Tableau de bord", "clients": ":material/groups: Clients",
               "mp": ":material/gavel: Marchés publics", "rh": ":material/badge: RH",
               "juridique": ":material/balance: Juridique", "compta": ":material/payments: Comptabilité"}
    espace = st.radio("Espace", list(ESPACES), format_func=lambda k: ESPACES[k], key="espace",
                      label_visibility="collapsed")
    st.divider()
    _ouvert_c = st.session_state.get("client_choisi")
    _ouvert_d = st.session_state.get("dossier_choisi")
    selection = st.expander("Sélection manuelle (client / dossier)", icon=":material/folder_shared:", expanded=False)
    selection.__enter__()
    liste_clients = BASE.clients()
    noms_clients = {c["id"]: c["nom"] for c in liste_clients}
    client_id = st.selectbox("Client", [None] + list(noms_clients), key="client_choisi",
                             format_func=lambda i: "— Choisir un client —" if i is None else noms_clients[i])
    with st.expander("Nouveau client", icon=":material/add_business:"):
        nom_nouveau_client = st.text_input("Nom du client", key="nom_nouveau_client")
        st.button("Créer", icon=":material/add:", disabled=not nom_nouveau_client.strip(), on_click=creer_client_cb)

    dossier_id = None
    if client_id:
        if st.session_state.get("client_charge") != client_id:
            charger_client(client_id)
            st.session_state.dossier_charge = None
            vider_analyse()
        liste_dossiers = BASE.dossiers(client_id)
        noms_dossiers = {d["id"]: f"{d['nom']} · {d['statut']}" for d in liste_dossiers}
        dossier_id = st.selectbox("Dossier", [None] + list(noms_dossiers), key="dossier_choisi",
                                  format_func=lambda i: "— Choisir un dossier —" if i is None else noms_dossiers[i])
        with st.expander("Nouveau dossier", icon=":material/create_new_folder:"):
            nom_nouveau_dossier = st.text_input("Nom du dossier", key="nom_nouveau_dossier",
                                                placeholder="ex. Sada - MOE escaliers")
            st.button("Créer", icon=":material/add:", key="creer_dossier", disabled=not nom_nouveau_dossier.strip(),
                      on_click=creer_dossier_cb, args=(client_id,))
        if dossier_id and st.session_state.get("dossier_charge") != dossier_id:
            charger_dossier(client_id, dossier_id)
        if dossier_id:
            st.success("Sauvegarde automatique", icon=":material/cloud_done:")
        else:
            st.info("Choisis ou crée un dossier.", icon=":material/folder_open:")
    else:
        st.info("Choisis ou crée un client.", icon=":material/apartment:")
    selection.__exit__(None, None, None)
    if client_id:
        st.caption(f":material/folder_open: **{noms_clients.get(client_id, '')}**"
                   + (f"  \n{noms_dossiers.get(dossier_id, '')}" if dossier_id else "  \nAucun dossier ouvert"))

    st.divider()
    with st.expander("Réglages de l'IA", icon=":material/tune:"):
        cle_enregistree = secret("MISTRAL_API_KEY") or cle_depuis_env()
        if cle_enregistree:
            cle = cle_enregistree
            st.success("Clé API Mistral chargée.")
        else:
            cle = st.text_input("Clé API Mistral", type="password")
        modele = st.selectbox("Modèle", ["mistral-large-latest", "mistral-medium-latest",
                                         "mistral-small-latest"],
                              help="Large = plus fiable, Small = plus rapide et moins cher.")
        if st.button("Vider l'analyse en cours", icon=":material/delete_sweep:"):
            vider_analyse()
            st.rerun()

    with st.expander("Copie de secours", icon=":material/backup:"):
        st.download_button("Télécharger une copie", icon=":material/download:", use_container_width=True,
                           data=exporter_dossier(st.session_state, "dossier"),
                           file_name=f"dossier_{datetime.now():%Y%m%d_%H%M}.json", mime="application/json")
        fichier_dossier = st.file_uploader("Importer un dossier (.json)", type=["json"], key="up_dossier")
        if fichier_dossier and st.button("Importer", icon=":material/upload:", disabled=not dossier_id):
            try:
                charge = importer_dossier(fichier_dossier.getvalue())
                for k in CHAMPS_ANALYSE:
                    st.session_state[k] = charge["etat"].get(k)
                if charge["etat"].get("fiche_client_txt"):
                    st.session_state.fiche_client_txt = charge["etat"]["fiche_client_txt"]
                    st.session_state.docs_client = charge["etat"].get("docs_client")
                for k in [k for k in st.session_state if str(k).startswith(("chk_", "qui_"))]:
                    del st.session_state[k]
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    if UTILISATEUR["role"] == "admin":
        with st.expander("Administration", icon=":material/admin_panel_settings:"):
            st.markdown("**:material/person_add: Créer un compte**")
            n_nom = st.text_input("Nom", key="n_nom")
            n_email = st.text_input("E-mail", key="n_email")
            n_mdp = st.text_input("Mot de passe provisoire", type="password", key="n_mdp")
            n_role = st.selectbox("Rôle", ROLES, index=1, key="n_role")
            if st.button("Créer le compte", icon=":material/person_add:"):
                try:
                    BASE.creer_utilisateur(n_email, n_nom, n_mdp, n_role, QUI)
                    st.success("Compte créé.")
                except ValueError as exc:
                    st.error(str(exc))
            st.dataframe(BASE.utilisateurs(), hide_index=True, use_container_width=True)
            st.markdown("**:material/history: Journal des actions**")
            st.dataframe(BASE.journal(100), hide_index=True, use_container_width=True)

    with st.expander("Signaler une erreur de l'IA", icon=":material/flag:"):
        etape_err = st.selectbox("Étape", ["Fiche flash", "Type de marché", "Temps de traitement", "Go/no-go",
                                           "Exigences", "Matrice", "Check-list", "E-mail client", "DC1 / DC2",
                                           "Devis", "Affichage", "Autre"], key="err_etape")
        constat = st.text_area("Ce que l'IA a mis", key="err_constat", height=80)
        correct = st.text_area("Ce qui est juste (avec la page du DCE)", key="err_correct", height=80)

        def signaler_cb():
            retours = BASE.lire_parametre("retours_fiabilite", []) or []
            retours.append({"Date": datetime.now().strftime("%d/%m/%Y %H:%M"), "Par": UTILISATEUR["nom"],
                            "Type de marché": (st.session_state.type_marche or {}).get("nature", ""),
                            "Étape": st.session_state.err_etape, "Constat": st.session_state.err_constat.strip(),
                            "Correction": st.session_state.err_correct.strip(), "Version": VERSION})
            BASE.ecrire_parametre("retours_fiabilite", retours, QUI)
            st.session_state.err_constat = st.session_state.err_correct = ""
            st.session_state.err_ok = True

        st.button("Envoyer le signalement", icon=":material/flag:", disabled=not constat.strip(), on_click=signaler_cb)
        if st.session_state.pop("err_ok", False):
            st.success("Merci, signalement enregistré.", icon=":material/check:")
        if UTILISATEUR["role"] == "admin":
            retours = BASE.lire_parametre("retours_fiabilite", []) or []
            if retours:
                st.caption(f"{len(retours)} signalement(s) enregistré(s)")
                st.download_button("Exporter les signalements", icon=":material/download:",
                                   data=pd.DataFrame(retours).to_csv(index=False, sep=";").encode("utf-8-sig"),
                                   file_name=f"signalements_{datetime.now():%Y%m%d}.csv", mime="text/csv")

    with st.expander("Mon mot de passe", icon=":material/key:"):
        nouveau_mdp = st.text_input("Nouveau mot de passe", type="password", key="nouveau_mdp")
        if st.button("Changer", icon=":material/lock_reset:"):
            try:
                BASE.changer_mot_de_passe(QUI, nouveau_mdp, QUI)
                st.success("Mot de passe changé.")
            except ValueError as exc:
                st.error(str(exc))
    st.caption(f"Version {VERSION}")

_puces = [f'<span class="puce">{ms("person")} {_h(UTILISATEUR["nom"])}</span>']
if client_id:
    _puces.insert(0, f'<span class="puce">{ms("apartment")} {_h(noms_clients.get(client_id))}</span>')
if dossier_id:
    _puces.insert(1, f'<span class="puce">{ms("folder_open")} '
                     f'{_h(noms_dossiers.get(dossier_id, "").split(" · ")[0])}</span>')
st.markdown(f'<div class="bandeau"><div><div class="titre">Pôle Marchés Publics</div>'
            f'<div class="sous">Sola Conseils · tout résultat est un brouillon à valider</div></div>'
            f'<div>{"".join(_puces)}</div></div>', unsafe_allow_html=True)
def afficher_pastilles():
    """Avancement du dossier ouvert (affiché seulement dans Marchés publics → Dossiers)."""
    _etapes = [("upload_file", "DCE", "pieces"), ("bolt", "Fiche flash", "fiche_flash"),
               ("category", "Type", "type_marche"), ("thumbs_up_down", "Go/no-go", "go_no_go"),
               ("checklist", "Conformité", "matrice"), ("badge", "DC1/DC2", "dc1_dc2"),
               ("edit_document", "Mémoire", "memoire_sections"), ("request_quote", "Devis", "devis_infos")]
    st.markdown('<div class="etapes">' + "".join(
        f'<span class="etape{" ok" if st.session_state.get(k) else ""}">'
        f'{ms("check_circle" if st.session_state.get(k) else i)} {t}</span>' for i, t, k in _etapes)
        + "</div>", unsafe_allow_html=True)


def lancer(prompt: str, etape: str = "Analyse") -> str | None:
    """Appelle l'IA et chronomètre l'appel (pour mesurer le temps gagné)."""
    nom_actif = (noms_clients.get(client_id, "") if client_id else "").lower()
    if "Client FICTIF pour test" in prompt and not ("fictif" in nom_actif or "test" in nom_actif):
        st.error("Analyse bloquée : la fiche contient encore le client fictif de test. Vide-la dans l'onglet "
                 "« Fiche client ».", icon=":material/block:")
        return None
    debut = time.time()
    try:
        reponse = appeler_ia(prompt, cle, modele)
    except LLMError as exc:
        st.error(str(exc))
        return None
    journal = st.session_state.chronos or []
    journal.append({"Heure": datetime.now().strftime("%d/%m %H:%M"), "Étape": etape,
                    "Durée (s)": round(time.time() - debut, 1)})
    st.session_state.chronos = journal
    return reponse


# ---------- 3. Profil du client ----------
def charger_exemple():
    st.session_state.fiche_client_txt = EXEMPLE_CLIENT_FICTIF


def profil_client() -> str:
    """Fiche saisie + documents du client, dans la limite du budget."""
    blocs = []
    if st.session_state.get("fiche_client_txt", "").strip():
        blocs.append("===== Fiche client =====\n" + st.session_state.fiche_client_txt.strip())
    for d in st.session_state.docs_client or []:
        if d.texte.strip():
            blocs.append(f"===== Document client : {d.nom} =====\n{d.texte}")
    return "\n\n".join(blocs)[:BUDGET_CLIENT]


# ---------- 7. Dossier de candidature : check-list et e-mail au client ----------
CONFIG_MAIL = {k: secret(k) for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD",
                                       "EXPEDITEUR", "NOM_EXPEDITEUR", "SIGNATURE")}

SIGNATURE_MAIL = CONFIG_MAIL["SIGNATURE"] or f"{UTILISATEUR['nom']}\nPôle Marchés Publics\nSola Conseils"


def envoyer_trace(destinataire: str, objet: str, corps: str, copie: str = "", pj=None,
                  journal: list | None = None) -> bool:
    """Envoie depuis la boîte du pôle et ajoute l'envoi au journal fourni (ou à celui du dossier ouvert)."""
    try:
        envoyer(CONFIG_MAIL, destinataire, objet, corps, copie, pj or [])
    except Exception as exc:
        st.error(f"Envoi impossible : {exc}. Vérifie les réglages SMTP dans les Secrets.", icon=":material/error:")
        return False
    ligne = {"Date": datetime.now().strftime("%d/%m/%Y %H:%M"), "À": destinataire, "Objet": objet}
    if journal is None:
        st.session_state.journal_mails = (st.session_state.journal_mails or []) + [ligne]
    else:
        journal.append(ligne)
    BASE.tracer(QUI, "E-mail envoyé", objet[:60])
    return True


t_mp_dossiers = t_mp_gestion = t_suivi_liste = None
(t_accueil, t_pilotage, t_clients, t_documents, t_fiche, t_veille, t_suivi, t_dossier, t_client, t_exigences,
 t_matrice, t_candidature, t_memoire, t_depot, t_export, t_devis, t_rendu) = (None,) * 17
if espace == "tdb":
    t_accueil, t_pilotage = st.tabs([":material/today: Ma journée", ":material/monitoring: Pilotage"])
elif espace == "clients":
    t_clients, t_documents, t_fiche = st.tabs([":material/groups: Liste des clients", ":material/lock: Documents",
                                               ":material/badge: Fiche client"])
elif espace == "mp":
    VUES_MP = {"veille": ":material/radar: Veille", "dossiers": ":material/folder_copy: Dossiers",
               "suivi": ":material/timeline: Suivi"}
    if not st.session_state.get("mp_vue"):
        st.session_state.mp_vue = "dossiers"
    vue_mp = st.segmented_control("Vue", list(VUES_MP), format_func=lambda k: VUES_MP[k], key="mp_vue",
                                  label_visibility="collapsed") or "dossiers"
    ouvert_mp = bool(client_id and dossier_id)
    nom_ouvert = (f"{noms_clients.get(client_id, '')} · {noms_dossiers.get(dossier_id, '').split(' · ')[0]}"
                  if ouvert_mp else "")
    if vue_mp == "veille":
        t_veille = st.container()
    elif vue_mp == "dossiers":
        if not ouvert_mp:
            t_mp_dossiers = st.container()
        else:
            f1, f2 = st.columns([5, 1])
            f1.markdown(f":material/folder_copy: **Dossiers** › {nom_ouvert}")
            f2.button("Dossiers", icon=":material/arrow_back:", on_click=fermer_dossier_cb, key="fil_dossiers")
            afficher_pastilles()
            g_analyser, g_rediger, g_deposer = st.tabs(
                [":material/search: 1. Analyser", ":material/edit_document: 2. Rédiger", ":material/inventory_2: 3. Déposer"])
            with g_analyser:
                t_dossier, t_client = st.tabs([":material/upload_file: DCE et fiche flash",
                                               ":material/thumbs_up_down: Go/no-go"])
            with g_rediger:
                t_candidature, t_memoire, t_devis = st.tabs(
                    [":material/assignment: Candidature", ":material/edit_document: Mémoire",
                     ":material/request_quote: Devis"])
            with g_deposer:
                t_conformite, t_depot, t_export = st.tabs(
                    [":material/checklist: Checklist de conformité", ":material/inventory_2: Pièces et dépôt",
                     ":material/download: Export"])
                t_exigences = t_matrice = t_conformite
            t_mp_gestion = st.container()
    else:
        if not ouvert_mp:
            t_suivi_liste = st.container()
            t_suivi = st.container()
        else:
            f1, f2 = st.columns([5, 1])
            f1.markdown(f":material/timeline: **Suivi** › {nom_ouvert}")
            f2.button("Suivi", icon=":material/arrow_back:", on_click=fermer_dossier_cb, key="fil_suivi")
            t_suivi, t_rendu = st.tabs([":material/timeline: Étapes, pièces et journal",
                                        ":material/summarize: Compte rendu client"])
else:
    entete("construction", ESPACES[espace].split(": ", 1)[-1] + " : espace en préparation")
    st.info("Cet espace sera construit à partir des besoins recueillis auprès de l'équipe (formulaire en cours). "
            "Les clients et leurs documents sont déjà communs à tous les pôles.", icon=":material/info:")

_CLIENTS_DU_TOUR = None


def clients_et_contenus(recharger: bool = False) -> list:
    """[{id, nom, contenu}] de tous les clients (contenu déchiffré), lu une seule fois par affichage."""
    global _CLIENTS_DU_TOUR
    if _CLIENTS_DU_TOUR is None or recharger:
        _CLIENTS_DU_TOUR = [{"id": c["id"], "nom": c["nom"], "contenu": BASE.lire_client(c["id"])}
                            for c in BASE.clients()]
    return _CLIENTS_DU_TOUR


def dernier_ca(contenu: dict):
    """Dernier chiffre d'affaires connu : celui du tableau importé, sinon celui de la fiche client."""
    v = contenu.get("veille") or {}
    if v.get("ca"):
        return v["ca"]
    chiffres = (contenu.get("structure") or {}).get("chiffres") or []
    for ligne in sorted(chiffres, key=lambda l: str(l.get("Exercice", "")), reverse=True):
        montant = clients_io.montant_euros(ligne.get("CA global HT", ""))
        if montant:
            return montant
    return None


def clients_pour_veille() -> list:
    return [{"id": c["id"], "nom": c["nom"], "mots_cles": (c["contenu"].get("veille") or {}).get("mots_cles") or [],
             "statut": (c["contenu"].get("veille") or {}).get("statut", ""), "ca": dernier_ca(c["contenu"])}
            for c in clients_et_contenus()]



# ---------- Tableau de bord : « Ma journée » (en haut) ----------
if t_accueil is not None:
    with t_accueil:
        entete("today", f"Ma journée – {date.today().strftime('%d/%m/%Y')}")
        proches = []
        for d in BASE.dossiers():
            d_lim = pilotage.lire_date(d["date_limite"])
            if d_lim and d["statut"] in ("En analyse", "Go", "En préparation") and 0 <= (d_lim - date.today()).days <= 10:
                proches.append(((d_lim - date.today()).days, d))
        if proches:
            st.markdown("**:material/event_upcoming: Dates limites dans les 10 jours**")
            for j_p, d in sorted(proches, key=lambda x: x[0]):
                st.markdown(f"- **{d['client']}** · {d['nom']} — {d['date_limite']} "
                            + ("· :red[**aujourd'hui**]" if j_p == 0 else f"· **J-{j_p}**"))
        avis_prio = [a for a in veille.rapprocher(BASE.lire_parametre("veille_avis", []) or [], clients_pour_veille())
                     if a.get("prioritaire") and a.get("statut") == "Nouveau"]
        if avis_prio:
            st.markdown(f"**🎯 Avis prioritaires à étudier ({len(avis_prio)})** — espace Marchés publics → Veille")
            for a in avis_prio[:5]:
                st.markdown(f"- {a['intitule'][:90]} · {a['date_limite']} · "
                            + ", ".join(c["client"] for c in a["clients"] if c["prioritaire"]))
        if not proches and not avis_prio:
            st.caption(":material/check: Pas de date limite proche ni de nouvel avis prioritaire.")


if t_accueil is not None:
    with t_accueil:
        alertes_doc = coffre.alertes(clients_et_contenus())
        if alertes_doc:
            entete("notification_important", f"Documents clients à renouveler ({len(alertes_doc)})")
            par_client = {}
            for c_a, p_a, e_a, j_a in alertes_doc:
                par_client.setdefault(c_a["id"], (c_a, []))[1].append((p_a, e_a, j_a))
            for c_a, liste_a in par_client.values():
                with st.container(border=True):
                    st.markdown(f"**{c_a['nom']}**  \n" + "  \n".join(
                        f"{'🔴' if e_a == 'Expiré' else '🟠'} {p_a['type']} — "
                        + (f"expiré depuis {-j_a} j" if j_a < 0 else f"expire dans {j_a} j")
                        + f" ({coffre.date_fr(p_a['fin'])})" for p_a, e_a, j_a in liste_a))
                    mail_c = ((c_a["contenu"].get("structure") or {}).get("identite") or {}).get("E-mail de contact", "")
                    objet_a, corps_a = coffre.mail_renouvellement(c_a["nom"], [p for p, _, _ in liste_a], SIGNATURE_MAIL)
                    st.link_button("Demander les documents au client", icon=":material/mail:",
                                   url=lien_mailto(mail_c, objet_a, corps_a))

if t_accueil is not None:
    with t_accueil:
        tous = BASE.dossiers()
        if not tous:
            st.info("Aucun dossier : crée un client puis un dossier dans le menu de gauche.",
                    icon=":material/create_new_folder:")
        else:
            # ---------- Relances à envoyer aujourd'hui (tous dossiers) ----------
            dues = []
            for d in tous:
                try:
                    contenu_d = None if d["id"] == dossier_id else BASE.lire_dossier(d["client_id"], d["id"])
                except Exception:
                    continue
                liste_d = st.session_state.demandes if contenu_d is None else contenu_d.get("demandes")
                for i_dem, dem in enumerate(liste_d or []):
                    if relances.relance_due(dem):
                        dues.append((d, contenu_d, i_dem, dem))
            if dues:
                entete("notifications_active", f"Relances à envoyer aujourd'hui ({len(dues)})")
                for d, contenu_d, i_dem, dem in dues:
                    rang, _ = relances.prochaine_relance(dem)
                    objet_r, corps_r = relances.texte_relance(dem, rang, SIGNATURE_MAIL)
                    with st.container(border=True):
                        st.markdown(f"**{d['client']}** · {d['nom']}  \n:material/forward_to_inbox: Relance {rang}/3 à "
                                    f"{dem['destinataire']} · {len(relances.manquants(dem))} pièce(s) manquante(s)")
                        with st.expander("Voir le message", icon=":material/mail:"):
                            st.text(f"Objet : {objet_r}\n\n{corps_r}")
                        if not smtp_configure(CONFIG_MAIL):
                            st.link_button("Ouvrir dans Mail", icon=":material/mail:",
                                           url=lien_mailto(dem["destinataire"], objet_r, corps_r))
                        elif st.button("Envoyer la relance", icon=":material/send:", type="primary",
                                       key=f"rel_{d['id']}_{dem['id']}"):
                            if contenu_d is None:
                                if envoyer_trace(dem["destinataire"], objet_r, corps_r, CONFIG_MAIL["EXPEDITEUR"]):
                                    relances.noter_relance(st.session_state.demandes[i_dem], objet_r)
                                    st.rerun()
                            else:
                                journal_d = contenu_d.get("journal_mails") or []
                                if envoyer_trace(dem["destinataire"], objet_r, corps_r, CONFIG_MAIL["EXPEDITEUR"],
                                                 journal=journal_d):
                                    relances.noter_relance(contenu_d["demandes"][i_dem], objet_r)
                                    contenu_d["journal_mails"] = journal_d
                                    BASE.enregistrer_dossier(d["client_id"], d["id"], contenu_d, QUI)
                                    st.rerun()
            actions = []
            for d in tous:
                try:
                    s_a = (st.session_state.suivi if d["id"] == dossier_id
                           else (BASE.lire_dossier(d["client_id"], d["id"]).get("suivi")))
                except Exception:
                    continue
                if s_a and s_a.get("prochaine_action"):
                    actions.append((suivi.jours_avant(s_a.get("echeance")), d, s_a))
            if actions:
                entete("flag", f"Prochaines actions ({len(actions)})")
                for j_ac, d, s_a in sorted(actions, key=lambda x: (x[0] is None, x[0] if x[0] is not None else 0)):
                    quand = "" if j_ac is None else (f" · :red[en retard de {-j_ac} j]" if j_ac < 0 else
                                                     (" · **aujourd'hui**" if j_ac == 0 else f" · dans {j_ac} j"))
                    st.markdown(f":material/flag: **{d['client']}** · {d['nom']} — {s_a['prochaine_action']}"
                                + (f" ({suivi.date_fr(s_a['echeance'])})" if s_a.get("echeance") else "") + quand)
            entete("view_list", "Suivi des dossiers")
            tableau = [{"id": d["id"], "Client": d["client"], "Dossier": d["nom"], "Statut": d["statut"],
                        "Date limite": d["date_limite"], "Mis à jour": d["maj_le"][:16], "Par": d["maj_par"]}
                       for d in tous]
            modifie = st.data_editor(pd.DataFrame(tableau), key="suivi_dossiers", hide_index=True, use_container_width=True,
                                     column_order=["Client", "Dossier", "Statut", "Date limite", "Mis à jour", "Par"],
                                     disabled=["Client", "Dossier", "Mis à jour", "Par"],
                                     column_config={"Statut": st.column_config.SelectboxColumn(
                                         "Statut", options=STATUTS_DOSSIER),
                                         "Date limite": st.column_config.TextColumn(
                                             "Date limite", help="JJ/MM/AAAA")})
            for avant, apres in zip(tableau, modifie.to_dict("records")):
                if (avant["Statut"], avant["Date limite"]) != (apres["Statut"], apres["Date limite"]):
                    BASE.maj_suivi(avant["id"], apres["Statut"], apres["Date limite"] or "", QUI)
            st.caption(":material/edit: Statut et date limite modifiables directement dans le tableau.")

# ---------- Clients : liste, import d'un tableau, mots-clés de veille ----------
# ---------- Tableau de bord : « Pilotage » ----------
if t_pilotage is not None:
    with t_pilotage:
        entete("monitoring", "Pilotage du pôle")
        p1, p2 = st.columns([1, 2])
        choix_p = p1.selectbox("Période", pilotage.PERIODES, key="pil_periode")
        deb_p, fin_p = pilotage.bornes(choix_p)
        plage = p2.date_input("Du … au …", value=(deb_p, fin_p), format="DD/MM/YYYY",
                              key=f"pil_dates_{choix_p}", disabled=choix_p != "Personnalisée")
        if isinstance(plage, (tuple, list)) and len(plage) == 2:
            deb_p, fin_p = plage
        dossiers_p = BASE.dossiers()
        suivis_p = {}
        for d in dossiers_p:
            try:
                suivis_p[d["id"]] = (BASE.lire_dossier(d["client_id"], d["id"]) or {}).get("suivi") or {}
            except Exception:
                suivis_p[d["id"]] = {}
        est_admin = UTILISATEUR["role"] == "admin"
        factures_p = BASE.lire_parametre("facturation_pole", []) or []
        k = pilotage.indicateurs(dossiers_p, suivis_p, factures_p, deb_p, fin_p)
        tous_c = clients_et_contenus()
        prets = sum(1 for c in tous_c if (c["contenu"].get("veille") or {}).get("statut") == "Complet")
        tuiles = [("send", f"Dossiers déposés (objectif {k['objectif']})", f"{k['deposes']} / {k['objectif']}",
                   VERT if k["deposes"] >= k["objectif"] else ORANGE),
                  ("emoji_events", "Taux de réussite", "—" if k["taux"] is None else
                   f"{k['taux']} % ({k['gagnes']}/{k['gagnes'] + k['perdus']})", BLEU),
                  ("verified", "Clients prêts (aujourd'hui)", f"{prets} / {len(tous_c)}", TURQUOISE)]
        if est_admin:
            tuiles.insert(2, ("payments", "Facturé par le pôle", pilotage.euros(k["facture"]), MARINE))
        cartes(tuiles)
        st.caption(f"Du {deb_p.strftime('%d/%m/%Y')} au {fin_p.strftime('%d/%m/%Y')}. Objectif : "
                   f"{pilotage.OBJECTIF_DOSSIERS_MOIS} dossiers déposés par mois. Un dossier compte à la date de dépôt "
                   "cochée dans son suivi (à défaut, sa date limite).")

        st.markdown("**:material/view_kanban: Pipeline actuel**")
        cartes([(ic, statut, sum(1 for d in dossiers_p if d["statut"] == statut), co) for statut, ic, co in
                [("En analyse", "search", GRIS), ("Go", "thumb_up", TURQUOISE), ("En préparation", "edit", ORANGE),
                 ("Déposé", "send", BLEU), ("Gagné", "emoji_events", VERT), ("Perdu", "thumb_down", ROUGE)]],
               petite=True)
        if k["liste_deposes"]:
            with st.expander(f"Dossiers déposés sur la période ({k['deposes']})", icon=":material/list:"):
                for d in k["liste_deposes"]:
                    st.markdown(f"- **{d['client']}** · {d['nom']} · {d['statut']}")

        if est_admin:
            with st.expander("Facturation du pôle (abonnements, forfaits, success fees)", icon=":material/receipt_long:"):
                st.caption("Une ligne par facture émise par Sola pour le pôle. Date au format JJ/MM/AAAA.")
                df_f = pd.DataFrame(factures_p or [], columns=["Date", "Client", "Type", "Montant HT", "Note"])
                edite_f = st.data_editor(df_f, key="pil_factures", num_rows="dynamic", hide_index=True,
                                         use_container_width=True, column_config={
                                             "Type": st.column_config.SelectboxColumn("Type", options=pilotage.TYPES_FACTURE),
                                             "Montant HT": st.column_config.NumberColumn("Montant HT", format="%.0f €")})
                nouvelles = [{c: ("" if pd.isna(v) else v) for c, v in ligne.items()}
                             for ligne in edite_f.to_dict("records") if any(str(x).strip() for x in ligne.values()
                                                                            if not pd.isna(x))]
                if nouvelles != factures_p:
                    BASE.ecrire_parametre("facturation_pole", nouvelles, QUI)


if t_clients is not None:
    with t_clients:
        entete("upload", "Importer un tableau de clients")
        st.caption("Fichier .xlsx ou .csv, une ligne par client. Colonnes reconnues : Client, Statut des infos, "
                   "Activité, Contact, SIRET, Effectif, Zone d'intervention, Mots-clés de veille, Ce qui manque. "
                   "Rien n'est écrasé : une information déjà saisie dans l'appli est conservée.")
        fichier_clients = st.file_uploader("Tableau des clients", type=["xlsx", "csv"], key="import_clients")
        if fichier_clients and st.button("Importer les clients", icon=":material/group_add:", type="primary"):
            try:
                entrees = clients_io.lire_tableau(fichier_clients.getvalue(), fichier_clients.name)
            except Exception as exc:
                st.error(f"Lecture du tableau impossible : {exc}")
                entrees = []
            existants = {veille.sans_accents(c["nom"]): c["id"] for c in BASE.clients()}
            crees = completes = 0
            for e in entrees:
                cid = existants.get(veille.sans_accents(e["nom"]))
                if cid is None:
                    cid = BASE.creer_client(e["nom"], QUI)
                    existants[veille.sans_accents(e["nom"])] = cid
                    crees += 1
                    nouveau_client = True
                else:
                    nouveau_client = False
                contenu_c, ajouts = clients_io.appliquer(BASE.lire_client(cid), e, fiche_client.structure_vide)
                completes += 1 if ajouts and not nouveau_client else 0
                BASE.enregistrer_client(cid, contenu_c, QUI)
            if entrees:
                BASE.tracer(QUI, "Import de clients", f"{len(entrees)} lignes")
                st.session_state.client_charge = None  # recharge la fiche du client ouvert
                st.session_state.msg_import = (f"{len(entrees)} client(s) lus : {crees} créé(s), "
                                               f"{completes} déjà présent(s) et complété(s).")
                st.rerun()
        if st.session_state.get("msg_import"):
            st.success(st.session_state.pop("msg_import"), icon=":material/check_circle:")

        entete("groups", "Liste des clients")
        tous_clients = clients_et_contenus()
        if not tous_clients:
            st.info("Aucun client pour l'instant : importe ton tableau ci-dessus.", icon=":material/info:")
        else:
            lignes_c = []
            for c in tous_clients:
                ident = (c["contenu"].get("structure") or {}).get("identite") or {}
                v = c["contenu"].get("veille") or {}
                lignes_c.append({"id": c["id"], "Client": c["nom"], "Statut des infos": v.get("statut") or "À demander",
                                 "Activité": ident.get("Activité principale", ""), "SIRET": ident.get("SIRET", ""),
                                 "Mots-clés de veille": ", ".join(v.get("mots_cles") or []),
                                 "Ce qui manque": v.get("manque", "")})
            sans_mots = [l["Client"] for l in lignes_c if not l["Mots-clés de veille"]]
            cartes([("apartment", "Clients", len(lignes_c), MARINE),
                    ("check_circle", "Infos complètes", sum(l["Statut des infos"] == "Complet" for l in lignes_c), VERT),
                    ("radar", "Avec mots-clés", len(lignes_c) - len(sans_mots), TURQUOISE)], petite=True)
            if sans_mots:
                st.warning("Sans mots-clés, la veille ne trouvera rien pour : " + ", ".join(sans_mots) + ".",
                           icon=":material/radar:")
            edite = st.data_editor(
                pd.DataFrame(lignes_c), key="liste_clients", hide_index=True, use_container_width=True,
                column_order=["Client", "Statut des infos", "Mots-clés de veille", "Activité", "SIRET", "Ce qui manque"],
                disabled=["Client", "Activité", "SIRET"],
                column_config={"Statut des infos": st.column_config.SelectboxColumn(
                    "Statut des infos", options=["Complet", "Partiel", "À demander"]),
                    "Mots-clés de veille": st.column_config.TextColumn(
                        "Mots-clés de veille", help="Séparés par des virgules", width="large")})
            for avant, apres in zip(lignes_c, edite.to_dict("records")):
                champs = ("Statut des infos", "Mots-clés de veille", "Ce qui manque")
                if any((avant[k] or "") != (apres[k] or "") for k in champs):
                    contenu_c = BASE.lire_client(avant["id"])
                    v = contenu_c.setdefault("veille", {})
                    v["statut"] = apres["Statut des infos"] or ""
                    v["mots_cles"] = veille.mots_cles(apres["Mots-clés de veille"] or "")
                    v["manque"] = apres["Ce qui manque"] or ""
                    BASE.enregistrer_client(avant["id"], contenu_c, QUI)
            st.caption(":material/edit: Statut, mots-clés et « ce qui manque » se modifient directement dans le tableau. "
                       "Le détail (CA, références, assurances…) est dans l'onglet « Fiche client ».")
            st.divider()
            entete("folder_copy", "Dossiers d'un client")
            choix_cd = st.selectbox("Client", [None] + [l["id"] for l in lignes_c], key="cd_client",
                                    format_func=lambda x: "— Choisir —" if x is None else
                                    next(l["Client"] for l in lignes_c if l["id"] == x))
            if choix_cd:
                dossiers_cd = BASE.dossiers(choix_cd)
                if not dossiers_cd:
                    st.caption("Aucun dossier pour ce client.")
                for d in dossiers_cd:
                    a, b = st.columns([5, 1])
                    a.markdown(f"**{d['nom']}** · {d['statut']} · {d['date_limite'] or '—'}")
                    b.button("Ouvrir", key=f"cd_o_{d['id']}", on_click=ouvrir_dossier_cb,
                             args=(choix_cd, d["id"], True))
                st.button("Nouveau dossier pour ce client", icon=":material/create_new_folder:",
                          on_click=lambda c=choix_cd: st.session_state.update(nd_client=c, espace="mp"))



# ---------- Coffre de documents des clients ----------
if t_documents is not None:
    with t_documents:
        entete("lock", "Coffre de documents")
        st.caption("Dépose les pièces de chaque client avec leur date de fin de validité. L'accueil t'alerte "
                   f"{coffre.ALERTE_JOURS} jours avant l'expiration, et le client passe en « Complet » quand toutes "
                   "les pièces obligatoires sont valables (" + ", ".join(coffre.OBLIGATOIRES) + ").")
        noms_doc = {c["id"]: c["nom"] for c in clients_et_contenus()}
        if not noms_doc:
            st.info("Importe d'abord tes clients (onglet Clients).", icon=":material/info:")
        else:
            cid_doc = st.selectbox("Client", list(noms_doc), key="coffre_client", format_func=lambda x: noms_doc[x])
            contenu_doc = BASE.lire_client(cid_doc)
            pieces_doc = contenu_doc.get("coffre") or []

            with st.container(border=True):
                st.markdown("**:material/note_add: Ajouter un document**")
                c1, c2 = st.columns(2)
                type_doc = c1.selectbox("Type", list(coffre.TYPES), key="coffre_type")
                fichier_doc = c2.file_uploader("Fichier (PDF ou photo)", type=["pdf", "png", "jpg", "jpeg"],
                                               key=f"coffre_fichier_{st.session_state.get('coffre_n', 0)}")
                d1, d2 = st.columns(2)
                date_doc = d1.date_input("Date du document", value=None, format="DD/MM/YYYY", key="coffre_date")
                fin_auto = coffre.fin_proposee(type_doc, date_doc)
                fin_doc = d2.date_input("Valable jusqu'au", value=fin_auto, format="DD/MM/YYYY",
                                        key=f"coffre_fin_{type_doc}_{date_doc}",
                                        help=coffre.TYPES[type_doc][2] or "Laisse vide s'il n'y a pas de date de fin.")
                if st.button("Ajouter au coffre", icon=":material/lock:", type="primary", disabled=not fichier_doc):
                    donnees = fichier_doc.getvalue()
                    if len(donnees) > coffre.TAILLE_MAX:
                        st.error("Fichier trop lourd (10 Mo maximum).")
                    else:
                        piece = coffre.nouvelle_piece(type_doc, fichier_doc.name, date_doc, fin_doc, QUI)
                        BASE.ecrire_parametre(f"coffre_{piece['id']}",
                                              {"nom": fichier_doc.name, "b64": base64.b64encode(donnees).decode()}, QUI)
                        pieces_doc.append(piece)
                        contenu_doc["coffre"] = pieces_doc
                        contenu_doc.setdefault("veille", {})["statut"] = coffre.statut_client(pieces_doc)
                        BASE.enregistrer_client(cid_doc, contenu_doc, QUI)
                        st.session_state.coffre_n = st.session_state.get("coffre_n", 0) + 1
                        st.rerun()

            manque_doc = coffre.manquants(pieces_doc)
            if manque_doc:
                st.warning("Pièces obligatoires manquantes ou expirées : " + ", ".join(manque_doc) + ".",
                           icon=":material/assignment_late:")
            elif pieces_doc:
                st.success("Toutes les pièces obligatoires sont valables : client « Complet ».",
                           icon=":material/verified:")
            couleurs_etat = {"Valable": "green", "Expire bientôt": "orange", "Expiré": "red", "Sans date de fin": "gray"}
            for piece in sorted(pieces_doc, key=lambda p: (p["type"], p.get("fin", "")), reverse=True):
                e = coffre.etat(piece)
                j_p = coffre.jours_restants(piece)
                with st.container(border=True):
                    g, m, d = st.columns([5, 2, 2])
                    g.markdown(f"**{piece['type']}**  \n:{couleurs_etat[e]}[{e}"
                               + (f" · {j_p} j" if j_p is not None and j_p >= 0 else "") + "]"
                               + (f" · fin le {coffre.date_fr(piece['fin'])}" if piece.get("fin") else "")
                               + f"  \n:gray[{piece['fichier']} · ajouté le {piece['ajoute_le']} par {piece['par']}]")
                    if m.button("Télécharger", icon=":material/download:", key=f"coffre_dl_{piece['id']}"):
                        st.session_state[f"coffre_ouvert_{piece['id']}"] = True
                    if st.session_state.get(f"coffre_ouvert_{piece['id']}"):
                        stocke = BASE.lire_parametre(f"coffre_{piece['id']}") or {}
                        if stocke.get("b64"):
                            m.download_button("Enregistrer", data=base64.b64decode(stocke["b64"]),
                                              file_name=stocke.get("nom", piece["fichier"]), key=f"coffre_dl2_{piece['id']}")
                    if d.button("Supprimer", icon=":material/delete:", key=f"coffre_del_{piece['id']}"):
                        BASE.supprimer_parametre(f"coffre_{piece['id']}", QUI)
                        contenu_doc["coffre"] = [p for p in pieces_doc if p["id"] != piece["id"]]
                        contenu_doc.setdefault("veille", {})["statut"] = coffre.statut_client(contenu_doc["coffre"])
                        BASE.enregistrer_client(cid_doc, contenu_doc, QUI)
                        st.rerun()


# ---------- Suivi d'un dossier de A à Z ----------
def creer_dossier_existant_cb():
    ss = st.session_state
    cid_e, nom_e = ss.get("ex_client"), (ss.get("ex_nom") or "").strip()
    if not (cid_e and nom_e):
        ss.msg_existant = "Choisis le client et donne un nom au dossier."
        return
    s_e = suivi.vide()
    s_e.update(acheteur=ss.get("ex_acheteur", ""), reference=ss.get("ex_reference", ""),
               plateforme=ss.get("ex_plateforme", ""), montant=ss.get("ex_montant", ""),
               prochaine_action=ss.get("ex_action", ""),
               echeance=ss["ex_echeance"].isoformat() if ss.get("ex_echeance") else "")
    if ss.get("ex_depot"):
        s_e["etapes"]["Dossier déposé"] = ss["ex_depot"].isoformat()
    did_e = BASE.creer_dossier(cid_e, nom_e, QUI)
    contenu_e = json.loads(exporter_dossier({"suivi": s_e}, nom_e).decode("utf-8"))
    contenu_e.pop("enregistre_le", None)
    BASE.enregistrer_dossier(cid_e, did_e, contenu_e, QUI)
    BASE.maj_suivi(did_e, ss.get("ex_statut") or "Déposé",
                   ss["ex_limite"].strftime("%d/%m/%Y") if ss.get("ex_limite") else "", QUI)
    ss.client_choisi, ss.dossier_choisi = cid_e, did_e
    for k in ("ex_nom", "ex_acheteur", "ex_reference", "ex_plateforme", "ex_montant", "ex_action"):
        ss[k] = ""
    ss.msg_existant = ""


if t_suivi is not None:
    with t_suivi:
        if not (client_id and dossier_id):
            entete("add_task", "Ajouter un dossier déjà en cours")
            st.caption("Pour suivre un dossier préparé hors de l'appli (ex. EDM déposé le 15/11). "
                       "Sinon, choisis un dossier dans le menu de gauche pour voir son suivi.")
            noms_ex = {c["id"]: c["nom"] for c in BASE.clients()}
            e1, e2 = st.columns(2)
            e1.selectbox("Client", [None] + list(noms_ex), key="ex_client",
                         format_func=lambda x: "— Choisir —" if x is None else noms_ex[x])
            e2.text_input("Nom du dossier", key="ex_nom", placeholder="ex. EDM – Réseaux BT phase 2")
            e3, e4 = st.columns(2)
            e3.text_input("Acheteur", key="ex_acheteur")
            e4.text_input("Référence de la consultation", key="ex_reference")
            e5, e6 = st.columns(2)
            e5.text_input("Plateforme de dépôt", key="ex_plateforme", placeholder="ex. AWS (marches-publics.info)")
            e6.text_input("Montant estimé", key="ex_montant")
            e7, e8, e9 = st.columns(3)
            e7.selectbox("Statut", STATUTS_DOSSIER, index=STATUTS_DOSSIER.index("Déposé"), key="ex_statut")
            e8.date_input("Date limite", value=None, format="DD/MM/YYYY", key="ex_limite")
            e9.date_input("Déposé le", value=None, format="DD/MM/YYYY", key="ex_depot")
            e10, e11 = st.columns([2, 1])
            e10.text_input("Prochaine action", key="ex_action", placeholder="ex. Envoyer les attestations d'assurance")
            e11.date_input("Pour le", value=None, format="DD/MM/YYYY", key="ex_echeance")
            st.button("Créer le dossier et son suivi", icon=":material/add_task:", type="primary",
                      on_click=creer_dossier_existant_cb)
            if st.session_state.get("msg_existant"):
                st.warning(st.session_state.msg_existant)
        else:
            s_d = suivi.completer(st.session_state.suivi)
            ligne_d = next((d for d in BASE.dossiers(client_id) if d["id"] == dossier_id), None)
            faites, total, derniere = suivi.avancement(s_d)
            entete("timeline", f"Suivi : {noms_dossiers.get(dossier_id, '')}")
            st.progress(faites / total, text=f"{faites}/{total} étapes" + (f" · dernière : {derniere}" if derniere else ""))

            with st.container(border=True):
                st.markdown("**:material/info: Informations clés**")
                i1, i2 = st.columns(2)
                s_d["acheteur"] = i1.text_input("Acheteur", value=s_d["acheteur"], key=f"sv_ach_{dossier_id}")
                s_d["reference"] = i2.text_input("Référence", value=s_d["reference"], key=f"sv_ref_{dossier_id}")
                i3, i4 = st.columns(2)
                s_d["plateforme"] = i3.text_input("Plateforme", value=s_d["plateforme"], key=f"sv_pla_{dossier_id}")
                s_d["montant"] = i4.text_input("Montant estimé", value=s_d["montant"], key=f"sv_mon_{dossier_id}")
                if ligne_d:
                    i5, i6 = st.columns(2)
                    statut_d = i5.selectbox("Statut", STATUTS_DOSSIER, index=STATUTS_DOSSIER.index(ligne_d["statut"])
                                            if ligne_d["statut"] in STATUTS_DOSSIER else 0, key=f"sv_st_{dossier_id}")
                    limite_d = i6.text_input("Date limite (JJ/MM/AAAA)", value=ligne_d["date_limite"] or "",
                                             key=f"sv_lim_{dossier_id}")
                    if (statut_d, limite_d) != (ligne_d["statut"], ligne_d["date_limite"] or ""):
                        BASE.maj_suivi(dossier_id, statut_d, limite_d, QUI)
                        ligne_d = dict(ligne_d, statut=statut_d, date_limite=limite_d)

            with st.container(border=True):
                st.markdown("**:material/folder_zip: Pièces du dossier**")
                st.caption("Range ici tout le dossier, même déposé hors de l'appli : DCE, pièces déposées, preuves de dépôt, "
                           "courriers. Les pièces administratives peuvent ensuite aller dans le coffre du client, et "
                           "DC1 / DC2 / note de capacités compléter sa fiche.")
                n_pd = st.session_state.get("pd_n", 0)
                q1, q2 = st.columns([1, 2])
                cat_pd = q1.selectbox("Catégorie", suivi.CATEGORIES, key=f"pd_cat_{dossier_id}",
                                      index=1 if (ligne_d and ligne_d["statut"] in ("Déposé", "Gagné", "Perdu")) else 0)
                fichiers_pd = q2.file_uploader("Fichiers", accept_multiple_files=True, key=f"pd_up_{dossier_id}_{n_pd}")
                if st.button("Ranger les fichiers", icon=":material/move_to_inbox:", disabled=not fichiers_pd):
                    barre_pd = st.progress(0.0, text="Rangement des fichiers…")
                    a_ranger = []  # (nom, contenu) ; un ZIP est ouvert et chaque fichier rangé à part
                    for f in fichiers_pd:
                        if f.name.lower().endswith(".zip"):
                            a_ranger += suivi.fichiers_du_zip(f.getvalue())
                        else:
                            a_ranger.append((f.name, f.getvalue()))
                    for n_f, (nom_pd, donnees_pd) in enumerate(a_ranger, start=1):
                        barre_pd.progress(n_f / len(a_ranger), text=f"{n_f}/{len(a_ranger)} : {nom_pd}")
                        piece_pd = suivi.nouvelle_piece_dossier(cat_pd, nom_pd, QUI)
                        if piece_pd["type_coffre"]:
                            # lecture rapide sans OCR : un scan lourd ne doit pas bloquer l'appli
                            texte_pd = suivi.texte_rapide(nom_pd, donnees_pd)
                            d_doc, d_fin = suivi.proposer_dates(piece_pd["type_coffre"], texte_pd)
                            piece_pd.update(date_doc=d_doc.isoformat() if d_doc else "", fin=d_fin.isoformat() if d_fin else "")
                        BASE.ecrire_parametre(f"pdos_{piece_pd['id']}",
                                              {"nom": nom_pd, "b64": base64.b64encode(donnees_pd).decode()}, QUI)
                        s_d.setdefault("pieces", []).append(piece_pd)
                    s_d["journal"].append(suivi.evenement("Note interne", f"{len(a_ranger)} pièce(s) rangée(s) : {cat_pd}",
                                                          date.today(), QUI))
                    st.session_state.pd_n = n_pd + 1

                pieces_pd = s_d.get("pieces") or []
                for cat in suivi.CATEGORIES:
                    de_cat = [p for p in pieces_pd if p["categorie"] == cat]
                    if not de_cat:
                        continue
                    with st.expander(f"{cat} ({len(de_cat)})", icon=":material/folder:"):
                        for p in de_cat:
                            a, b, c = st.columns([5, 2, 1])
                            a.markdown(f"{p['fichier']}  \n:gray[{p['ajoute_le']} · {p['par']}]"
                                       + ("  \n:green[✓ dans le coffre]" if p.get("copie_coffre") else "")
                                       + ("  \n:green[✓ lue pour la fiche]" if p.get("lue_fiche") else ""))
                            if b.button("Télécharger", key=f"pd_dl_{p['id']}", icon=":material/download:"):
                                st.session_state[f"pd_ouvert_{p['id']}"] = True
                            if st.session_state.get(f"pd_ouvert_{p['id']}"):
                                stocke = BASE.lire_parametre(f"pdos_{p['id']}") or {}
                                if stocke.get("b64"):
                                    b.download_button("Enregistrer", data=base64.b64decode(stocke["b64"]),
                                                      file_name=stocke.get("nom", p["fichier"]), key=f"pd_dl2_{p['id']}")
                            if c.button("", key=f"pd_del_{p['id']}", icon=":material/delete:", help="Retirer du dossier"):
                                BASE.supprimer_parametre(f"pdos_{p['id']}", QUI)
                                s_d["pieces"] = [x for x in pieces_pd if x["id"] != p["id"]]
                                pieces_pd = s_d["pieces"]

                # 1) Pièces administratives -> coffre du client
                a_copier = [p for p in pieces_pd if p.get("type_coffre") and not p.get("copie_coffre")]
                if a_copier:
                    st.markdown(f"**:material/lock: Mettre à jour le coffre de {noms_clients.get(client_id, '')}** "
                                f"({len(a_copier)} pièce(s) administrative(s))")
                    st.caption("Type et dates proposés d'après le fichier : vérifie-les avant de copier.")
                    for p in a_copier:
                        k1, k2, k3, k4 = st.columns([3, 2, 2, 1])
                        p["type_coffre"] = k1.selectbox(p["fichier"], list(coffre.TYPES), key=f"pc_t_{p['id']}",
                                                        index=list(coffre.TYPES).index(p["type_coffre"]))
                        dd = k2.date_input("Date", value=date.fromisoformat(p["date_doc"]) if p.get("date_doc") else None,
                                           format="DD/MM/YYYY", key=f"pc_d_{p['id']}")
                        df_ = k3.date_input("Valable jusqu'au", value=date.fromisoformat(p["fin"]) if p.get("fin") else None,
                                            format="DD/MM/YYYY", key=f"pc_f_{p['id']}")
                        p["date_doc"], p["fin"] = (dd.isoformat() if dd else ""), (df_.isoformat() if df_ else "")
                        p["a_copier"] = k4.checkbox("Copier", value=True, key=f"pc_c_{p['id']}")
                    if st.button("Copier dans le coffre du client", icon=":material/lock:", type="primary"):
                        contenu_cc = BASE.lire_client(client_id)
                        for p in a_copier:
                            if not p.get("a_copier"):
                                continue
                            stocke = BASE.lire_parametre(f"pdos_{p['id']}") or {}
                            piece_c = coffre.nouvelle_piece(p["type_coffre"], p["fichier"],
                                                            date.fromisoformat(p["date_doc"]) if p["date_doc"] else None,
                                                            date.fromisoformat(p["fin"]) if p["fin"] else None, QUI)
                            BASE.ecrire_parametre(f"coffre_{piece_c['id']}", stocke, QUI)
                            contenu_cc.setdefault("coffre", []).append(piece_c)
                            p["copie_coffre"] = True
                        contenu_cc.setdefault("veille", {})["statut"] = coffre.statut_client(contenu_cc["coffre"])
                        BASE.enregistrer_client(client_id, contenu_cc, QUI)
                        s_d["journal"].append(suivi.evenement("Note interne", "Pièces administratives copiées dans le "
                                                              "coffre du client", date.today(), QUI))

                # 2) DC1, DC2, note de capacités… -> fiche client
                a_lire = [p for p in pieces_pd if p.get("pour_fiche") and not p.get("lue_fiche")]
                if a_lire:
                    if st.button(f"Compléter la fiche client avec {len(a_lire)} pièce(s) (DC1, DC2, note…)",
                                 icon=":material/auto_awesome:", disabled=not cle):
                        textes_f = []
                        for p in a_lire:
                            stocke = BASE.lire_parametre(f"pdos_{p['id']}") or {}
                            try:
                                textes_f += [f"===== {x.nom} =====\n{x.texte}" for x in
                                             lire_fichier(stocke.get("nom", p["fichier"]), base64.b64decode(stocke.get("b64", "")))]
                            except Exception:
                                pass
                        with st.spinner("Mistral complète la fiche client…"):
                            reponse_f = lancer(fiche_client.P10_EXTRACTION_CLIENT.format(
                                identite=fiche_client.format_identite_json(), documents="\n\n".join(textes_f)[:150_000]),
                                "Fiche client depuis le dossier")
                        if reponse_f:
                            try:
                                struct_f = st.session_state.get("fiche_structure") or fiche_client.structure_vide()
                                struct_f, ajouts_f = fiche_client.fusionner(struct_f, fiche_client.depuis_json(reponse_f))
                                st.session_state.fiche_structure = struct_f
                                st.session_state.fiche_version = st.session_state.get("fiche_version", 0) + 1
                                for p in a_lire:
                                    p["lue_fiche"] = True
                                st.success(f"{ajouts_f} information(s) ajoutée(s) à la fiche client (cases vides seulement). "
                                           "Vérifie-les dans Clients → Fiche client.", icon=":material/check_circle:")
                            except ValueError as exc:
                                st.error(str(exc))

                # 3) Réanalyser le DCE rangé
                dce_pd = [p for p in pieces_pd if p["categorie"] == "DCE reçu"]
                if dce_pd and st.button("Analyser ce DCE (l'envoyer dans 1. Analyser)", icon=":material/search:"):
                    lus_dce = []
                    for p in dce_pd:
                        stocke = BASE.lire_parametre(f"pdos_{p['id']}") or {}
                        try:
                            lus_dce.extend(lire_fichier(stocke.get("nom", p["fichier"]), base64.b64decode(stocke.get("b64", ""))))
                        except Exception:
                            pass
                    for x in lus_dce:
                        x.type = "Plan" if getattr(x, "est_plan", False) else deviner_type(x.nom)
                    lus_dce.sort(key=lambda x: ORDRE_PIECES.index(x.type))
                    st.session_state.pieces = lus_dce
                    st.success(f"{len(lus_dce)} pièce(s) envoyée(s) dans 1. Analyser → Import du DCE.", icon=":material/check:")

            with st.container(border=True):
                st.markdown("**:material/flag: Prochaine action**")
                p1, p2 = st.columns([2, 1])
                s_d["prochaine_action"] = p1.text_input("Quoi", value=s_d["prochaine_action"], key=f"sv_act_{dossier_id}")
                ech = p2.date_input("Pour le", value=date.fromisoformat(s_d["echeance"]) if s_d["echeance"] else None,
                                    format="DD/MM/YYYY", key=f"sv_ech_{dossier_id}")
                s_d["echeance"] = ech.isoformat() if ech else ""

            with st.container(border=True):
                st.markdown("**:material/checklist: Étapes**")
                for etape in suivi.ETAPES:
                    c_e, d_e = st.columns([3, 2])
                    fait = c_e.checkbox(etape, value=bool(s_d["etapes"].get(etape)), key=f"sv_et_{dossier_id}_{etape}")
                    if fait:
                        jour = d_e.date_input("Le", value=date.fromisoformat(s_d["etapes"][etape]) if s_d["etapes"].get(etape)
                                              else date.today(), format="DD/MM/YYYY", label_visibility="collapsed",
                                              key=f"sv_dt_{dossier_id}_{etape}")
                        nouveau = etape not in s_d["etapes"]
                        s_d["etapes"][etape] = (jour or date.today()).isoformat()
                        if nouveau and ligne_d:
                            statut_n = suivi.statut_apres(ligne_d["statut"], etape)
                            if statut_n != ligne_d["statut"]:
                                BASE.maj_suivi(dossier_id, statut_n, ligne_d["date_limite"] or "", QUI)
                                ligne_d = dict(ligne_d, statut=statut_n)
                    else:
                        s_d["etapes"].pop(etape, None)

            with st.container(border=True):
                st.markdown("**:material/forum: Journal du dossier**")
                j1, j2 = st.columns([2, 1])
                type_ev = j1.selectbox("Type", suivi.TYPES_EVENEMENT, key=f"sv_tev_{dossier_id}")
                jour_ev = j2.date_input("Date", value=date.today(), format="DD/MM/YYYY", key=f"sv_jev_{dossier_id}")
                n_ev = st.session_state.get("sv_n", 0)
                texte_ev = st.text_area("Ce qui s'est passé", key=f"sv_txt_{dossier_id}_{n_ev}", height=80,
                                        placeholder="ex. EDM demande les attestations d'assurance avant le 04/12 16h30")
                fichier_ev = st.file_uploader("Pièce jointe (facultatif)", key=f"sv_fic_{dossier_id}_{n_ev}")
                if st.button("Ajouter au journal", icon=":material/post_add:", disabled=not texte_ev.strip()):
                    ev = suivi.evenement(type_ev, texte_ev, jour_ev or date.today(), QUI,
                                         fichier_ev.name if fichier_ev else "")
                    if fichier_ev:
                        BASE.ecrire_parametre(f"suivi_{ev['id']}", {"nom": fichier_ev.name,
                                              "b64": base64.b64encode(fichier_ev.getvalue()).decode()}, QUI)
                    s_d["journal"].append(ev)
                    st.session_state.sv_n = n_ev + 1
                for ev in sorted(s_d["journal"], key=lambda e: (e["date"], e["saisi_le"]), reverse=True):
                    st.markdown(f"**{suivi.date_fr(ev['date'])}** · {ev['type']} — {ev['texte']}"
                                + (f"  \n:material/attach_file: {ev['fichier']}" if ev["fichier"] else "")
                                + f"  \n:gray[{ev['par']}]")
                    if ev["fichier"] and st.button("Télécharger la pièce", key=f"sv_dl_{ev['id']}",
                                                   icon=":material/download:"):
                        stocke = BASE.lire_parametre(f"suivi_{ev['id']}") or {}
                        if stocke.get("b64"):
                            st.download_button("Enregistrer", data=base64.b64decode(stocke["b64"]),
                                               file_name=stocke.get("nom", ev["fichier"]), key=f"sv_dl2_{ev['id']}")
            st.session_state.suivi = s_d


# ---------- Veille : journal d'annonces -> avis -> clients concernés ----------
# ---------- Marchés publics : liste des dossiers (ouvrir, créer, rattacher) ----------
if t_mp_dossiers is not None:
    with t_mp_dossiers:
        clients_nd = {c["id"]: c["nom"] for c in BASE.clients()}
        with st.expander("Nouveau dossier", icon=":material/create_new_folder:", expanded=not BASE.dossiers()):
            n1, n2 = st.columns(2)
            n1.selectbox("Client", [None, "__nouveau__"] + list(clients_nd), key="nd_client",
                         format_func=lambda x: "— Choisir —" if x is None else (
                             "➕ Nouveau client…" if x == "__nouveau__" else clients_nd[x]))
            if st.session_state.get("nd_client") == "__nouveau__":
                n1.text_input("Nom du nouveau client", key="nd_nouveau_client")
            n2.text_input("Nom du dossier", key="nd_nom", placeholder="ex. GIP CARIF OREF – Formation lot 2")
            st.button("Créer et ouvrir", icon=":material/add:", type="primary", on_click=nouveau_dossier_cb)
            if st.session_state.get("msg_nd"):
                st.warning(st.session_state.msg_nd)

        tous_md = BASE.dossiers()
        f1, f2 = st.columns(2)
        filtre_c = f1.selectbox("Client", [None] + list(clients_nd), key="md_client",
                                format_func=lambda x: "Tous les clients" if x is None else clients_nd[x])
        filtre_s = f2.multiselect("Statut", STATUTS_DOSSIER, key="md_statut",
                                  placeholder="Tous les statuts")
        vus = [d for d in tous_md if (not filtre_c or d["client_id"] == filtre_c)
               and (not filtre_s or d["statut"] in filtre_s)]

        def tri_md(d):
            lim = pilotage.lire_date(d["date_limite"])
            fini = d["statut"] in ("Gagné", "Perdu", "No-go", "Abandonné")
            return (fini, lim is None, lim or date.max)

        st.caption(f"{len(vus)} dossier(s) · triés par date limite, les dossiers terminés en dernier.")
        for d in sorted(vus, key=tri_md):
            lim = pilotage.lire_date(d["date_limite"])
            j_md = None if lim is None else (lim - date.today()).days
            ouvert = d["id"] == dossier_id
            with st.container(border=True):
                a, b = st.columns([5, 1])
                delai_md = "" if j_md is None or d["statut"] in ("Gagné", "Perdu", "No-go", "Abandonné", "Déposé") else (
                    " · :red[dépassée]" if j_md < 0 else f" · **J-{j_md}**")
                a.markdown(("📂 " if ouvert else "") + f"**{d['nom']}**  \n:material/apartment: {d['client']} · "
                           f"{d['statut']} · {d['date_limite'] or 'date limite ?'}{delai_md}")
                if ouvert:
                    b.button("Fermer", key=f"md_f_{d['id']}", on_click=fermer_dossier_cb)
                else:
                    b.button("Ouvrir", key=f"md_o_{d['id']}", type="primary", on_click=ouvrir_dossier_cb,
                             args=(d["client_id"], d["id"]))


if t_mp_gestion is not None:
    with t_mp_gestion:
        clients_nd = {c["id"]: c["nom"] for c in BASE.clients()}
        with st.expander("Dossier ouvert : renommer ou rattacher à un autre client", icon=":material/edit:"):
            r1, r2 = st.columns(2)
            r1.text_input("Nouveau nom", key=f"rn_{dossier_id}",
                          value=noms_dossiers.get(dossier_id, "").split(" · ")[0])
            r1.button("Renommer", icon=":material/edit:", on_click=renommer_dossier_cb, args=(dossier_id,))
            r2.selectbox("Client du dossier", list(clients_nd), key=f"cc_{dossier_id}",
                         index=list(clients_nd).index(client_id), format_func=lambda x: clients_nd[x])
            r2.button("Rattacher à ce client", icon=":material/swap_horiz:", on_click=changer_client_cb,
                      args=(dossier_id,))



# ---------- Marchés publics → Suivi : tous les dossiers ----------
if t_suivi_liste is not None:
    with t_suivi_liste:
        entete("timeline", "Suivi de tous les dossiers")
        tous_sl = BASE.dossiers()
        if not tous_sl:
            st.info("Aucun dossier. Crée-le dans Dossiers, ou ajoute ci-dessous un dossier déjà en cours.",
                    icon=":material/info:")
        filtre_sl = st.multiselect("Statut", STATUTS_DOSSIER, key="sl_statut", placeholder="Tous les statuts")
        for d in sorted([d for d in tous_sl if not filtre_sl or d["statut"] in filtre_sl],
                        key=lambda d: (d["statut"] in ("Gagné", "Perdu", "No-go", "Abandonné"),
                                       pilotage.lire_date(d["date_limite"]) or date.max)):
            try:
                s_sl = suivi.completer((BASE.lire_dossier(d["client_id"], d["id"]) or {}).get("suivi"))
            except Exception:
                s_sl = suivi.vide()
            fait_sl, total_sl, der_sl = suivi.avancement(s_sl)
            with st.container(border=True):
                a, b = st.columns([5, 1])
                a.markdown(f"**{d['nom']}**  \n:material/apartment: {d['client']} · {d['statut']}"
                           + (f" · limite {d['date_limite']}" if d["date_limite"] else "")
                           + (f"  \n:material/checklist: {der_sl} ({fait_sl}/{total_sl})" if der_sl else "")
                           + (f"  \n:material/flag: {s_sl['prochaine_action']}"
                              + (f" ({suivi.date_fr(s_sl['echeance'])})" if s_sl["echeance"] else "")
                              if s_sl["prochaine_action"] else ""))
                b.button("Voir", key=f"sl_o_{d['id']}", type="primary", on_click=ouvrir_dossier_cb,
                         args=(d["client_id"], d["id"]))
        st.divider()


if t_veille is not None:
    with t_veille:
        entete("radar", "Analyser un journal d'annonces")
        st.caption("Dépose le PDF du jour (France-Mayotte Matin ou autre). L'appli garde les pages d'annonces, l'IA en "
                   "extrait les avis de marchés, puis chaque avis est comparé aux mots-clés des clients.")
        journaux = st.file_uploader("Journal (PDF)", type=["pdf"], accept_multiple_files=True, key="veille_pdf")
        if journaux and st.button("Analyser", icon=":material/search:", type="primary", disabled=not cle):
            enregistres = BASE.lire_parametre("veille_avis", []) or []
            for j in journaux:
                pages_j = veille.pages_annonces(j.getvalue())
                if not pages_j:
                    st.warning(f"{j.name} : aucune page d'annonces de marchés trouvée.", icon=":material/search_off:")
                    continue
                with st.spinner(f"Mistral lit les annonces de {j.name} ({len(pages_j)} page(s))…"):
                    reponse_v = lancer(veille.prompt_extraction(pages_j), "Veille")
                if reponse_v is None:
                    continue
                avis_j = veille.lire_reponse(reponse_v)
                enregistres, ajout_v = veille.fusionner(enregistres, avis_j, j.name)
                st.success(f"{j.name} : {len(avis_j)} avis trouvé(s), {ajout_v} nouveau(x).", icon=":material/check:")
            BASE.ecrire_parametre("veille_avis", enregistres, QUI)

        entete("travel_explore", "Annonces en ligne")
        st.caption("BOAMP : avis français (données ouvertes de l'État), y compris ceux repris de PLACE et des profils "
                   "d'acheteurs. TED : avis européens (gros marchés) exécutés à Mayotte. Gratuit, sans compte.")
        b_boamp, b_ted = st.columns(2)
        if b_ted.button("Récupérer les avis TED (Europe) – Mayotte", icon=":material/public:"):
            try:
                with st.spinner("Lecture de TED…"):
                    avis_ted = veille_ted.avis_ted("FRY50")
                enregistres = BASE.lire_parametre("veille_avis", []) or []
                enregistres, ajout_t = veille.fusionner(enregistres, avis_ted, "TED")
                BASE.ecrire_parametre("veille_avis", enregistres, QUI)
                st.success(f"TED : {len(avis_ted)} avis ouverts, {ajout_t} nouveau(x).", icon=":material/check:")
            except veille_ted.TedErreur as exc:
                st.error(str(exc), icon=":material/cloud_off:")
        with st.expander("Ajouter un avis à la main (alerte AWS, marches-securises, PLACE…)", icon=":material/edit_note:"):
            st.caption("Colle le texte d'un avis ou d'une alerte reçue par e-mail : l'IA le met au format de la veille.")
            texte_avis = st.text_area("Texte de l'avis", key="veille_colle", height=160)
            if st.button("Ajouter à la veille", icon=":material/add:", disabled=not (texte_avis.strip() and cle)):
                reponse_c = lancer(veille.avis_depuis_texte(texte_avis[:20000]), "Veille (saisie)")
                if reponse_c is not None:
                    avis_c = veille.lire_reponse(reponse_c)
                    enregistres = BASE.lire_parametre("veille_avis", []) or []
                    enregistres, ajout_c = veille.fusionner(enregistres, avis_c, "Saisie manuelle")
                    BASE.ecrire_parametre("veille_avis", enregistres, QUI)
                    st.success(f"{len(avis_c)} avis lu(s), {ajout_c} ajouté(s).", icon=":material/check:")
        if b_boamp.button("Récupérer les avis BOAMP – Mayotte", icon=":material/cloud_download:"):
            try:
                with st.spinner("Lecture du BOAMP…"):
                    avis_web = veille_en_ligne.avis_boamp("976")
                enregistres = BASE.lire_parametre("veille_avis", []) or []
                enregistres, ajout_w = veille.fusionner(enregistres, avis_web, "BOAMP")
                BASE.ecrire_parametre("veille_avis", enregistres, QUI)
                st.success(f"BOAMP : {len(avis_web)} avis ouverts, {ajout_w} nouveau(x).", icon=":material/check:")
            except veille_en_ligne.VeilleErreur as exc:
                st.error(str(exc), icon=":material/cloud_off:")

        entete("list_alt", "Avis à étudier")
        avis_tous = BASE.lire_parametre("veille_avis", []) or []
        if not avis_tous:
            st.info("Aucun avis pour l'instant.", icon=":material/inbox:")
        else:
            veille.rapprocher(avis_tous, clients_pour_veille())
            noms_filtre = {c["id"]: c["nom"] for c in BASE.clients()}
            f1, f2, f3 = st.columns([3, 2, 2])
            LIBELLES_F = {"jour": "Veille du jour", "retenus": "⭐ Retenus", "prio": "🎯 Prioritaires (règle du pôle)",
                          None: "Tous les avis", "aucun": "Avis avec au moins un client"}
            filtre_client = f1.selectbox("Afficher", ["jour", "retenus", "prio", None, "aucun"] + list(noms_filtre),
                                         key="veille_filtre_client",
                                         format_func=lambda x: LIBELLES_F.get(x) or noms_filtre.get(x, x))
            delai_min = f2.number_input("Délai minimum (jours)", min_value=0, max_value=60, value=veille.DELAI_MINI, step=1,
                                        key="veille_delai", help="Masque les avis trop proches de leur date limite "
                                                                 "pour y répondre sérieusement.")
            voir_ecartes = f3.toggle("Afficher les avis écartés et expirés", key="veille_tout")

            def garder(a) -> bool:
                if filtre_client == "retenus":
                    return a.get("statut") == "Retenu"
                j_a = veille.jours_restants(a)
                if not voir_ecartes and (a.get("statut") == "Écarté" or (j_a is not None and j_a < delai_min)):
                    return False
                if filtre_client == "jour":
                    return a.get("ajoute_le") == date.today().strftime("%d/%m/%Y")
                if filtre_client == "retenus":
                    return a.get("statut") == "Retenu"
                if filtre_client == "prio":
                    return a.get("prioritaire", False)
                if filtre_client == "aucun":
                    return bool(a["clients"])
                if filtre_client:
                    return any(c["client_id"] == filtre_client for c in a["clients"])
                return True

            a_afficher = [(i, a) for i, a in enumerate(avis_tous) if garder(a)]
            a_afficher.sort(key=lambda x: (not x[1].get("prioritaire"), not x[1]["clients"], veille.jours_restants(x[1]) is None,
                                           veille.jours_restants(x[1]) or 0))
            cartes([("article", "Avis à suivre", len(a_afficher), MARINE),
                    ("person_check", "Avec un client", sum(1 for _, a in a_afficher if a["clients"]), VERT),
                    ("timer", "Moins de 10 jours", sum(1 for _, a in a_afficher
                                                        if 0 <= (veille.jours_restants(a) or 99) < 10), ORANGE)],
                   petite=True)
            noms_cl = {c["id"]: c["nom"] for c in BASE.clients()}
            modifie_v = False
            limite_v = st.session_state.get("veille_limite", 20)
            for i, a in a_afficher[:limite_v]:
                j_r = veille.jours_restants(a)
                delai = "" if j_r is None else (" · :red[expiré]" if j_r < 0 else f" · **J-{j_r}**")
                with st.container(border=True):
                    st.markdown(("⭐ " if a.get("statut") == "Retenu" else "") + ("🎯 " if a.get("prioritaire") else "")
                                + f"**{a['intitule'] or 'Sans intitulé'}**  \n"
                                f":material/account_balance: {a['acheteur']}"
                                f" · {a['type']} · :material/event: {a['date_limite'] or 'date limite ?'}{delai}")
                    details = [x for x in (f"Montant : {a['montant']}" if a["montant"] else "",
                                           f"DCE : {a['plateforme']}" if a["plateforme"] else "",
                                           f"Réf. {a['reference']}" if a["reference"] else "",
                                           f"Publié le {a['parution']}" if a.get("parution") else "",
                                           f"Source : {a.get('source', '')}" + (f" p. {a['page']}" if a.get("page") else ""))
                               if x]
                    st.caption(" · ".join(details))
                    if a["description"]:
                        st.markdown(a["description"])
                    if a["clients"]:
                        def coche(v):
                            return "✅" if v else ("❔" if v is None else "❌")
                        for c in a["clients"]:
                            k = c["criteres"]
                            st.markdown(f"{'🎯' if c['prioritaire'] else ':material/person_check:'} **{c['client']}** "
                                        f"({', '.join(c['mots'])}) — {coche(k['pret'])} client prêt · "
                                        f"{coche(k['delai'])} ≥ {veille.DELAI_MINI} jours · {coche(k['montant'])} montant "
                                        f"absorbable")
                    else:
                        st.caption(":material/person_off: Aucun client ne correspond à ces mots-clés.")
                    if a.get("statut") == "Dossier créé":
                        st.success(f"Dossier créé pour {a.get('dossier_client', '')}.", icon=":material/folder:")
                    elif a.get("statut") != "Écarté":
                        col_c, col_b1, col_b3, col_b2 = st.columns([3, 2, 1, 1])
                        if a.get("statut") == "Retenu":
                            if col_b3.button("Retiré", icon=":material/star_border:", key=f"veille_ret_{i}",
                                             help="Ne plus retenir cet avis"):
                                a["statut"] = "Nouveau"
                                modifie_v = True
                        elif col_b3.button("Retenir", icon=":material/star:", key=f"veille_ret_{i}"):
                            a["statut"] = "Retenu"
                            modifie_v = True
                        trouves_ids = [c["client_id"] for c in a["clients"]]
                        proposes = trouves_ids + ([] if trouves_ids else [None]) + [c for c in noms_cl
                                                                                    if c not in trouves_ids]
                        choix_c = col_c.selectbox("Client", proposes, key=f"veille_cl_{i}", label_visibility="collapsed",
                                                  format_func=lambda x: "— Choisir un client —" if x is None
                                                  else noms_cl.get(x, x))
                        if col_b1.button("Créer le dossier", icon=":material/create_new_folder:", key=f"veille_go_{i}",
                                         disabled=not choix_c) and choix_c:
                            nouveau = BASE.creer_dossier(choix_c, (a["intitule"] or a["acheteur"])[:80], QUI)
                            d_lim = veille.date_limite(a)
                            if d_lim:
                                BASE.maj_suivi(nouveau, STATUTS_DOSSIER[0], d_lim.strftime("%d/%m/%Y"), QUI)
                            a.update(statut="Dossier créé", dossier_client=noms_cl.get(choix_c, ""))
                            modifie_v = True
                        if col_b2.button("Écarter", icon=":material/block:", key=f"veille_non_{i}"):
                            a["statut"] = "Écarté"
                            modifie_v = True
                    else:
                        st.caption(":material/block: Écarté")
            if len(a_afficher) > limite_v and st.button(f"Afficher 20 avis de plus ({len(a_afficher) - limite_v} restants)",
                                                         icon=":material/expand_more:"):
                st.session_state.veille_limite = limite_v + 20
                st.rerun()
            if modifie_v:
                for a in avis_tous:
                    a.pop("clients", None)
                BASE.ecrire_parametre("veille_avis", avis_tous, QUI)
                st.rerun()


def corpus_dce(lisibles_dce: list, budget: int = BUDGET_FICHE_FLASH) -> tuple:
    """Texte des pièces dans la limite du budget. Renvoie (texte, complet)."""
    corpus, total = [], 0
    for p in lisibles_dce:
        reste = budget - total
        if reste <= 0:
            break
        corpus.append(f"===== {p.nom} ({p.type}) =====\n{p.texte[:reste]}")
        total += min(len(p.texte), reste)
    return "\n\n".join(corpus), total < budget


pieces = st.session_state.pieces
lisibles = [p for p in (pieces or []) if p.texte.strip() and getattr(p, "type", "") not in ("Plan", "Photo")]
PROFIL = ""

if t_dossier is not None:
    with t_dossier:
        # ---------- 1. Import ----------
        entete("upload_file", "Importer le DCE")
        fichiers = st.file_uploader("Pièces du DCE", accept_multiple_files=True,
                                    help="PDF, Word, Excel, texte ou ZIP. Plans et photos sont mis de côté.",
                                    type=["pdf", "docx", "xlsx", "txt", "zip", "jpg", "jpeg", "png", "heic",
                                          "dwg", "dxf"])

        if fichiers and st.button("Lire les fichiers", type="primary", icon=":material/auto_stories:"):
            pieces = []
            with st.spinner("Lecture des pièces…"):
                for f in fichiers:
                    pieces.extend(lire_fichier(f.name, f.getvalue()))
            for p in pieces:
                p.type = "Plan" if getattr(p, "est_plan", False) else deviner_type(p.nom)
            pieces.sort(key=lambda p: ORDRE_PIECES.index(p.type))
            st.session_state.pieces = pieces
            st.session_state.fiche_flash = st.session_state.go_no_go = st.session_state.exigences = None
            st.session_state.matrice = None

        pieces = st.session_state.pieces
        if pieces:
            lisibles = [p for p in pieces if p.texte.strip() and p.type not in ("Plan", "Photo")]
            a_part = [p for p in pieces if p.type in ("Plan", "Photo")]
            alertes = sum(1 for p in pieces if p.alertes)
            cartes([("description", "Pièces", len(pieces), TURQUOISE),
                    ("task_alt", "Lues par l'IA", len(lisibles), VERT),
                    ("architecture", "Plans / photos", len(a_part), MARINE),
                    ("warning", "Alertes", alertes, ORANGE if alertes else GRIS)])
            with st.expander("Détail des pièces", icon=":material/list:"):
                st.dataframe(
                    [{"Pièce": p.nom, "Type": p.type, "Caractères": p.nb_caracteres,
                      "Alertes": " ; ".join(p.alertes)} for p in pieces],
                    use_container_width=True, hide_index=True)
            if not lisibles:
                st.error("Aucun texte lisible dans ces pièces.", icon=":material/error:")
                st.stop()


        # ---------- 2. Fiche flash ----------
        if pieces:
            entete("bolt", "Fiche flash")
            if st.button("Générer la fiche flash", icon=":material/bolt:", type="primary"
                         if not st.session_state.fiche_flash else "secondary"):
                documents, complet = corpus_dce(lisibles)
                if not complet:
                    st.info("DCE long : lecture des pièces principales (Avis, RC, CCAP).", icon=":material/info:")
                with st.spinner("Mistral lit le dossier…"):
                    st.session_state.fiche_flash = lancer(P1_FICHE_FLASH.format(documents=documents), "Fiche flash")
            if st.session_state.fiche_flash:
                alerte_inventions(st.session_state.fiche_flash)
                with st.container(border=True):
                    st.markdown(st.session_state.fiche_flash)

        # ---------- Type de marché et temps de traitement ----------
        if pieces:
            entete("category", "Type de marché")
            if st.button("Identifier le type de marché", icon=":material/search:", type="primary"
                         if st.session_state.fiche_flash and not st.session_state.type_marche else "secondary"):
                documents, _ = corpus_dce(lisibles)
                with st.spinner("Mistral identifie le type de marché…"):
                    reponse = lancer(P7_TYPE_MARCHE.format(documents=documents), "Type de marché")
                if reponse:
                    try:
                        st.session_state.type_marche = lire_json(reponse)
                    except ValueError as exc:
                        st.error(str(exc))
            tm = st.session_state.type_marche
            if tm:
                if tm.get("objet"):
                    st.markdown(f"**{tm['objet']}**" + (f"  \n:gray[{tm['sous_type']}]" if tm.get("sous_type") else ""))
                icones_nature = {"Travaux": "construction", "Fournitures": "inventory_2", "Services": "support_agent",
                                 "Prestations intellectuelles": "psychology", "Mixte": "join_inner"}
                v = lambda cle: valeur_courte(tm.get(cle))
                date_affichee = v("date_limite")
                if tm.get("fuseau") and date_affichee != "non trouvé":
                    date_affichee += " · " + str(tm["fuseau"]).replace("heure de ", "")
                cartes([(icones_nature.get(tm.get("nature"), "category"), "Nature", v("nature"), TURQUOISE),
                        ("gavel", "Procédure", str(tm.get("procedure", "—")).replace("Procédure adaptée (MAPA)", "MAPA"),
                         MARINE),
                        ("account_tree", "Forme", v("forme"), BLEU),
                        ("view_module", "Lots", tm.get("nb_lots") or 1, ORANGE)])
                poids = tm.get("poids_technique")
                cartes([("event", "Date limite", date_affichee, ROUGE),
                        ("euro", "Montant estimé", v("montant_estime"), VERT),
                        ("schedule", "Durée", v("duree"), MARINE),
                        ("description", "Mémoire technique", v("memoire_technique"), TURQUOISE),
                        ("balance", "Poids technique", f"{poids} %" if poids is not None else "non trouvé", TURQUOISE),
                        ("receipt_long", "Type de prix", v("type_prix"), BLEU),
                        ("directions_walk", "Visite obligatoire", v("visite_obligatoire"), ORANGE),
                        ("inventory_2", "Échantillons", v("echantillons"), GRIS),
                        ("alt_route", "Variantes", v("variantes"), GRIS),
                        ("handshake", "Négociation", v("negociation"), GRIS)], petite=True)
                if tm.get("heure_paris"):
                    st.caption(f":material/schedule: Soit {tm['heure_paris']} heure de Paris.")
                if tm.get("justification"):
                    with st.expander("Sources", icon=":material/menu_book:"):
                        st.write(tm["justification"])
                        for cle, libelle in (("date_limite", "Date limite"), ("montant_estime", "Montant"),
                                             ("duree", "Durée")):
                            if valeur_courte(tm.get(cle), 10_000) != str(tm.get(cle) or "non trouvé"):
                                st.caption(f"{libelle} : {tm.get(cle)}")

                entete("timer", "Temps de traitement")
                c1, c2 = st.columns(2)
                tm["lots_vises"] = c1.number_input("Lots visés", min_value=1,
                                                   max_value=max(1, int(tm.get("nb_lots") or 1)),
                                                   value=int(tm.get("lots_vises") or 1))
                tm["client_nouveau"] = c2.checkbox("Premier dossier du client", help="Pièces du client à collecter.",
                                                   value=bool(tm.get("client_nouveau")))
                estimation = estimer_charge(tm, tm["lots_vises"], sum(len(p.texte) for p in lisibles),
                                            tm["client_nouveau"])
                tm["estimation"] = {"total": estimation["total"], "niveau": estimation["niveau"]}
                jours = jours_ouvres_restants(tm.get("date_limite"))
                couleur_niveau = {"Simple": VERT, "Moyen": ORANGE, "Complexe": ROUGE}[estimation["niveau"]]
                cartes([("timer", "Charge estimée", f"{estimation['total']:g} h".replace(".", ","), TURQUOISE),
                        ("signal_cellular_alt", "Niveau", estimation["niveau"], couleur_niveau),
                        ("event_available", "Jours ouvrés restants", "?" if jours is None else jours,
                         ROUGE if jours is not None and jours <= 5 else MARINE)])
                if jours is not None and jours <= 2:
                    st.error("Délai très court.", icon=":material/alarm:")
                elif jours is not None and estimation["total"] > jours * 4:
                    st.warning("Délai serré : plus de 4 h de travail par jour restant.", icon=":material/alarm:")
                with st.expander("Détail du calcul", icon=":material/calculate:"):
                    st.dataframe(pd.DataFrame(estimation["postes"], columns=["Poste", "Heures", "Base de calcul"]),
                                 hide_index=True, use_container_width=True)
                    st.caption("Temps de référence indicatifs, à ajuster après les premiers dossiers.")


# ---------- Fiche client structurée ----------
if t_fiche is not None:
    with t_fiche:
        if not client_id:
            st.info("Choisis un client dans le menu de gauche.", icon=":material/apartment:")
        else:
            struct = st.session_state.get("fiche_structure") or fiche_client.structure_vide()
            st.session_state.fiche_structure = struct
            nom_c = noms_clients.get(client_id, "")
            marqueur_f = (client_id, st.session_state.get("fiche_version", 0))
            if st.session_state.get("fiche_marqueur") != marqueur_f:
                st.session_state.fiche_base = copy.deepcopy(struct)
                for k in [k for k in st.session_state if str(k).startswith(("fc_", "fct_"))]:
                    del st.session_state[k]
                st.session_state.fiche_marqueur = marqueur_f
            base_f = st.session_state.fiche_base

            # ---------- Où en est ce client ----------
            with st.container(border=True):
                st.markdown(f"**:material/person_search: Où en est {nom_c}**")
                pieces_oc = (BASE.lire_client(client_id) or {}).get("coffre") or []
                statut_oc = coffre.statut_client(pieces_oc)
                manque_oc = coffre.manquants(pieces_oc)
                bientot_oc = [p for p in pieces_oc if coffre.etat(p) == "Expire bientôt"]
                couleur_oc = {"Complet": "green", "Partiel": "orange"}.get(statut_oc, "red")
                st.markdown(f":material/lock: Documents : :{couleur_oc}[**{statut_oc}**]"
                            + (f" · manquent : {', '.join(manque_oc)}" if manque_oc else "")
                            + (f" · expirent bientôt : {', '.join(p['type'] for p in bientot_oc)}" if bientot_oc else ""))
                dossiers_oc = BASE.dossiers(client_id)
                if not dossiers_oc:
                    st.markdown(":material/folder_off: Aucun dossier pour l'instant.")
                for d in dossiers_oc:
                    try:
                        s_oc = suivi.completer((BASE.lire_dossier(client_id, d["id"]) or {}).get("suivi"))
                    except Exception:
                        s_oc = suivi.vide()
                    fait_oc, total_oc, der_oc = suivi.avancement(s_oc)
                    dernier_ev = max(s_oc["journal"], key=lambda e: (e["date"], e["saisi_le"]), default=None)
                    st.markdown(f":material/folder: **{d['nom']}** · {d['statut']}"
                                + (f" · limite {d['date_limite']}" if d["date_limite"] else "")
                                + (f" · étape : {der_oc} ({fait_oc}/{total_oc})" if der_oc else "")
                                + (f"  \n  ↳ dernier échange {suivi.date_fr(dernier_ev['date'])} : {dernier_ev['texte'][:90]}"
                                   if dernier_ev else "")
                                + (f"  \n  ↳ prochaine action : {s_oc['prochaine_action']}"
                                   + (f" ({suivi.date_fr(s_oc['echeance'])})" if s_oc["echeance"] else "")
                                   if s_oc["prochaine_action"] else ""))
                    st.button("Ouvrir ce dossier", key=f"oc_o_{d['id']}", icon=":material/open_in_new:",
                              on_click=ouvrir_dossier_cb, args=(client_id, d["id"], True))


            scores = fiche_client.completude(struct)
            nature_f = (st.session_state.type_marche or {}).get("nature")
            prio = fiche_client.PRIORITES.get(nature_f, [])
            admin_dispo = sum(1 for l in struct.get("administratif", []) if l.get("Disponible"))
            cartes([("donut_large", "Fiche complète", f"{round(scores['global'] * 100)} %",
                     VERT if scores["global"] >= .8 else ORANGE if scores["global"] >= .4 else ROUGE),
                    ("workspace_premium", "Références", len([l for l in struct.get("references", []) if l.get("Objet")]), MARINE),
                    ("verified", "Habilitations", len([l for l in struct.get("qualifications", []) if l.get("Intitulé")]), TURQUOISE),
                    ("folder_shared", "Pièces admin.", f"{admin_dispo} / {len(struct.get('administratif', []))}", BLEU)])

            entete("auto_awesome", "Remplir avec l'IA")
            docs_f = st.file_uploader("Documents du client", accept_multiple_files=True,
                                      type=["pdf", "docx", "xlsx", "txt", "png", "jpg", "jpeg", "heic"],
                                      key=f"up_client_{client_id}",
                                      help="Kbis, bilans, attestations d'assurance, plaquette, CV, références, ancien mémoire, "
                                           "ou captures d'écran (Pappers, Annuaire des entreprises…). L'IA remplit les cases "
                                           "vides, sans écraser ce que tu as saisi.")
            texte_colle = st.text_area("Ou colle ici un texte copié (fiche Pappers, e-mail du client…)",
                                       key=f"colle_{client_id}", height=90)
            c1, c2 = st.columns(2)
            lire_nouveaux = c1.button("Lire et remplir la fiche", icon=":material/auto_awesome:", type="primary",
                                      disabled=not (docs_f or texte_colle.strip()), use_container_width=True)
            relire = c2.button("Relire les documents enregistrés", icon=":material/refresh:",
                               disabled=not st.session_state.docs_client, use_container_width=True)
            if lire_nouveaux or relire:
                documents_c = list(st.session_state.docs_client or [])
                if lire_nouveaux:
                    with st.spinner("Lecture des documents…"):
                        deja_lus = {d.nom for d in documents_c}
                        for f in docs_f or []:
                            lus_f = ([lire_capture(f.name, f.getvalue())] if f.name.lower().endswith(EXT_PHOTOS)
                                     else lire_fichier(f.name, f.getvalue()))
                            for p in lus_f:
                                if p.nom not in deja_lus:
                                    documents_c.append(p)
                        if texte_colle.strip():
                            documents_c.append(Piece(f"Texte collé le {datetime.now():%d/%m/%Y %H:%M}",
                                                     texte_colle.strip(), []))
                    st.session_state.docs_client = documents_c
                texte_c = "\n\n".join(f"===== {d.nom} =====\n{d.texte}" for d in documents_c if d.texte.strip())[:150_000]
                with st.spinner("Mistral remplit la fiche…"):
                    reponse_c = lancer(fiche_client.P10_EXTRACTION_CLIENT.format(
                        identite=fiche_client.format_identite_json(), documents=texte_c), "Lecture des documents client")
                if reponse_c:
                    try:
                        struct, ajouts = fiche_client.fusionner(struct, fiche_client.depuis_json(reponse_c))
                        st.session_state.fiche_structure = struct
                        st.session_state.fiche_version = st.session_state.get("fiche_version", 0) + 1
                        st.session_state.fiche_message = f"{ajouts} information(s) ajoutée(s) à la fiche. Vérifie-les."
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
            if st.session_state.get("fiche_message"):
                st.success(st.session_state.pop("fiche_message"), icon=":material/check_circle:")
            if st.session_state.docs_client:
                with st.expander(f"Documents enregistrés ({len(st.session_state.docs_client)})", icon=":material/folder:"):
                    for d in st.session_state.docs_client:
                        st.markdown(f"- {d.nom}" + (f" :orange[({' ; '.join(d.alertes)})]" if d.alertes else ""))
                    if struct.get("sources"):
                        st.caption(f"Sources utilisées par l'IA : {struct['sources']}")

            if prio:
                st.info(f"Marché de type « {nature_f} » : sections prioritaires en premier.", icon=":material/priority_high:")

            entete("badge", "Identité")
            ident = struct.setdefault("identite", {})
            colonnes_i = st.columns(2)
            for i_f, champ in enumerate(fiche_client.IDENTITE):
                cle_i = f"fc_{client_id}_{i_f}"
                st.session_state.setdefault(cle_i, str(base_f.get("identite", {}).get(champ, "") or ""))
                ident[champ] = colonnes_i[i_f % 2].text_input(champ, key=cle_i)

            ordre_t = prio + [t for t in fiche_client.TABLEAUX if t not in prio]
            for nom_t in ordre_t:
                icone_t, titre_t, colonnes_t = fiche_client.TABLEAUX[nom_t]
                lignes_t = [l for l in struct.get(nom_t, []) if any(v not in ("", None, False) for v in l.values())]
                with st.expander(f"{titre_t} ({len(lignes_t)})", icon=f":material/{icone_t}:",
                                 expanded=nom_t in prio[:2] or not lignes_t):
                    config_t = {c: st.column_config.CheckboxColumn(c, default=False)
                                for c in colonnes_t if c in fiche_client.COLONNES_COCHE}
                    edite_t = st.data_editor(pd.DataFrame(base_f.get(nom_t, []), columns=colonnes_t),
                                             key=f"fct_{client_id}_{nom_t}", num_rows="dynamic", hide_index=True,
                                             use_container_width=True, column_config=config_t)
                    remplissage = {c: (False if c in fiche_client.COLONNES_COCHE else "") for c in colonnes_t}
                    struct[nom_t] = [l for l in edite_t.fillna(remplissage).to_dict("records")
                                     if any(v not in ("", None, False) for v in l.values())]

            cle_n = f"fc_{client_id}_notes"
            st.session_state.setdefault(cle_n, base_f.get("notes", ""))
            struct["notes"] = st.text_area("Notes libres (points forts, points faibles, contexte…)", key=cle_n, height=110)
            st.session_state.fiche_structure = struct
            st.session_state.fiche_client_txt = fiche_client.vers_texte(struct, nom_c)
            with st.expander("Ce que l'IA lira pour les analyses", icon=":material/visibility:"):
                st.text(st.session_state.fiche_client_txt)

if t_client is not None:
    with t_client:
        if not pieces:
            st.info("Importe d'abord le DCE (onglet Dossier).", icon=":material/upload_file:")
        if pieces and client_id:
            score_f = fiche_client.completude(st.session_state.get("fiche_structure") or fiche_client.structure_vide())
            st.info(f"Fiche client complète à {round(score_f['global'] * 100)} % : complète-la dans l'onglet "
                    "« Fiche client » pour un go/no-go fiable.", icon=":material/badge:")


        PROFIL = profil_client() if pieces else ""

        # ---------- 4. Go/no-go ----------
        if st.session_state.fiche_flash:
            entete("thumbs_up_down", "Go/no-go")
            if st.button("Analyser le go/no-go", icon=":material/psychology:", type="primary", disabled=not PROFIL):
                with st.spinner("Analyse en cours…"):
                    st.session_state.go_no_go = lancer(P2_GO_NO_GO.format(
                        fiche_flash=st.session_state.fiche_flash, fiche_client=PROFIL,
                        date_du_jour=datetime.now().strftime("%d/%m/%Y")), "Go/no-go")
            if not PROFIL:
                st.caption(":material/info: Remplis d'abord le profil du client.")
            if st.session_state.go_no_go:
                alerte_inventions(st.session_state.go_no_go)
                with st.container(border=True):
                    st.markdown(st.session_state.go_no_go)

if t_exigences is not None:
    with t_exigences:
        if not pieces:
            st.info("Importe d'abord le DCE (onglet Dossier).", icon=":material/upload_file:")
        # ---------- 5. Exigences ----------
        if pieces:
            entete("checklist", "Exigences du DCE")
            choix = st.multiselect("Pièces à analyser", [p.nom for p in lisibles],
                                   default=[p.nom for p in lisibles if p.type in ("RC", "CCAP", "CCTP", "Cadre de réponse")])
            if st.button("Extraire les exigences", icon=":material/manage_search:", type="primary", disabled=not choix):
                resultats = []
                travaux = []
                for p in lisibles:
                    if p.nom in choix:
                        morceaux = decouper(p.texte)
                        for i, m in enumerate(morceaux, start=1):
                            travaux.append((p, m, i, len(morceaux)))
                barre = st.progress(0.0, text="Démarrage…")
                for n, (p, morceau, i, total) in enumerate(travaux, start=1):
                    barre.progress((n - 1) / len(travaux), text=f"{p.nom} — partie {i}/{total}")
                    partie = f", partie {i} sur {total}" if total > 1 else ""
                    sortie = lancer(P3_EXIGENCES.format(nom_piece=p.nom, type_piece=p.type,
                                                        partie=partie, texte=morceau), "Extraction des exigences")
                    if sortie is None:
                        break
                    resultats.append(f"## {p.nom}{partie}\n\n{sortie}")
                barre.progress(1.0, text="Terminé")
                if resultats:
                    brutes = [c for c in lignes_de_tableaux("\n\n".join(resultats))
                              if len(c) > 1 and c[1].strip() and c[0].strip()]  # sans titres de section
                    st.session_state.exigences_brutes = brutes
                    st.session_state.matrice = None
                    liste = "\n".join(f"{i}. {c[0]} (source : {c[1]})" for i, c in enumerate(brutes, start=1))
                    with st.spinner(f"Regroupement de {len(brutes)} exigences brutes (doublons, informations)…"):
                        consolidee = lancer(P3B_CONSOLIDATION.format(exigences=liste), "Regroupement des exigences")
                    st.session_state.exigences = consolidee or "\n\n".join(resultats)
            if st.session_state.exigences:
                nb_final = len(lignes_de_tableaux(st.session_state.exigences))
                if st.session_state.exigences_brutes:
                    cartes([("manage_search", "Exigences trouvées", len(st.session_state.exigences_brutes), GRIS),
                            ("filter_alt", "Exigences utiles", nb_final, TURQUOISE)])
                alerte_inventions(st.session_state.exigences)
                with st.expander("Voir les exigences", expanded=True, icon=":material/list_alt:"):
                    st.markdown(st.session_state.exigences)

if t_matrice is not None:
    with t_matrice:
        if not st.session_state.exigences:
            st.info("Extrais d'abord les exigences.", icon=":material/checklist:")
        # ---------- 6. Matrice de conformité ----------
        if st.session_state.exigences:
            entete("table_chart", "Matrice de conformité")
            toutes = lignes_de_tableaux(st.session_state.exigences)
            phases = ["Candidature", "Dépôt", "Offre", "Exécution"]
            if any(len(c) > 2 and c[2].strip() for c in toutes):
                retenues = st.multiselect("Phases", phases,
                                          default=["Candidature", "Dépôt"])
                exigences_lignes = [c for c in toutes if len(c) < 3 or not c[2].strip()
                                    or any(p.lower() in c[2].lower() for p in retenues)]
            else:
                exigences_lignes = toutes
            st.caption(f":material/filter_alt: {len(exigences_lignes)} exigences retenues sur {len(toutes)}")
            if st.button("Construire la matrice", icon=":material/table_chart:", type="primary",
                         disabled=not (PROFIL and exigences_lignes)):
                lots = [exigences_lignes[i:i + EXIGENCES_PAR_LOT]
                        for i in range(0, len(exigences_lignes), EXIGENCES_PAR_LOT)]
                sorties, numero = [], 1
                barre = st.progress(0.0, text="Démarrage…")
                for n, lot in enumerate(lots, start=1):
                    barre.progress((n - 1) / len(lots), text=f"Lot {n}/{len(lots)}")
                    liste = []
                    for cellules in lot:
                        exigence = cellules[0] if cellules else ""
                        source = cellules[1] if len(cellules) > 1 else ""
                        liste.append(f"{numero}. {exigence} (source : {source})")
                        numero += 1
                    sortie = lancer(P4_MATRICE.format(exigences="\n".join(liste), profil_client=PROFIL), "Matrice")
                    if sortie is None:
                        break
                    sorties.append(sortie)
                barre.progress(1.0, text="Terminé")
                if sorties:
                    st.session_state.matrice = lignes_matrice("\n\n".join(sorties))
                    st.session_state.checklist = None
                    st.session_state.mail_brouillon = None
                    for k in [k for k in st.session_state if str(k).startswith(("chk_", "qui_"))]:
                        del st.session_state[k]
                    if len(st.session_state.matrice) != len(exigences_lignes):
                        st.warning(f"{len(st.session_state.matrice)} lignes produites pour "
                                   f"{len(exigences_lignes)} exigences : vérifie qu'aucune n'a été oubliée.")
            if not PROFIL:
                st.caption(":material/info: Remplis d'abord le profil du client.")

            matrice = st.session_state.matrice
            if matrice:
                comptes = compter(matrice)
                icones_statut = {"CONFORME": ("check_circle", VERT), "PARTIEL": ("contrast", ORANGE),
                                 "NON CONFORME": ("cancel", ROUGE), "À VÉRIFIER": ("help", BLEU),
                                 "SANS OBJET": ("remove_circle", GRIS)}
                cartes([(*icones_statut.get(statut, ("circle", GRIS))[:1], statut.capitalize(), nombre,
                         icones_statut.get(statut, ("", GRIS))[1]) for statut, nombre in comptes.items()])
                if comptes["NON CONFORME"]:
                    st.error(f"{comptes['NON CONFORME']} point(s) bloquant(s) avant de candidater.", icon=":material/block:")
                filtre = st.multiselect("Statuts affichés", list(comptes),
                                        default=[s for s in comptes if s != "SANS OBJET"])
                visibles = [l for l in matrice if l["Statut"] in filtre]
                if visibles:
                    st.dataframe(tableau_statuts(visibles, COLONNES_MATRICE),
                                 use_container_width=True, hide_index=True)
                nom_client = (st.session_state.get("fiche_client_txt", "").strip().splitlines() or [""])[0][:80]
                st.download_button("Matrice Excel", icon=":material/download:", data=vers_excel(matrice, nom_client),
                                   file_name=f"matrice_conformite_{datetime.now():%Y%m%d_%H%M}.xlsx",
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

if t_candidature is not None:
    with t_candidature:
        if not st.session_state.matrice:
            st.info("Construis d'abord la matrice.", icon=":material/table_chart:")
        if st.session_state.matrice:
            entete("assignment_turned_in", "Check-list de candidature")
            nom_client = (noms_clients.get(client_id) if client_id else "") or \
                (st.session_state.get("fiche_client_txt", "").strip().splitlines() or [""])[0][:80]

            if st.session_state.checklist is None:
                st.session_state.checklist = lignes_checklist(st.session_state.matrice)
            edite = [dict(l) for l in st.session_state.checklist]
            icones_prio = {"Bloquant": ":red[:material/block:]", "Haute": ":orange[:material/priority_high:]",
                           "Normale": ":blue[:material/help:]", "Basse": ":green[:material/check_circle:]"}
            for i_c, l in enumerate(edite):
                with st.container(border=True):
                    c_ok, c_qui = st.columns([5, 1.3])
                    l["Fait"] = c_ok.checkbox(
                        f"{icones_prio.get(l['Priorité'], '')} **{l['Exigence']}**  \n"
                        f":gray[{l['Statut']} · {l['Action']} · {l.get('Source DCE', '')}]",
                        value=bool(l["Fait"]), key=f"chk_{dossier_id}_{i_c}")
                    l["Qui"] = c_qui.selectbox("Qui", ["Client", "Sola Conseil"], key=f"qui_{dossier_id}_{i_c}",
                                               index=0 if l["Qui"] == "Client" else 1, label_visibility="collapsed")
            st.session_state.checklist = edite
            faits = sum(1 for l in edite if l["Fait"])
            st.progress(faits / max(len(edite), 1), text=f"{faits} / {len(edite)} éléments traités")
            st.download_button("Check-list Excel", icon=":material/download:",
                               data=checklist_vers_excel(edite, f"Check-list de candidature : {nom_client}"),
                               file_name=f"checklist_candidature_{datetime.now():%Y%m%d_%H%M}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

            entete("mail", "E-mail au client")
            a_obtenir = [l for l in edite if not l["Fait"] and l["Statut"] != "CONFORME"
                         and (l["Qui"] == "Client" or l["Statut"] == "NON CONFORME")]
            col1, col2 = st.columns(2)
            email_client = col1.text_input("E-mail du client")
            jours = [datetime.now().date() + timedelta(days=n) for n in range(1, 22)]
            jours_fr = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
            date_retour = col2.selectbox("Date de retour souhaitée", jours, index=4,
                                         format_func=lambda d: f"{jours_fr[d.weekday()]} {d:%d/%m/%Y}")
            signature = CONFIG_MAIL["SIGNATURE"] or st.text_area(
                "Signature", value="Prénom Nom\nResponsable Pôle Marchés Publics\nSola Conseils", height=100)
            if st.button(f"Rédiger l'e-mail ({len(a_obtenir)} éléments)", icon=":material/edit_note:",
                         type="primary", disabled=not a_obtenir):
                elements = "\n".join(f"- [{l['Statut']}] {l['Exigence']} → {l['Action']}" for l in a_obtenir)
                with st.spinner("Rédaction…"):
                    texte = lancer(P5_MAIL_CLIENT.format(
                        date_retour=date_retour.strftime("%d/%m/%Y"), signature=signature,
                        fiche_flash=st.session_state.fiche_flash or "", nom_client=nom_client, elements=elements),
                        "E-mail client")
                if texte:
                    st.session_state.mail_brouillon = separer_objet(texte)

            if st.session_state.mail_brouillon:
                objet = st.text_input("Objet", value=st.session_state.mail_brouillon[0])
                corps = st.text_area("Message (modifiable)", value=st.session_state.mail_brouillon[1],
                                     height=min(900, 140 + 26 * len(st.session_state.mail_brouillon[1].splitlines())))
                alerte_inventions(f"{objet}\n{corps}", st.session_state.fiche_flash or "", signature,
                                  date_retour.strftime("%d/%m/%Y"))
                responsable = CONFIG_MAIL["EXPEDITEUR"]
                copie = responsable if responsable and st.checkbox("Mettre le responsable du pôle en copie", value=True) else ""
                if email_client:
                    st.link_button("Ouvrir dans Mail", icon=":material/mail:", url=lien_mailto(email_client, objet, corps, copie))
                if smtp_configure(CONFIG_MAIL):
                    relu = st.checkbox("J'ai relu l'e-mail et je confirme l'envoi au client")
                    joindre = st.checkbox("Joindre la check-list Excel", value=True)
                    if st.button("Envoyer depuis la boîte du pôle", type="primary", icon=":material/send:",
                                 disabled=not (relu and email_client and "@" in email_client)):
                        pj = [("checklist_candidature.xlsx", checklist_vers_excel(edite, f"Check-list : {nom_client}"),
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")] if joindre else []
                        if envoyer_trace(email_client, objet, corps, copie, pj):
                            st.session_state.demandes = (st.session_state.demandes or []) + [relances.nouvelle_demande(
                                email_client, objet, date_retour, [l["Exigence"] for l in a_obtenir],
                                str((st.session_state.type_marche or {}).get("date_limite") or ""),
                                (st.session_state.type_marche or {}).get("objet") or nom_client, QUI)]
                            st.success(f"E-mail envoyé à {email_client}. Demande ajoutée au suivi : les relances "
                                       "sont planifiées.", icon=":material/check_circle:")
                else:
                    st.caption(":material/info: Envoi direct non configuré : utilise « Ouvrir dans Mail ».")
                if email_client and st.button("Je l'ai envoyé par Mail : suivre cette demande", icon=":material/add_task:"):
                    st.session_state.demandes = (st.session_state.demandes or []) + [relances.nouvelle_demande(
                        email_client, objet, date_retour, [l["Exigence"] for l in a_obtenir],
                        str((st.session_state.type_marche or {}).get("date_limite") or ""),
                        (st.session_state.type_marche or {}).get("objet") or nom_client, QUI)]
                    st.success("Demande ajoutée au suivi.", icon=":material/check_circle:")
                if st.session_state.journal_mails:
                    st.dataframe(st.session_state.journal_mails, hide_index=True, use_container_width=True)

if t_candidature is not None:
    with t_candidature:
        if st.session_state.fiche_flash:
            st.divider()
            entete("badge", "DC1 / DC2")
            profil_dc = profil_client()
            if st.button("Préparer la fiche DC1 / DC2", icon=":material/badge:", disabled=not profil_dc,
                         help="Aide au remplissage des formulaires officiels DC1, DC2 ou du DUME."):
                synthese = "\n".join(f"- {l['Exigence']} → {l['Statut']}" for l in (st.session_state.matrice or []))
                with st.spinner("Préparation des formulaires…"):
                    st.session_state.dc1_dc2 = lancer(P6_DC1_DC2.format(
                        fiche_flash=st.session_state.fiche_flash, fiche_client=profil_dc,
                        matrice=synthese or "Matrice non construite."), "DC1 / DC2")
            if not profil_dc:
                st.caption(":material/info: Remplis d'abord le profil du client.")
            if st.session_state.dc1_dc2:
                a_completer = st.session_state.dc1_dc2.count("[À COMPLÉTER")
                if a_completer:
                    st.warning(f"{a_completer} champ(s) à compléter avec le client.", icon=":material/edit:")
                alerte_inventions(st.session_state.dc1_dc2)
                with st.container(border=True):
                    st.markdown(st.session_state.dc1_dc2)
                st.download_button("Fiche DC1 / DC2 (Word)", icon=":material/download:",
                                   data=markdown_vers_docx([("Fiche d'aide au remplissage DC1 / DC2",
                                                             st.session_state.dc1_dc2)], "Préparation DC1 / DC2"),
                                   file_name=f"preparation_DC1_DC2_{datetime.now():%Y%m%d_%H%M}.docx",
                                   mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# ---------- Suivi des demandes de pièces et confirmations ----------
if t_candidature is not None:
    with t_candidature:
        if dossier_id:
            st.divider()
            entete("pending_actions", "Suivi des demandes de pièces")
            demandes_s = st.session_state.demandes or []
            if not demandes_s:
                st.caption(":material/info: Aucune demande suivie. Elle s'ajoute automatiquement à l'envoi de l'e-mail "
                           "au client, ou manuellement ci-dessous.")
            for i_s, dem in enumerate(demandes_s):
                restants = relances.manquants(dem)
                total = len(dem.get("elements", []))
                rang, quand = relances.prochaine_relance(dem)
                etat = ("Complète" if not restants else "Close" if dem.get("close") else
                        f"Relance {rang}/3 le {relances.jour_fr(quand)}" if rang else "Plus de relance prévue")
                with st.expander(f"{dem['destinataire']} · retour le {dem['date_retour']} · {total - len(restants)}/{total} reçues",
                                 icon=":material/task_alt:" if not restants else ":material/hourglass_top:",
                                 expanded=bool(restants) and not dem.get("close")):
                    cartes([("inventory", "Pièces reçues", f"{total - len(restants)} / {total}", VERT if not restants else ORANGE),
                            ("event", "Retour demandé", dem["date_retour"], MARINE),
                            ("forward_to_inbox", "Relances envoyées", len(dem.get("relances", [])), BLEU),
                            ("schedule_send", "Prochaine étape", etat, TURQUOISE)], petite=True)
                    tableau_e = st.data_editor(
                        pd.DataFrame([{"Reçu": e["recu"], "Pièce ou information": e["libelle"]} for e in dem["elements"]]),
                        key=f"elem_{dossier_id}_{dem['id']}", hide_index=True, use_container_width=True,
                        disabled=["Pièce ou information"],
                        column_config={"Reçu": st.column_config.CheckboxColumn("Reçu", width="small")})
                    for e, ligne_e in zip(dem["elements"], tableau_e.to_dict("records")):
                        e["recu"] = bool(ligne_e["Reçu"])
                    c1, c2, c3 = st.columns(3)
                    if restants and rang and smtp_configure(CONFIG_MAIL):
                        objet_r, corps_r = relances.texte_relance(dem, rang, SIGNATURE_MAIL)
                        if c1.button("Relancer maintenant", icon=":material/send:", key=f"rn_{dem['id']}"):
                            if envoyer_trace(dem["destinataire"], objet_r, corps_r, CONFIG_MAIL["EXPEDITEUR"]):
                                relances.noter_relance(dem, objet_r)
                                st.rerun()
                    if not restants and smtp_configure(CONFIG_MAIL) and not dem.get("merci"):
                        objet_c, corps_c = relances.texte_confirmation_reception(dem, SIGNATURE_MAIL)
                        if c1.button("Confirmer la réception au client", icon=":material/mark_email_read:",
                                     type="primary", key=f"ok_{dem['id']}"):
                            if envoyer_trace(dem["destinataire"], objet_c, corps_c, CONFIG_MAIL["EXPEDITEUR"]):
                                dem["merci"] = True
                                st.rerun()
                    if not dem.get("close") and c2.button("Arrêter les relances", icon=":material/notifications_off:",
                                                          key=f"cl_{dem['id']}"):
                        dem["close"] = True
                        st.rerun()
                    if dem.get("relances"):
                        c3.caption("Relances : " + ", ".join(r["date"] for r in dem["relances"]))
            st.session_state.demandes = demandes_s or st.session_state.demandes

            with st.expander("Suivre une demande envoyée en dehors de l'application", icon=":material/add_task:"):
                dest_m = st.text_input("E-mail du client", key=f"dm_dest_{dossier_id}")
                jours_m = [datetime.now().date() + timedelta(days=n) for n in range(0, 22)]
                retour_m = st.selectbox("Date de retour demandée", jours_m, index=5, key=f"dm_ret_{dossier_id}",
                                        format_func=relances.jour_fr)
                elements_m = st.text_area("Pièces demandées (une par ligne)", key=f"dm_el_{dossier_id}", height=140)
                if st.button("Ajouter au suivi", icon=":material/add:",
                             disabled=not (dest_m and "@" in dest_m and elements_m.strip())):
                    tm_m = st.session_state.type_marche or {}
                    st.session_state.demandes = (st.session_state.demandes or []) + [relances.nouvelle_demande(
                        dest_m, "Demande de pièces", retour_m, elements_m.splitlines(), str(tm_m.get("date_limite") or ""),
                        tm_m.get("objet") or noms_dossiers.get(dossier_id, "").split(" · ")[0], QUI)]
                    st.success("Demande ajoutée : les relances sont planifiées.", icon=":material/check_circle:")

            entete("outgoing_mail", "Confirmer le dépôt au client")
            tm_c = st.session_state.type_marche or {}
            c1, c2 = st.columns(2)
            quand_c = c1.text_input("Déposé le", placeholder="ex. 13/11/2026 à 15h20", key=f"dep_q_{dossier_id}")
            accuse_c = c2.text_input("N° d'accusé de réception", key=f"dep_a_{dossier_id}")
            dest_c = st.text_input("E-mail du client", key=f"dep_d_{dossier_id}",
                                   value=(st.session_state.demandes or [{}])[-1].get("destinataire", ""))
            if quand_c:
                objet_d, corps_d = relances.texte_confirmation_depot(
                    tm_c.get("objet") or noms_dossiers.get(dossier_id, "").split(" · ")[0], tm_c.get("acheteur", ""),
                    quand_c, accuse_c, SIGNATURE_MAIL)
                with st.expander("Voir le message", icon=":material/mail:"):
                    st.text(f"Objet : {objet_d}\n\n{corps_d}")
                if smtp_configure(CONFIG_MAIL):
                    if st.button("Envoyer la confirmation de dépôt", icon=":material/send:", type="primary",
                                 disabled=not (dest_c and "@" in dest_c)):
                        if envoyer_trace(dest_c, objet_d, corps_d, CONFIG_MAIL["EXPEDITEUR"]):
                            ri_c = dict(st.session_state.rendu_infos or {})
                            ri_c["depot"] = f"{quand_c}" + (f", accusé de réception n° {accuse_c}" if accuse_c else "")
                            st.session_state.rendu_infos = ri_c
                            st.session_state[f"rendu_depot_{dossier_id}"] = ri_c["depot"]
                            st.success("Confirmation envoyée, et ajoutée au compte rendu.", icon=":material/check_circle:")
                elif dest_c:
                    st.link_button("Ouvrir dans Mail", icon=":material/mail:", url=lien_mailto(dest_c, objet_d, corps_d))

# ---------- Mémoire technique ----------
BUDGET_MEMOIRE = 120_000  # caractères du DCE envoyés pour chaque partie

if t_memoire is not None:
    with t_memoire:
        if not pieces:
            st.info("Importe d'abord le DCE (onglet Dossier).", icon=":material/upload_file:")
        else:
            entete("rule", "Grille de notation")
            grille = st.session_state.memoire_criteres
            if st.button("Lire la grille de notation du RC", icon=":material/rule:",
                         type="secondary" if grille else "primary"):
                with st.spinner("Mistral lit les critères de jugement…"):
                    reponse = lancer(P8A_CRITERES.format(documents=corpus_memoire(lisibles, BUDGET_FICHE_FLASH)),
                                     "Grille de notation")
                if reponse:
                    try:
                        grille = lire_json(reponse)
                        st.session_state.memoire_criteres = grille
                        st.session_state.memoire_plan = plan_depuis_criteres(grille)
                        st.session_state.pop("memoire_marqueur", None)
                    except ValueError as exc:
                        st.error(str(exc))
            if grille:
                if not grille.get("criteres"):
                    st.warning("Aucune grille trouvée : complète le plan à la main ci-dessous.", icon=":material/warning:")
                couleurs = [TURQUOISE, MARINE, ORANGE, BLEU, VERT]
                cartes([("payments" if c.get("est_prix") else "star", valeur_courte(c.get("intitule"), 40),
                         f"{c.get('points')} pts" if c.get("points") is not None else "—", couleurs[i % 5])
                        for i, c in enumerate(grille.get("criteres") or [])])
                if grille.get("limite_pages"):
                    st.warning(f"Limite : {grille['limite_pages']}", icon=":material/straighten:")
                if grille.get("cadre_impose"):
                    st.info(f"Cadre de réponse imposé : {grille['cadre_impose']}", icon=":material/assignment:")
                if grille.get("pieces_offre"):
                    with st.expander("Pièces de l'offre exigées", icon=":material/folder_zip:"):
                        for piece_offre in grille["pieces_offre"]:
                            st.markdown(f"- {piece_offre}")
                        if grille.get("sources"):
                            st.caption(f"Sources : {grille['sources']}")

            entete("format_list_numbered", "Plan du mémoire")
            marqueur_m = (client_id, dossier_id, id(grille))
            if st.session_state.get("memoire_marqueur") != marqueur_m:
                st.session_state.memoire_plan_base = st.session_state.memoire_plan or []
                st.session_state.pop("editeur_plan", None)
                st.session_state.memoire_marqueur = marqueur_m
            plan_df = st.data_editor(
                pd.DataFrame(st.session_state.memoire_plan_base, columns=["Titre", "Critère", "Points", "Attendus", "Consigne"]),
                key="editeur_plan", num_rows="dynamic", hide_index=True, use_container_width=True,
                column_config={"Points": st.column_config.NumberColumn("Points", width="small"),
                               "Attendus": st.column_config.TextColumn("Attendus de l'acheteur", width="large"),
                               "Consigne": st.column_config.TextColumn(
                                   "Ta consigne", help="Ex. : insister sur la proximité, reprendre l'ancien mémoire…")})
            plan = [l for l in plan_df.fillna("").to_dict("records") if str(l.get("Titre") or "").strip()]
            st.session_state.memoire_plan = plan
            st.caption(":material/edit: Plan modifiable : ajoute, renomme ou supprime des parties. "
                       "Renouvellement : ajoute l'ancien mémoire dans les documents du client.")

            sections_m = dict(st.session_state.memoire_sections or {})
            if plan:
                entete("edit_document", "Rédaction")
                if not PROFIL:
                    st.warning("Profil client vide : les éléments du candidat resteront « À COMPLÉTER ».",
                               icon=":material/apartment:")
                objet_m = (st.session_state.type_marche or {}).get("objet") or noms_dossiers.get(dossier_id, "") if client_id else ""
                c1, c2 = st.columns([1, 1])
                tout = c1.button("Rédiger tout le mémoire", icon=":material/auto_awesome:", type="primary",
                                 disabled=not plan, use_container_width=True)
                titres = [l["Titre"] for l in plan]
                une = c2.selectbox("Ou une seule partie", ["—"] + titres, key="partie_a_rediger")
                refaire = c2.button("Rédiger cette partie", icon=":material/refresh:", disabled=une == "—",
                                    use_container_width=True)
                a_faire = plan if tout else [l for l in plan if l["Titre"] == une] if refaire else []
                if a_faire:
                    documents_m = corpus_memoire(lisibles, BUDGET_MEMOIRE)
                    barre = st.progress(0.0, text="Rédaction…")
                    for n, ligne in enumerate(a_faire, start=1):
                        barre.progress((n - 1) / len(a_faire), text=f"{ligne['Titre']} ({n}/{len(a_faire)})")
                        texte_m = lancer(P8B_SECTION.format(
                            nom_client=noms_clients.get(client_id, "le candidat") if client_id else "le candidat",
                            objet=objet_m or "voir DCE", titre=ligne["Titre"], critere=ligne.get("Critère") or ligne["Titre"],
                            points=ligne.get("Points") or "?", attendus=ligne.get("Attendus") or "voir RC",
                            consigne=ligne.get("Consigne") or "aucune", fiche_client=PROFIL or "Aucun élément fourni.",
                            documents=documents_m), f"Mémoire : {ligne['Titre'][:40]}")
                        if texte_m is None:
                            break
                        sections_m[ligne["Titre"]] = texte_m
                        st.session_state.memoire_sections = dict(sections_m)
                        st.session_state.pop(f"mem_{dossier_id}_{ligne['Titre']}", None)
                    barre.progress(1.0, text="Terminé")

                rediges = [l["Titre"] for l in plan if (sections_m.get(l["Titre"]) or "").strip()]
                corps_m = {t: separer_sources(sections_m[t]) for t in rediges}
                a_completer_m = sum(compter_a_completer(corps_m[t][0]) for t in rediges)
                mots_m = sum(len(corps_m[t][0].split()) for t in rediges)
                cartes([("task_alt", "Parties rédigées", f"{len(rediges)} / {len(plan)}", VERT if len(rediges) == len(plan) else ORANGE),
                        ("edit", "À compléter / valider", a_completer_m, ROUGE if a_completer_m else VERT),
                        ("article", "Mots", mots_m, MARINE),
                        ("description", "Pages estimées", round(mots_m / 450, 1) if mots_m else 0, TURQUOISE)])
                for l in plan:
                    titre_p = l["Titre"]
                    if titre_p not in corps_m:
                        continue
                    texte_p, sources_p = corps_m[titre_p]
                    n_ac = compter_a_completer(texte_p)
                    with st.expander(f"{titre_p}" + (f"  ·  {n_ac} à compléter" if n_ac else ""),
                                     icon=":material/article:"):
                        alerte_inventions(texte_p)
                        st.markdown(texte_p)
                        if sources_p:
                            st.caption(f":material/menu_book: Sources : {sources_p}")
                        cle_edit = f"mem_{dossier_id}_{titre_p}"
                        st.session_state.setdefault(cle_edit, texte_p)
                        nouveau = st.text_area("Modifier le texte", key=cle_edit, height=260)
                        if nouveau != texte_p:
                            sections_m[titre_p] = nouveau + (f"\nSOURCES : {sources_p}" if sources_p else "")
                            st.session_state.memoire_sections = dict(sections_m)

                if rediges:
                    entete("gavel", "Notation à blanc")
                    if st.button("Noter le mémoire comme la commission", icon=":material/gavel:"):
                        texte_complet = "\n\n".join(f"## {t}\n\n{corps_m[t][0]}" for t in rediges)
                        with st.spinner("Relecture critique…"):
                            st.session_state.memoire_notation = lancer(P8C_NOTATION.format(
                                grille=grille_texte(grille or {}) or "\n".join(
                                    f"- {l['Critère']} : {l.get('Points')} points — {l.get('Attendus')}" for l in plan),
                                memoire=texte_complet), "Notation à blanc")
                    if st.session_state.memoire_notation:
                        with st.container(border=True):
                            st.markdown(st.session_state.memoire_notation)

                    entete("download", "Exporter le mémoire")
                    nom_m = noms_clients.get(client_id, "") if client_id else ""
                    st.download_button(
                        "Mémoire technique (Word)", icon=":material/description:", type="primary",
                        data=markdown_vers_docx([(t, corps_m[t][0]) for t in rediges], "Mémoire technique",
                                                note=None, saut_de_page=False,
                                                sous_titre=f"**{objet_m}**" + (f"\n\nCandidat : **{nom_m}**" if nom_m else "")),
                        file_name=f"memoire_technique_{nom_fichier(nom_m)}_{datetime.now():%Y%m%d_%H%M}.docx",
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                    st.caption(":material/visibility: Les cases [À COMPLÉTER] sont surlignées en jaune dans le Word.")

if t_export is not None:
    with t_export:
        if st.session_state.chronos:
            entete("speed", "Temps de travail de l'IA")
            total = sum(c["Durée (s)"] for c in st.session_state.chronos)
            cartes([("timer", "Temps total", f"{total / 60:.1f} min".replace(".", ","), TURQUOISE),
                    ("smart_toy", "Appels à l'IA", len(st.session_state.chronos), MARINE)])
            with st.expander("Détail par étape", icon=":material/list:"):
                st.dataframe(st.session_state.chronos, hide_index=True, use_container_width=True)

        # ---------- 8. Export ----------
        sections = [(t, st.session_state[k]) for t, k in [
            ("Fiche flash", "fiche_flash"), ("Analyse go/no-go", "go_no_go"),
            ("Liste des exigences", "exigences"), ("Préparation DC1 / DC2", "dc1_dc2")] if st.session_state[k]]
        if st.session_state.matrice:
            sections.append(("Matrice de conformité", vers_markdown(st.session_state.matrice)))
        if sections:
            entete("download", "Exporter l'analyse")
            nom = f"analyse_dce_{datetime.now():%Y%m%d_%H%M}.docx"
            st.download_button("Analyse complète (Word)", icon=":material/description:", type="primary",
                               data=markdown_vers_docx(sections, "Analyse du DCE"),
                               file_name=nom,
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# ---------- Dépôt : formulaires officiels, pièces, contrôles et dossier final ----------
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def nom_court_client(ident: dict) -> str:
    """Sigle pour les noms de fichiers : « M.G.E SARL » → MGE, sinon premier mot de la raison sociale."""
    rs = str(ident.get("Raison sociale") or "")
    m = re.search(r"\(([^)]+)\)", rs)
    base = m.group(1) if m else rs
    base = re.sub(r"\b(SARL|SAS|SASU|EURL|SA|SCI|SNC)\b", "", base, flags=re.I)
    sigle = re.sub(r"[^A-Za-z0-9]", "", base.split()[0] if base.split() else "")
    return sigle[:10] or "Client"


def lire_texte_piece(nom: str, data: bytes) -> str:
    try:
        if data[:5] == b"%PDF-":
            return "\n".join(p.texte for p in lire_fichier(nom if nom.lower().endswith(".pdf") else nom + ".pdf", data))
        if nom.lower().endswith(EXT_PHOTOS):
            return lire_capture(nom, data).texte
        return "\n".join(p.texte for p in lire_fichier(nom, data))
    except Exception:
        return ""


if t_depot is not None:
    with t_depot:
        struct_d = st.session_state.get("fiche_structure") or fiche_client.structure_vide()
        ident_d = struct_d.get("identite", {})
        tm_d = st.session_state.get("type_marche") or {}
        cle_d = dossier_id or "local"
        st.caption(":material/info: Ici, on prépare le dossier exactement comme il sera déposé sur la plateforme : "
                   "formulaires de l'acheteur remplis, pièces renommées et en PDF, contrôles, archive prête.")

        # ---- 1. Formulaires officiels ----
        entete("badge", "1. Remplir les DC1 et DC2 de l'acheteur")
        st.caption("Dépose les formulaires fournis dans le dossier de consultation. L'appli écrit les réponses de la "
                   "fiche client dans les bonnes cases et coche les cases utiles. Ce qui manque est surligné en jaune.")
        fichiers_f = st.file_uploader("DC1 et DC2 de l'acheteur (.docx ; un .doc s'exporte en .docx depuis Pages)",
                                      type=["docx", "doc"], accept_multiple_files=True, key=f"dcf_{cle_d}")
        base_f = formulaires.donnees_depuis_fiche(struct_d)
        with st.expander("Réponses qui seront écrites (vérifie-les)", icon=":material/edit_note:"):
            c1, c2 = st.columns(2)
            with c1:
                choix_lots = st.radio("Candidature", ["Marché sans lots", "Tous les lots", "Certains lots"],
                                      key=f"dcl_{cle_d}", horizontal=True)
                lot_txt = st.text_input("Numéro(s) de lot", key=f"dclt_{cle_d}") if choix_lots == "Certains lots" else ""
                pme = st.radio("PME (moins de 250 salariés)", ["Oui", "Non"], key=f"dcp_{cle_d}", horizontal=True)
                assur = st.checkbox("Cocher l'engagement d'assurance décennale (marchés de travaux)",
                                    value=str(tm_d.get("nature") or "").lower().startswith("travaux"), key=f"dca_{cle_d}")
            with c2:
                champs_f = {}
                for cle, lib in (("nom", "Nom et dénomination"), ("adresse", "Adresse"), ("email", "Adresse électronique"),
                                 ("tel", "Téléphone"), ("siret", "SIRET"), ("forme", "Forme juridique"),
                                 ("registre", "Registre professionnel (DC2, E1)")):
                    champs_f[cle] = st.text_input(lib, value=base_f[cle], key=f"dcc_{cle}_{cle_d}")
            st.caption("Chiffres d'affaires (les 3 derniers exercices disponibles)")
            exercices_f = st.data_editor(base_f["exercices"] or [{"Exercice": "", "Du": "", "Au": "", "CA global HT": "",
                                                                   "Part du marché (%)": ""}],
                                         num_rows="dynamic", hide_index=True, use_container_width=True, key=f"dce_{cle_d}")
            date_crea = st.text_input("Date de création de l'entreprise", value=base_f["date_creation"], key=f"dcd_{cle_d}")
            f2_def = []
            if re.search(r"\b976\d{2}\b", str(ident_d.get("Adresse du siège") or "")):
                f2_def.append("Montants HT : TVA non applicable à Mayotte (article 294 du CGI).")
            f2_txt = st.text_area("Autres informations financières (DC2, F2) — une ligne par information",
                                  value="\n".join(f2_def), key=f"dcf2_{cle_d}", height=90)
            pieces_inc = [p for p in (st.session_state.get("depot_pieces") or []) if p.inclure]
            g1_def = ["Pièces jointes au titre de la capacité technique et professionnelle :"] + \
                [f"- {p.rubrique}" for p in pieces_inc if depot.RUBRIQUES.get(p.rubrique, (20,))[0] >= 6] \
                if pieces_inc else []
            g1_txt = st.text_area("Capacités techniques (DC2, G1) — une ligne par élément",
                                  value="\n".join(dict.fromkeys(g1_def)), key=f"dcg1_{cle_d}", height=110,
                                  help="Se remplit tout seul quand les pièces sont analysées (étape 2).")
        if fichiers_f and st.button("Remplir les formulaires", type="primary", icon=":material/edit_document:"):
            donnees_f = {**champs_f, "lots": {"Marché sans lots": "unique", "Tous les lots": "tous"}.get(choix_lots, "lot"),
                         "lot_txt": lot_txt, "pme": pme == "Oui", "assurance": assur, "date_creation": date_crea,
                         "exercices": [e for e in exercices_f if str(e.get("CA global HT") or e.get("Exercice") or "").strip()],
                         "f2": [l for l in f2_txt.splitlines() if l.strip()], "g1": [l for l in g1_txt.splitlines() if l.strip()]}
            resultats_f = []
            for f in fichiers_f:
                try:
                    docx_f = formulaires.vers_docx(f.name, f.getvalue())
                    contenu = formulaires._norm(formulaires._xml(docx_f)[:200_000])
                    est_dc2 = "dc2" in f.name.lower() or ("declaration du candidat" in contenu.replace("é", "e")
                                                           and "lettre de candidature" not in contenu[:40_000])
                    sortie, rapport = (formulaires.remplir_dc2 if est_dc2 else formulaires.remplir_dc1)(docx_f, donnees_f)
                    nom_s = depot.nom_conforme(2 if est_dc2 else 1, "DC2" if est_dc2 else "DC1",
                                               client=nom_court_client(ident_d), ext=".docx")
                    resultats_f.append((nom_s, sortie, rapport))
                except Exception as exc:
                    st.error(f"{f.name} : {exc}", icon=":material/error:")
            st.session_state[f"formulaires_{cle_d}"] = resultats_f
            BASE.tracer(QUI, "Formulaires remplis", ", ".join(r[0] for r in resultats_f))
        for nom_s, sortie, rapport in st.session_state.get(f"formulaires_{cle_d}") or []:
            ok = sum(1 for r in rapport if r[0] == "ok")
            manque = [r[1] for r in rapport if r[0] != "ok"]
            with st.container(border=True):
                cartes([("check_circle", f"{nom_s}", f"{ok} rubriques remplies", VERT),
                        ("edit", "À vérifier ou compléter", len(manque), ORANGE if manque else VERT)], petite=True)
                st.download_button(f"Télécharger {nom_s}", data=sortie, file_name=nom_s, mime=MIME_DOCX,
                                   icon=":material/download:", key=f"dl_{nom_s}_{cle_d}")
                if manque:
                    for m in manque:
                        st.markdown(f":orange[:material/warning:] {m}")
                st.caption(":material/picture_as_pdf: Ouvre-le dans Pages, vérifie, enlève le jaune, puis Exporter → PDF, "
                           "et ajoute le PDF à l'étape 2.")

        # ---- 2. Pièces ----
        st.divider()
        entete("folder_open", "2. Rassembler les pièces à déposer")
        st.caption("Dépose toutes les pièces d'un coup : l'appli reconnaît chacune, la convertit en PDF, redresse les "
                   "scans à l'envers, repère les doublons et lui donne un nom conforme (30 caractères, sans accent).")
        envois = st.file_uploader("Pièces du dossier", accept_multiple_files=True, key=f"dpu_{cle_d}",
                                  type=["pdf", "jpg", "jpeg", "png", "heic", "docx", "doc"])
        st.caption(":material/lock: Les pièces restent le temps de la session : prépare le dossier en une fois.")
        if envois and st.button("Analyser les pièces", type="primary", icon=":material/fact_check:"):
            barre = st.progress(0.0, text="Lecture des pièces…")
            nouvelles = []
            for k, f in enumerate(envois):
                barre.progress(k / len(envois), text=f"{f.name} ({k + 1}/{len(envois)})")
                data = f.getvalue()
                pdf, note = depot.vers_pdf(f.name, data)
                alertes = [note] if note else []
                if pdf is None:
                    pdf = data
                elif pdf[:5] == b"%PDF-":
                    pdf, tournees = depot.redresser(pdf)
                    if tournees:
                        alertes.append(f"{tournees} page(s) remise(s) à l'endroit.")
                texte = lire_texte_piece(f.name, pdf)
                piece = depot.PieceDepot(f.name, pdf, texte, depot.deviner_rubrique(f.name, texte), True, "", alertes)
                nouvelles.append(piece)
            for groupe in depot.doublons(nouvelles):
                garde = nouvelles[groupe[0]]
                for j in groupe[1:]:
                    nouvelles[j].inclure = False
                    nouvelles[j].alertes.append(f"Doublon de {garde.nom} : écartée.")
            depot.numeroter(nouvelles, nom_court_client(ident_d))
            barre.progress(1.0, text="Terminé")
            st.session_state.depot_pieces = nouvelles
            st.session_state.pop(f"controles_{cle_d}", None)
            st.rerun()

        pieces_d = st.session_state.get("depot_pieces") or []
        if pieces_d:
            incl = [p for p in pieces_d if p.inclure]
            cartes([("description", "Pièces reçues", len(pieces_d), MARINE),
                    ("inventory_2", "À déposer", len(incl), VERT),
                    ("content_copy", "Doublons écartés", sum(1 for p in pieces_d if not p.inclure), ORANGE)])
            lignes_d = [{"Déposer": p.inclure, "Fichier reçu": p.nom, "Pièce": p.rubrique,
                         "Nom pour la plateforme": p.nom_final if p.inclure else "—",
                         "Remarque": " ".join(p.alertes)} for p in pieces_d]
            edite_d = st.data_editor(
                lignes_d, hide_index=True, use_container_width=True, key=f"dped_{cle_d}",
                disabled=["Fichier reçu", "Nom pour la plateforme", "Remarque"],
                column_config={"Pièce": st.column_config.SelectboxColumn("Pièce", options=list(depot.RUBRIQUES)),
                               "Déposer": st.column_config.CheckboxColumn("Déposer")})
            change = False
            for p, l in zip(pieces_d, edite_d):
                if (p.inclure, p.rubrique) != (bool(l["Déposer"]), l["Pièce"]):
                    p.inclure, p.rubrique, change = bool(l["Déposer"]), l["Pièce"], True
            if change:
                depot.numeroter(pieces_d, nom_court_client(ident_d))
                st.rerun()

            with st.expander("Fusionner plusieurs fichiers en une seule pièce", icon=":material/merge:"):
                a_fusionner = st.multiselect("Fichiers à réunir (dans l'ordre choisi)", [p.nom for p in incl],
                                             key=f"dpf_{cle_d}")
                rub_f = st.selectbox("Pièce obtenue", list(depot.RUBRIQUES), key=f"dpfr_{cle_d}",
                                     index=list(depot.RUBRIQUES).index(next((p.rubrique for p in incl
                                                                             if p.nom in a_fusionner), "Autre pièce")))
                if len(a_fusionner) >= 2 and st.button("Fusionner", icon=":material/merge:"):
                    choisies = [next(p for p in incl if p.nom == n) for n in a_fusionner]
                    if all(p.est_pdf for p in choisies):
                        fusion = depot.PieceDepot(" + ".join(a_fusionner)[:80], depot.fusionner([p.data for p in choisies]),
                                                  "\n".join(p.texte for p in choisies), rub_f, True, "",
                                                  [f"Fusion de {len(choisies)} fichiers."])
                        st.session_state.depot_pieces = [p for p in pieces_d if p not in choisies] + [fusion]
                        depot.numeroter(st.session_state.depot_pieces, nom_court_client(ident_d))
                        st.rerun()
                    else:
                        st.error("Tous les fichiers doivent être en PDF.", icon=":material/error:")

            # exigences du RC sans pièce
            presentes = {p.rubrique for p in incl}
            manquantes = []
            for l in st.session_state.get("checklist") or []:
                rub = depot.deviner_rubrique("", l.get("Exigence", ""))
                if rub != "Autre pièce" and rub not in presentes:
                    manquantes.append(f"{l.get('Exigence')} → aucune pièce « {rub} »")
            if manquantes:
                with st.container(border=True):
                    st.markdown(":orange[:material/assignment_late:] **Exigences de la check-list sans pièce correspondante**")
                    for m in dict.fromkeys(manquantes):
                        st.markdown(f"- {m}")

        # ---- 3. Contrôles ----
        if pieces_d:
            st.divider()
            entete("rule", "3. Contrôler avant de déposer")
            st.caption("Les pièges vus sur de vrais dossiers : Kbis trop ancien, décennale au lieu de la RC pro, "
                       "dates de validité dépassées, chiffre d'affaires incohérent avec les références, "
                       "nom ou SIRET différents d'une pièce à l'autre.")
            if st.button("Lancer les contrôles", icon=":material/rule:"):
                textes_c = {(p.nom_final or p.nom): p.texte for p in pieces_d if p.inclure}
                texte_rc = "\n".join(p.texte for p in (st.session_state.pieces or []) if getattr(p, "type", "") == "RC")
                limite = coherence.date_limite_depuis(tm_d.get("date_limite"))
                resultats_c = [(n, t, "") for n, t in depot.verifier(pieces_d)]
                resultats_c = [("bloquant" if n == "erreur" else "attention", t, d) for n, t, d in resultats_c]
                admin_c = {(p.nom_final or p.nom): p.texte for p in pieces_d if p.inclure and p.rubrique in (
                    "Extrait Kbis", "Attestation d'assurance", "Attestation URSSAF", "Attestation fiscale",
                    "Bon ou lettre de commande (référence)", "RIB", "DC1 – Lettre de candidature",
                    "DC2 – Déclaration du candidat")}
                resultats_c += coherence.tous(struct_d, textes_c, texte_rc, limite, admin_c)
                st.session_state[f"controles_{cle_d}"] = resultats_c
            res_c = st.session_state.get(f"controles_{cle_d}")
            if res_c is not None:
                if not any(r[0] != "info" for r in res_c):
                    st.success("Aucun problème détecté. Relis quand même chaque pièce une fois.", icon=":material/verified:")
                for niveau, titre, detail in res_c:
                    {"bloquant": st.error, "attention": st.warning, "info": st.info}[niveau](
                        f"**{titre}**" + (f"  \n{detail}" if detail else ""),
                        icon={"bloquant": ":material/block:", "attention": ":material/warning:",
                              "info": ":material/info:"}[niveau])

        # ---- 4. Dossier final ----
        if pieces_d and any(p.inclure for p in pieces_d):
            st.divider()
            entete("inventory_2", "4. Dossier prêt à déposer")
            liste_d = depot.liste_pieces(pieces_d)
            st.dataframe(liste_d, hide_index=True, use_container_width=True)
            nom_zip = f"Depot_{nom_court_client(ident_d)}_{datetime.now():%Y%m%d}.zip"
            st.download_button("Télécharger le dossier (ZIP)", data=depot.archive(pieces_d), file_name=nom_zip,
                               mime="application/zip", type="primary", icon=":material/download:")
            st.caption(":material/phone_iphone: Sur iPad : touche le ZIP dans Fichiers, il se décompresse tout seul en "
                       "un dossier. Dépose ensuite les fichiers un par un ou tous ensemble.")
            with st.expander("Liste des pièces pour le mail de confirmation", icon=":material/content_copy:"):
                st.code("\n".join(f"{k}. {l['Pièce']}" for k, l in enumerate(liste_d, 1)), language=None)
            with st.expander("Comment déposer sur la plateforme", icon=":material/help:"):
                st.markdown(
                    "1. Connecte-toi au compte **au nom du candidat** si possible (sinon au compte Sola : le DC1 désigne "
                    "le candidat).\n"
                    "2. Ouvre la consultation, puis **Déposer un pli** (ou « Répondre »).\n"
                    "3. Ajoute tous les fichiers dans la zone **Candidature** (et **Offre** s'il y en a une).\n"
                    "4. Vérifie le récapitulatif : nombre de fichiers, noms, tous en PDF.\n"
                    "5. Valide **une seule fois** et attends le message de confirmation.\n"
                    "6. Télécharge l'**attestation de dépôt** et le **bordereau**, puis envoie la confirmation au client.\n\n"
                    ":material/warning: Un nouveau dépôt **remplace entièrement** le précédent : il faut remettre toutes "
                    "les pièces. Dépose au moins **24 h avant** la date limite.")


# ---------- 9. Devis ----------
def lignes_depuis_catalogue(catalogue: list, niveau: str | None) -> list:
    a_cocher = {"Qualification et go/no-go", NIVEAU_VERS_LIGNE.get(niveau or "", "")}
    return [{"Inclure": l.get("Prestation") in a_cocher, "Prestation": l.get("Prestation", ""),
             "Description": l.get("Description", ""), "Unité": l.get("Unité", "forfait"), "Quantité": 1.0,
             "Prix unitaire HT": float(l.get("Prix unitaire HT") or 0)} for l in catalogue]


if t_devis is not None:
    with t_devis:
        entete("request_quote", "Devis client")
        catalogue = BASE.lire_parametre("catalogue_prestations", CATALOGUE_DEFAUT)
        infos_pole = {**INFOS_DEFAUT, **(BASE.lire_parametre("infos_devis", {}) or {})}

        if UTILISATEUR["role"] == "admin":
            with st.expander("Tarifs et mentions (administrateur)", icon=":material/price_change:"):
                cat_edite = st.data_editor(
                    pd.DataFrame(catalogue, columns=["Prestation", "Description", "Unité", "Prix unitaire HT"]),
                    key="edit_catalogue", num_rows="dynamic", hide_index=True, use_container_width=True,
                    column_config={"Unité": st.column_config.SelectboxColumn("Unité", options=UNITES),
                                   "Prix unitaire HT": st.column_config.NumberColumn(
                                       "Prix unitaire HT", min_value=0.0, step=10.0, format="%.2f",
                                       help="En euros HT. Pour l'unité « % du marché attribué », indique le pourcentage.")})
                emetteur = st.text_area("Coordonnées de Sola Conseils (en-tête du devis)", infos_pole["emetteur"])
                c1, c2 = st.columns(2)
                taux_tva = c1.number_input("Taux de TVA (%)", min_value=0.0, max_value=30.0, step=0.5,
                                           value=float(infos_pole["taux_tva"]))
                validite = c2.number_input("Validité du devis (jours)", min_value=1, max_value=180,
                                           value=int(infos_pole["validite_jours"]))
                mention_tva = st.text_input("Mention si TVA à 0 %", infos_pole["mention_tva"])
                conditions = st.text_area("Conditions de paiement", infos_pole["conditions"])
                if st.button("Enregistrer", type="primary", icon=":material/save:"):
                    propre = [{k: (v if not (isinstance(v, float) and pd.isna(v)) else 0.0) for k, v in l.items()}
                              for l in cat_edite.fillna({"Description": "", "Unité": "forfait"}).to_dict("records")
                              if str(l.get("Prestation") or "").strip()]
                    BASE.ecrire_parametre("catalogue_prestations", propre, QUI)
                    BASE.ecrire_parametre("infos_devis", {"emetteur": emetteur, "taux_tva": taux_tva,
                                                          "validite_jours": validite, "mention_tva": mention_tva,
                                                          "conditions": conditions}, QUI)
                    st.success("Tarifs enregistrés.")
                    st.rerun()

        if all(float(l.get("Prix unitaire HT") or 0) == 0 for l in catalogue):
            st.warning("Tarifs pas encore fixés (0 €) : à saisir par l'administrateur après validation de la direction.",
                       icon=":material/price_change:")

        if not client_id:
            st.info("Choisis un client dans le menu de gauche.", icon=":material/apartment:")
        else:
            tm = st.session_state.type_marche or {}
            niveau = (tm.get("estimation") or {}).get("niveau")
            marqueur = (client_id, dossier_id)
            if st.session_state.get("devis_marqueur") != marqueur:
                infos = st.session_state.devis_infos or {}
                st.session_state.devis_base = st.session_state.devis_lignes or lignes_depuis_catalogue(catalogue, niveau)
                st.session_state.dv_numero = infos.get("numero") or devis.numero_devis()
                st.session_state.dv_adresse = infos.get("client_adresse", "")
                st.session_state.dv_objet = infos.get("objet") or (
                    f"Accompagnement à la réponse au marché : {tm['objet']}" if tm.get("objet") else "")
                st.session_state.dv_charge = bool(infos.get("afficher_charge", False))
                st.session_state.pop("editeur_devis", None)
                st.session_state.devis_marqueur = marqueur

            if niveau:
                st.info(f"Dossier « {niveau} » ({tm['estimation']['total']:g} h) : forfait correspondant coché.",
                        icon=":material/auto_awesome:")
            if st.button("Repartir du catalogue", icon=":material/restart_alt:"):
                st.session_state.devis_base = lignes_depuis_catalogue(catalogue, niveau)
                st.session_state.pop("editeur_devis", None)
                st.rerun()

            c1, c2 = st.columns(2)
            numero = c1.text_input("N° du devis", key="dv_numero")
            c2.text_input("Client", value=noms_clients.get(client_id, ""), disabled=True)
            adresse = st.text_area("Adresse du client", key="dv_adresse", height=80)
            objet = st.text_input("Objet du devis", key="dv_objet")

            edite = st.data_editor(
                pd.DataFrame(st.session_state.devis_base,
                             columns=["Inclure", "Prestation", "Description", "Unité", "Quantité", "Prix unitaire HT"]),
                key="editeur_devis", num_rows="dynamic", hide_index=True, use_container_width=True,
                column_config={"Inclure": st.column_config.CheckboxColumn("Inclure", default=False),
                               "Unité": st.column_config.SelectboxColumn("Unité", options=UNITES),
                               "Quantité": st.column_config.NumberColumn("Qté", min_value=0.0, step=1.0),
                               "Prix unitaire HT": st.column_config.NumberColumn("Prix unitaire HT", min_value=0.0,
                                                                                 step=10.0, format="%.2f")})
            toutes = edite.fillna({"Inclure": False, "Description": "", "Unité": "forfait", "Quantité": 0.0,
                                   "Prix unitaire HT": 0.0}).to_dict("records")
            st.session_state.devis_lignes = toutes
            retenues = [l for l in toutes if l.get("Inclure") and str(l.get("Prestation") or "").strip()]
            afficher_charge = st.checkbox("Indiquer la charge estimée sur le devis", key="dv_charge",
                                          disabled=not niveau)
            st.session_state.devis_infos = {"numero": numero, "client_adresse": adresse, "objet": objet,
                                            "afficher_charge": afficher_charge}

            totaux = devis.calculer(retenues, infos_pole["taux_tva"])
            cartes([("receipt_long", "Total HT", devis.euros(totaux["total_ht"]), MARINE),
                    ("payments", "Total TTC" if infos_pole["taux_tva"] else "Net à payer",
                     devis.euros(totaux["total_ttc"]), VERT)])
            variables = [l for l in retenues if est_variable(l)]
            if variables:
                st.caption("Rémunération variable (hors total) : " + " ; ".join(
                    f"{l['Prestation']} {float(l['Prix unitaire HT']):g} %" for l in variables))

            if not retenues:
                st.info("Coche au moins une prestation (colonne « Inclure »).", icon=":material/check_box:")
            else:
                infos_pdf = {**infos_pole, "numero": numero, "date": date.today(),
                             "client_nom": noms_clients.get(client_id, ""), "client_adresse": adresse,
                             "objet": objet,
                             "charge": (f"Charge de travail estimée pour ce dossier : {tm['estimation']['total']:g} h "
                                        f"(dossier {niveau.lower()})." if afficher_charge and niveau else "")}
                st.download_button("Devis PDF", type="primary", icon=":material/picture_as_pdf:",
                                   data=devis.vers_pdf(infos_pdf, retenues, LOGO),
                                   file_name=f"{nom_fichier(numero)}_{nom_fichier(noms_clients.get(client_id, ''))}.pdf",
                                   mime="application/pdf")
                st.caption(":material/visibility: Relis le devis avant de l'envoyer.")



# ---------- Compte rendu au client ----------
if t_rendu is not None:
    with t_rendu:
        catalogue = BASE.lire_parametre("catalogue_prestations", CATALOGUE_DEFAUT)
        entete("summarize", "Compte rendu au client")
        if not client_id:
            st.info("Choisis un client dans le menu de gauche.", icon=":material/apartment:")
        else:
            commandees = [l["Prestation"] for l in (st.session_state.devis_lignes or [])
                          if l.get("Inclure") and str(l.get("Prestation") or "").strip()]
            options_r = list(dict.fromkeys([l.get("Prestation", "") for l in catalogue] + commandees))
            options_r = [o for o in options_r if o and "succès" not in o.lower()]
            prestations_r = st.multiselect("Prestations commandées par le client", options_r,
                                           default=[p for p in commandees if p in options_r],
                                           key=f"rendu_prest_{dossier_id}",
                                           help="Reprises du devis. Le document récapitule les actions de chacune.")
            ri = st.session_state.rendu_infos or {}
            champs_r = {"message": ri.get("message", "Vous trouverez ci-dessous le récapitulatif des actions réalisées "
                                                      "par le Pôle Marchés Publics de Sola Conseils pour votre dossier."),
                        "depot": ri.get("depot", ""), "suivi": ri.get("suivi", ""), "suite": ri.get("suite", "")}
            for k, v in champs_r.items():
                st.session_state.setdefault(f"rendu_{k}_{dossier_id}", v)
            message_r = st.text_area("Message d'introduction", key=f"rendu_message_{dossier_id}", height=90)
            depot_r = st.text_input("Dépôt de l'offre", key=f"rendu_depot_{dossier_id}",
                                    placeholder="ex. déposé le 19/11/2026 à 15h20, accusé de réception n° …")
            suivi_r = ""
            if any("suivi" in p.lower() for p in prestations_r):
                suivi_r = st.text_area("Suivi de l'exécution", key=f"rendu_suivi_{dossier_id}", height=90)
            suite_r = st.text_area("Prochaines étapes", key=f"rendu_suite_{dossier_id}", height=90,
                                   placeholder="ex. résultat attendu début décembre ; préparer la négociation…")
            synthese_r = ri.get("synthese", "")
            st.session_state.rendu_infos = {"message": message_r, "depot": depot_r, "suivi": suivi_r, "suite": suite_r,
                                            "prestations": prestations_r, "synthese": synthese_r} if prestations_r else (
                                            st.session_state.rendu_infos or None)
            if not prestations_r:
                st.info("Coche les prestations dans le devis, ou choisis-les ci-dessus.", icon=":material/request_quote:")
            else:
                infos_r = {"client": noms_clients.get(client_id, ""),
                           "dossier": noms_dossiers.get(dossier_id, "").split(" · ")[0] if dossier_id else "",
                           "date": datetime.now().strftime("%d/%m/%Y"), "auteur": UTILISATEUR["nom"],
                           "message": message_r, "depot": depot_r, "suivi": suivi_r, "suite": suite_r}
                entete("auto_awesome", "Synthèse pour le client")
                if st.button("Rédiger la synthèse pour le client", icon=":material/auto_awesome:",
                             type="secondary" if synthese_r else "primary"):
                    with st.spinner("Rédaction de la synthèse…"):
                        texte_s = lancer(P11_SYNTHESE_CLIENT.format(**donnees_synthese(st.session_state, prestations_r,
                                                                                        infos_r)), "Synthèse client")
                    if texte_s:
                        st.session_state.rendu_infos = {**st.session_state.rendu_infos, "synthese": texte_s}
                        st.session_state.pop(f"rendu_synth_{dossier_id}", None)
                        st.rerun()
                if synthese_r:
                    cle_s = f"rendu_synth_{dossier_id}"
                    st.session_state.setdefault(cle_s, synthese_r)
                    with st.container(border=True):
                        st.markdown(st.session_state[cle_s])
                    alerte_inventions(st.session_state[cle_s], st.session_state.fiche_flash or "", depot_r, suite_r)
                    with st.expander("Modifier la synthèse", icon=":material/edit:"):
                        synthese_r = st.text_area("Synthèse", key=cle_s, height=420, label_visibility="collapsed")
                    st.session_state.rendu_infos = {**st.session_state.rendu_infos, "synthese": synthese_r}
                else:
                    st.caption(":material/info: Sans synthèse, le compte rendu ne contient que les actions réalisées "
                               "et l'analyse brute.")
                infos_r["synthese"] = synthese_r
                detail_r = st.checkbox("Joindre l'analyse détaillée en annexe (fiche flash, go/no-go, conformité)",
                                       value=not synthese_r, key=f"rendu_detail_{dossier_id}",
                                       help="Décoché : le client reçoit la synthèse et la liste des actions, "
                                            "sans notre analyse interne.")
                sections_r = sections_compte_rendu(st.session_state, prestations_r, infos_r, detail=detail_r)
                faites = sum(t.count("✔") for _, t in sections_r)
                a_venir = sum(t.count("☐") for _, t in sections_r)
                cartes([("checklist", "Prestations", len(prestations_r), TURQUOISE),
                        ("task_alt", "Actions réalisées", faites, VERT),
                        ("pending", "Actions restantes", a_venir, ORANGE if a_venir else GRIS)])
                with st.expander("Aperçu du compte rendu", icon=":material/visibility:"):
                    for titre_r, texte_r in sections_r:
                        st.markdown(f"##### {titre_r}")
                        st.markdown(texte_r)
                st.download_button(
                    "Compte rendu (Word)", icon=":material/description:", type="primary",
                    data=markdown_vers_docx(sections_r, "Compte rendu de prestation",
                                            note="Pôle Marchés Publics · Sola Conseils · {date}", logo=LOGO,
                                            saut_de_page=False, sous_titre=f"**{infos_r['client']}**"),
                    file_name=f"compte_rendu_{nom_fichier(infos_r['client'])}_{datetime.now():%Y%m%d}.docx",
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                st.caption(":material/visibility: Relis le compte rendu avant de l'envoyer au client.")

# ---------- Enregistrement automatique (chiffré) ----------
def _empreinte(donnees) -> str:
    return hashlib.sha256(json.dumps(donnees, ensure_ascii=False, sort_keys=True, default=str)
                          .encode("utf-8")).hexdigest()


if client_id:
    contenu_client = json.loads(exporter_client(st.session_state.get("fiche_client_txt", ""),
                                                st.session_state.get("docs_client")).decode("utf-8"))
    contenu_client = {"fiche": contenu_client["fiche"], "documents": contenu_client["documents"],
                      "structure": st.session_state.get("fiche_structure") or fiche_client.structure_vide()}
    empreinte = _empreinte(contenu_client)
    if st.session_state.get("empreinte_client") is None:
        st.session_state.empreinte_client = empreinte
    elif empreinte != st.session_state.empreinte_client:
        # on garde ce qui est rangé ailleurs dans le client (coffre, veille, statut…)
        existant_c = BASE.lire_client(client_id) or {}
        existant_c.update(contenu_client)
        BASE.enregistrer_client(client_id, existant_c, QUI)
        st.session_state.empreinte_client = empreinte

if client_id and dossier_id:
    contenu_dossier = json.loads(exporter_dossier(st.session_state, "dossier").decode("utf-8"))
    contenu_dossier.pop("enregistre_le", None)
    empreinte = _empreinte(contenu_dossier)
    if st.session_state.get("empreinte_dossier") is None:
        st.session_state.empreinte_dossier = empreinte
    elif empreinte != st.session_state.empreinte_dossier:
        BASE.enregistrer_dossier(client_id, dossier_id, contenu_dossier, QUI)
        st.session_state.empreinte_dossier = empreinte

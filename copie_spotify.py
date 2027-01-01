"""Copie la bibliothèque d'un compte Spotify vers un autre.

Usage :
    python copie_spotify.py                 copie tout (reprend si interrompu)
    python copie_spotify.py --sauvegarde    lit l'ancien compte, n'écrit rien sur Spotify
    python copie_spotify.py --ordre-exact   titres likés un par un (ordre exact, plus lent)

L'ancien compte n'est autorisé qu'en lecture : le script ne peut pas le modifier.
Les jetons de connexion restent en mémoire et ne sont jamais écrits sur le disque.
"""
import argparse
import base64
import hashlib
import html
import http.server
import json
import secrets
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.spotify.com/v1"
AUTORISATION = "https://accounts.spotify.com/authorize"
JETON = "https://accounts.spotify.com/api/token"
PORT = 8888
RETOUR = f"http://127.0.0.1:{PORT}/callback"
DOSSIER = Path(__file__).resolve().parent
ATTENTE_MAX = 120  # secondes ; au-delà, on s'arrête et on reprendra plus tard

LECTURE = ("playlist-read-private playlist-read-collaborative "
           "user-library-read user-follow-read")
ECRITURE = ("playlist-read-private playlist-modify-private playlist-modify-public "
            "user-library-modify user-follow-modify")


class Arret(Exception):
    """Erreur expliquée à l'utilisateur, sans trace technique."""


class ErreurAPI(Exception):
    def __init__(self, code, message):
        super().__init__(f"erreur {code} : {message}")
        self.code = code  # 0 = réseau


def ecrire_json(chemin, donnees):
    temporaire = chemin.with_suffix(".tmp")
    temporaire.write_text(json.dumps(donnees, ensure_ascii=False, indent=1), encoding="utf-8")
    temporaire.replace(chemin)


def lire_json(chemin):
    return json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else None


# ---------------------------------------------------------------- connexion

def attendre_code(etat):
    recu = {}

    class Reception(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            params = dict(urllib.parse.parse_qsl(url.query))
            if url.path != "/callback" or params.get("state") != etat:
                self.send_error(404)
                return
            recu.update(params)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("Connexion reçue. Tu peux fermer cet onglet.".encode())

        def log_message(self, *args):
            pass

    try:
        serveur = http.server.HTTPServer(("127.0.0.1", PORT), Reception)
    except OSError:
        raise Arret(f"Le port {PORT} est déjà utilisé. Ferme l'autre fenêtre du script.")
    with serveur:
        serveur.timeout = 1
        limite = time.monotonic() + 600
        while not recu:
            if time.monotonic() > limite:
                raise Arret("Pas de connexion reçue en 10 minutes.")
            serveur.handle_request()
    if "code" not in recu:
        raise Arret(f"Connexion refusée : {recu.get('error', 'raison inconnue')}")
    return recu["code"]


class Compte:
    def __init__(self, client_id):
        self.client_id = client_id
        self.acces = self.renouvellement = None
        self.expire = 0
        self.id = self.nom = None

    def connecter(self, scopes, consigne):
        verificateur = secrets.token_urlsafe(64)
        defi = base64.urlsafe_b64encode(
            hashlib.sha256(verificateur.encode()).digest()).decode().rstrip("=")
        etat = secrets.token_urlsafe(16)
        url = AUTORISATION + "?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": RETOUR,
            "scope": scopes, "state": etat, "code_challenge_method": "S256",
            "code_challenge": defi, "show_dialog": "true"})
        print(f"\n{consigne}\nCopie ce lien dans une fenêtre de navigation privée :\n\n{url}\n")
        self._jeton({"grant_type": "authorization_code", "code": attendre_code(etat),
                     "redirect_uri": RETOUR, "code_verifier": verificateur})
        moi = self.appel("GET", "/me")
        self.id, self.nom = moi["id"], moi.get("display_name") or moi["id"]
        print(f"Connecté : {self.nom}")
        return self

    def _jeton(self, champs):
        corps = urllib.parse.urlencode({**champs, "client_id": self.client_id}).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(JETON, corps), timeout=30) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            raise Arret(f"Spotify refuse la connexion ({e.code}) : "
                        f"{e.read().decode(errors='replace')[:200]}")
        except OSError as e:
            raise Arret(f"Connexion à Spotify impossible : {e}")
        self.acces = d["access_token"]
        self.renouvellement = d.get("refresh_token", self.renouvellement)
        self.expire = time.time() + d.get("expires_in", 3600) - 60

    def appel(self, methode, chemin, params=None, corps=None):
        url = chemin if chemin.startswith("http") else API + chemin
        if not url.startswith(API + "/"):
            raise Arret("Adresse inattendue renvoyée par Spotify.")
        if params:
            url += "?" + urllib.parse.urlencode(params)
        donnees = json.dumps(corps).encode() if corps is not None else None
        essais = 0
        while True:
            if time.time() > self.expire:
                self._jeton({"grant_type": "refresh_token",
                             "refresh_token": self.renouvellement})
            requete = urllib.request.Request(url, donnees, method=methode, headers={
                "Authorization": "Bearer " + self.acces, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(requete, timeout=30) as r:
                    texte = r.read()
                return json.loads(texte) if texte.strip() else None
            except urllib.error.HTTPError as e:
                message = e.read().decode(errors="replace")[:300]
                if e.code == 429:
                    attente = int(e.headers.get("Retry-After") or 5)
                    if attente > ATTENTE_MAX or "QUOTA_EXCEEDED" in message:
                        raise Arret("Limite d'utilisation de Spotify atteinte. Relance le script "
                                    f"dans environ {attente // 60 + 1} min : il reprendra.")
                    print(f"  Spotify demande une pause de {attente} s...")
                    time.sleep(attente + 1)
                    continue
                erreur = ErreurAPI(e.code, message)
                temporaire = e.code >= 500
            except OSError as e:
                erreur, temporaire = ErreurAPI(0, str(e)), True
            # Un POST interrompu a pu aboutir : on ne le répète pas à l'aveugle.
            essais += 1
            if not temporaire or methode == "POST" or essais >= 3:
                raise erreur
            time.sleep(2 ** essais)

    def pages(self, chemin, **params):
        page = self.appel("GET", chemin, params)
        while True:
            page = page.get("artists", page)  # /me/following imbrique sa page
            yield from page["items"]
            if not page.get("next"):
                return
            page = self.appel("GET", page["next"])


# ---------------------------------------------------------------- lecture

def lire_bibliotheque(source):
    b = {"compte": source.id, "playlists": [], "suivies": [], "ignores": []}
    print("\nLecture de l'ancien compte...")
    b["titres"] = [e["track"]["uri"] for e in source.pages("/me/tracks", limit=50)
                   if e.get("track") and not e["track"].get("is_local")]
    print(f"  {len(b['titres'])} titres likés")
    for cle, chemin, champ in (("albums", "/me/albums", "album"),
                               ("podcasts", "/me/shows", "show"),
                               ("episodes", "/me/episodes", "episode")):
        b[cle] = [e[champ]["uri"] for e in source.pages(chemin, limit=50) if e.get(champ)]
        print(f"  {len(b[cle])} {cle}")
    b["artistes"] = [a["uri"] for a in source.pages("/me/following", type="artist", limit=50)]
    print(f"  {len(b['artistes'])} artistes suivis")

    for p in list(source.pages("/me/playlists", limit=50)):
        if not p:
            continue
        a_moi = p["owner"]["id"] == source.id
        if not a_moi and not p.get("collaborative"):
            b["suivies"].append({"nom": p["name"], "uri": p["uri"]})
            continue
        try:
            entrees = list(source.pages(f"/playlists/{p['id']}/items", limit=100,
                                        additional_types="track,episode"))
        except ErreurAPI as e:
            if a_moi or e.code not in (403, 404):
                raise
            b["suivies"].append({"nom": p["name"], "uri": p["uri"]})
            continue
        uris = []
        for e in entrees:
            morceau = e.get("item") or e.get("track")
            if not morceau or e.get("is_local") or not morceau.get("uri"):
                nom = (morceau or {}).get("name") or "titre indisponible"
                b["ignores"].append(f"{p['name']} : {nom}")
            else:
                uris.append(morceau["uri"])
        b["playlists"].append({"id": p["id"], "nom": p["name"], "uris": uris,
                               "description": p.get("description") or "",
                               "publique": bool(p.get("public"))})
        print(f"  playlist « {p['name']} » : {len(uris)} titres")
    print(f"  {len(b['suivies'])} playlists d'autres personnes")
    return b


# ---------------------------------------------------------------- écriture

def bloquante(erreur):
    """Réseau coupé ou connexion refusée : inutile de continuer."""
    return erreur.code in (0, 401)


def enregistrer(cible, uris, nom, echecs, lot=40):
    """Ajoute à la bibliothèque. Répéter un ajout est sans effet."""
    def envoyer(groupe):
        cible.appel("PUT", "/me/library", {"uris": ",".join(groupe)})

    pannes = 0  # erreurs 5xx d'affilée : au-delà de 5, c'est Spotify qui est en panne
    for i in range(0, len(uris), lot):
        groupe = uris[i:i + lot]
        try:
            envoyer(groupe)
            pannes = 0
        except ErreurAPI as e:
            if bloquante(e):
                raise
            # Un seul élément refusé bloque tout le lot : on les essaie un par un.
            for uri in groupe:
                try:
                    envoyer([uri])
                    pannes = 0
                except ErreurAPI as e:
                    pannes = pannes + 1 if e.code >= 500 else 0
                    if bloquante(e) or pannes >= 5:
                        raise
                    echecs.append(f"{uri} ({e})")
        print(f"\r  {nom} : {min(i + lot, len(uris))}/{len(uris)}", end="", flush=True)
    if uris:
        print()


def copier_playlist(cible, p, suivi, sauver):
    if suivi.get("fini"):
        return
    if "id" not in suivi:
        corps = {"name": p["nom"], "public": p["publique"]}
        if p["description"]:
            corps["description"] = p["description"]
        suivi["id"] = cible.appel("POST", "/me/playlists", corps=corps)["id"]
        sauver()
    chemin = f"/playlists/{suivi['id']}/items"

    def deja_copies():
        return cible.appel("GET", chemin, {"limit": 1})["total"]

    fait, echecs = deja_copies(), 0
    while fait < len(p["uris"]):
        try:
            cible.appel("POST", chemin, corps={"uris": p["uris"][fait:fait + 100]})
            fait = min(fait + 100, len(p["uris"]))
            echecs = 0
        except ErreurAPI as e:
            echecs += 1
            if (e.code and e.code < 500) or echecs >= 5:
                raise
            time.sleep(2 ** echecs)
            fait = deja_copies()
    suivi["fini"] = True
    sauver()
    print(f"  playlist « {p['nom']} » : {len(p['uris'])} titres")


def page_de_liens(suivies):
    """Spotify refuse parfois de suivre une playlist par l'API : liens à ouvrir à la main."""
    lignes = "\n".join(
        f'<li><a href="https://open.spotify.com/playlist/{html.escape(p["uri"].split(":")[-1])}"'
        f' target="_blank" rel="noopener">{html.escape(p["nom"] or "(sans nom)")}</a></li>'
        for p in suivies)
    chemin = DOSSIER / "playlists_a_suivre.html"
    chemin.write_text(f"""<!DOCTYPE html>
<html lang="fr"><meta charset="utf-8"><title>Playlists à suivre</title>
<style>body{{font:18px/1.5 sans-serif;max-width:40em;margin:2em auto;padding:0 1em}}
li{{margin:.5em 0}}a:visited{{color:#767676}}</style>
<h1>Playlists à suivre</h1>
<p>Connecte-toi au <b>nouveau</b> compte sur open.spotify.com, ouvre chaque lien,
puis ajoute la playlist à ta bibliothèque avec le bouton +.</p>
<ol>
{lignes}
</ol></html>
""", encoding="utf-8", errors="replace")
    return chemin


def copier(cible, b, suivi, sauver, ordre_exact):
    echecs = []
    print("\nCopie vers le nouveau compte...")
    # Spotify liste du plus récent au plus ancien : on copie dans l'autre sens.
    for cle, nom in (("titres", "titres likés"), ("albums", "albums"), ("podcasts", "podcasts"),
                     ("episodes", "épisodes"), ("artistes", "artistes")):
        if cle in suivi["faits"]:
            continue
        avant = len(echecs)
        enregistrer(cible, b[cle][::-1], nom, echecs,
                    1 if ordre_exact and cle == "titres" else 40)
        if len(echecs) == avant:
            suivi["faits"].append(cle)
            sauver()
    for p in reversed(b["playlists"]):
        try:
            copier_playlist(cible, p, suivi["playlists"].setdefault(p["id"], {}), sauver)
        except ErreurAPI as e:
            if bloquante(e):
                raise
            echecs.append(f"playlist « {p['nom']} » ({e})")
    if "suivies" not in suivi["faits"]:
        avant = len(echecs)
        try:
            enregistrer(cible, [p["uri"] for p in b["suivies"]][::-1],
                        "playlists suivies", echecs)
        except ErreurAPI as e:
            if bloquante(e):
                raise
            echecs.append(f"playlists suivies, arrêt avant la fin ({e})")
        if len(echecs) == avant:
            suivi["faits"].append("suivies")
            sauver()
        else:
            print(f"  Playlists à ajouter à la main : ouvre {page_de_liens(b['suivies'])}")
    return echecs


# ---------------------------------------------------------------- programme

def noter(texte):
    with open(DOSSIER / "journal.txt", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {texte}\n")


def demander_client_id():
    chemin = DOSSIER / "client_id.txt"
    if chemin.exists():
        return chemin.read_text(encoding="utf-8").strip()
    client_id = input("Colle le Client ID de ton application Spotify : ").strip()
    if len(client_id) != 32 or not client_id.isalnum():
        raise Arret("Un Client ID fait 32 lettres et chiffres. Vérifie la copie.")
    chemin.write_text(client_id, encoding="utf-8")
    return client_id


def main():
    options = argparse.ArgumentParser(description="Copie un compte Spotify vers un autre.")
    options.add_argument("--sauvegarde", action="store_true",
                         help="lit l'ancien compte sans rien écrire sur Spotify")
    options.add_argument("--ordre-exact", action="store_true",
                         help="copie les titres likés un par un")
    options = options.parse_args()

    client_id = demander_client_id()
    source = Compte(client_id).connecter(LECTURE, "1) Connecte-toi à l'ANCIEN compte (à copier).")
    sauvegarde = DOSSIER / "sauvegarde.json"

    if options.sauvegarde:
        ecrire_json(sauvegarde, lire_bibliotheque(source))
        print(f"\nSauvegarde écrite : {sauvegarde}")
        return

    cible = Compte(client_id).connecter(
        ECRITURE, "2) Ferme la fenêtre privée, ouvres-en une autre, "
                  "et connecte-toi au NOUVEAU compte (à remplir).")
    if source.id == cible.id:
        raise Arret("C'est deux fois le même compte. Utilise une nouvelle fenêtre privée.")

    fichier_suivi = DOSSIER / "progression.json"
    suivi = lire_json(fichier_suivi)
    b = lire_json(sauvegarde)
    if (suivi and b and not suivi["termine"] and suivi["source"] == source.id == b["compte"]
            and suivi["cible"] == cible.id):
        print("\nReprise de la copie interrompue.")
    else:
        b = lire_bibliotheque(source)
        ecrire_json(sauvegarde, b)
        suivi = {"source": source.id, "cible": cible.id, "termine": False,
                 "faits": [], "playlists": {}}

    print(f"\nCopier « {source.nom} » vers « {cible.nom} » ?")
    if input("Tape OUI pour lancer : ").strip().upper() != "OUI":
        print("Annulé, rien n'a été copié.")
        return

    def sauver():
        ecrire_json(fichier_suivi, suivi)

    sauver()
    echecs = copier(cible, b, suivi, sauver, options.ordre_exact)
    suivi["termine"] = not echecs
    sauver()
    if b["ignores"]:
        print(f"\n{len(b['ignores'])} titres locaux ou indisponibles, non copiables :")
        print("\n".join("  - " + x for x in b["ignores"]))
    if echecs:
        print(f"\n{len(echecs)} éléments refusés par Spotify :")
        print("\n".join("  - " + x for x in echecs))
        noter("Éléments refusés :\n" + "\n".join(echecs))
        print("Relance le script pour réessayer seulement ce qui manque.")
    else:
        print("\nCopie terminée.")


def lancer():
    try:
        main()
        return 0
    except KeyboardInterrupt:
        print("\nInterrompu. Relance le script pour reprendre.")
    except (Arret, ErreurAPI) as e:
        print(f"\nArrêt : {e}")
        noter(f"Arrêt : {e}")
    except Exception as e:
        print(f"\nErreur imprévue : {e!r}\nDétails dans {DOSSIER / 'journal.txt'}")
        noter("Erreur imprévue :\n" + traceback.format_exc())
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    resultat = lancer()
    if sys.stdin and sys.stdin.isatty():  # lancé par double-clic, la fenêtre se fermerait
        input("\nAppuie sur Entrée pour fermer.")
    sys.exit(resultat)

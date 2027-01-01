"""Copy a Spotify library from one account to another.

Usage:
    python spotify_transfer.py                 copy everything (resumes if interrupted)
    python spotify_transfer.py --backup        read the old account, write nothing to Spotify
    python spotify_transfer.py --exact-order   copy liked songs one by one (exact order, slower)
    python spotify_transfer.py --lang fr       force the language (en or fr)

The old account is only authorized for reading: the script cannot modify it.
Login tokens stay in memory and are never written to disk.
"""
import argparse
import base64
import hashlib
import html
import http.server
import json
import locale
import secrets
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.spotify.com/v1"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
PORT = 8888
REDIRECT = f"http://127.0.0.1:{PORT}/callback"
FOLDER = Path(__file__).resolve().parent
MAX_WAIT = 120  # seconds; beyond that, stop and resume later

READ_SCOPES = ("playlist-read-private playlist-read-collaborative "
               "user-library-read user-follow-read")
WRITE_SCOPES = ("playlist-read-private playlist-modify-private playlist-modify-public "
                "user-library-modify user-follow-modify")

LANG = "fr" if (locale.getlocale()[0] or "").lower().startswith("fr") else "en"


def t(english, french):
    return french if LANG == "fr" else english


class Stop(Exception):
    """An error explained to the user, without a technical traceback."""


class APIError(Exception):
    def __init__(self, code, message):
        super().__init__(t(f"error {code}: {message}", f"erreur {code} : {message}"))
        self.code = code  # 0 = network


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def log(text):
    with open(FOLDER / "log.txt", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")


# ------------------------------------------------------------------ login

def wait_for_code(state):
    received = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            params = dict(urllib.parse.parse_qsl(url.query))
            if url.path != "/callback" or params.get("state") != state:
                self.send_error(404)
                return
            received.update(params)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(t("Login received. You can close this tab.",
                               "Connexion reçue. Tu peux fermer cet onglet.").encode())

        def log_message(self, *args):
            pass

    try:
        server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        raise Stop(t(f"Port {PORT} is already in use. Close the other window running this script.",
                     f"Le port {PORT} est déjà utilisé. Ferme l'autre fenêtre du script."))
    with server:
        server.timeout = 1
        deadline = time.monotonic() + 600
        while not received:
            if time.monotonic() > deadline:
                raise Stop(t("No login received within 10 minutes.",
                             "Pas de connexion reçue en 10 minutes."))
            server.handle_request()
    if "code" not in received:
        reason = received.get("error", "?")
        raise Stop(t(f"Login refused: {reason}", f"Connexion refusée : {reason}"))
    return received["code"]


class Account:
    def __init__(self, client_id):
        self.client_id = client_id
        self.access = self.refresh = None
        self.expires = 0
        self.id = self.name = None

    def login(self, scopes, instruction):
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state = secrets.token_urlsafe(16)
        url = AUTHORIZE_URL + "?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "redirect_uri": REDIRECT,
            "scope": scopes, "state": state, "code_challenge_method": "S256",
            "code_challenge": challenge, "show_dialog": "true"})
        where = t("Copy this link into a private browsing window:",
                  "Copie ce lien dans une fenêtre de navigation privée :")
        print(f"\n{instruction}\n{where}\n\n{url}\n")
        self._token({"grant_type": "authorization_code", "code": wait_for_code(state),
                     "redirect_uri": REDIRECT, "code_verifier": verifier})
        me = self.call("GET", "/me")
        self.id, self.name = me["id"], me.get("display_name") or me["id"]
        print(t(f"Logged in: {self.name}", f"Connecté : {self.name}"))
        return self

    def _token(self, fields):
        body = urllib.parse.urlencode({**fields, "client_id": self.client_id}).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, body), timeout=30) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            detail = f"({e.code}) {e.read().decode(errors='replace')[:200]}"
            raise Stop(t(f"Spotify refused the login {detail}",
                         f"Spotify refuse la connexion {detail}"))
        except OSError as e:
            raise Stop(t(f"Cannot reach Spotify: {e}", f"Connexion à Spotify impossible : {e}"))
        self.access = data["access_token"]
        self.refresh = data.get("refresh_token", self.refresh)
        self.expires = time.time() + data.get("expires_in", 3600) - 60

    def call(self, method, path, params=None, body=None):
        url = path if path.startswith("http") else API + path
        if not url.startswith(API + "/"):
            raise Stop(t("Unexpected address returned by Spotify.",
                         "Adresse inattendue renvoyée par Spotify."))
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        attempts = 0
        while True:
            if time.time() > self.expires:
                self._token({"grant_type": "refresh_token", "refresh_token": self.refresh})
            request = urllib.request.Request(url, data, method=method, headers={
                "Authorization": "Bearer " + self.access, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=30) as r:
                    text = r.read()
                return json.loads(text) if text.strip() else None
            except urllib.error.HTTPError as e:
                message = e.read().decode(errors="replace")[:300]
                if e.code == 429:
                    wait = int(e.headers.get("Retry-After") or 5)
                    if wait > MAX_WAIT or "QUOTA_EXCEEDED" in message:
                        minutes = wait // 60 + 1
                        raise Stop(t(
                            f"Spotify usage limit reached. Run the script again in about "
                            f"{minutes} min: it will resume.",
                            f"Limite d'utilisation de Spotify atteinte. Relance le script "
                            f"dans environ {minutes} min : il reprendra."))
                    print(t(f"  Spotify asks for a {wait} s pause...",
                            f"  Spotify demande une pause de {wait} s..."))
                    time.sleep(wait + 1)
                    continue
                error = APIError(e.code, message)
                temporary = e.code >= 500
            except OSError as e:
                error, temporary = APIError(0, str(e)), True
            # An interrupted POST may have succeeded: never repeat it blindly.
            attempts += 1
            if not temporary or method == "POST" or attempts >= 3:
                raise error
            time.sleep(2 ** attempts)

    def pages(self, path, **params):
        page = self.call("GET", path, params)
        while True:
            page = page.get("artists", page)  # /me/following nests its page
            yield from page["items"]
            if not page.get("next"):
                return
            page = self.call("GET", page["next"])


# ---------------------------------------------------------------- reading

def read_library(source):
    lib = {"account": source.id, "playlists": [], "followed": [], "skipped": []}
    print(t("\nReading the old account...", "\nLecture de l'ancien compte..."))
    lib["tracks"] = [e["track"]["uri"] for e in source.pages("/me/tracks", limit=50)
                     if e.get("track") and not e["track"].get("is_local")]
    print(f"  {len(lib['tracks'])} " + t("liked songs", "titres likés"))
    for key, path, field, label in (
            ("albums", "/me/albums", "album", "albums"),
            ("shows", "/me/shows", "show", "podcasts"),
            ("episodes", "/me/episodes", "episode", t("episodes", "épisodes"))):
        lib[key] = [e[field]["uri"] for e in source.pages(path, limit=50) if e.get(field)]
        print(f"  {len(lib[key])} {label}")
    lib["artists"] = [a["uri"] for a in source.pages("/me/following", type="artist", limit=50)]
    print(f"  {len(lib['artists'])} " + t("followed artists", "artistes suivis"))

    for p in list(source.pages("/me/playlists", limit=50)):
        if not p:
            continue
        mine = p["owner"]["id"] == source.id
        if not mine and not p.get("collaborative"):
            lib["followed"].append({"name": p["name"], "uri": p["uri"]})
            continue
        try:
            entries = list(source.pages(f"/playlists/{p['id']}/items", limit=100,
                                        additional_types="track,episode"))
        except APIError as e:
            if mine or e.code not in (403, 404):
                raise
            lib["followed"].append({"name": p["name"], "uri": p["uri"]})
            continue
        uris = []
        for e in entries:
            item = e.get("item") or e.get("track")
            if not item or e.get("is_local") or not item.get("uri"):
                name = (item or {}).get("name") or t("unavailable track", "titre indisponible")
                lib["skipped"].append(f"{p['name']}: {name}")
            else:
                uris.append(item["uri"])
        lib["playlists"].append({"id": p["id"], "name": p["name"], "uris": uris,
                                 "description": p.get("description") or "",
                                 "public": bool(p.get("public"))})
        print(f"  playlist \"{p['name']}\": {len(uris)} " + t("tracks", "titres"))
    print(f"  {len(lib['followed'])} "
          + t("playlists by other people", "playlists d'autres personnes"))
    return lib


# ---------------------------------------------------------------- writing

def is_fatal(error):
    """Network down or login rejected: no point in continuing."""
    return error.code in (0, 401)


def save(target, uris, label, failures, size=40):
    """Add items to the library. Repeating an addition has no effect."""
    def send(group):
        target.call("PUT", "/me/library", {"uris": ",".join(group)})

    outages = 0  # consecutive 5xx errors: after 5, Spotify itself is failing
    for i in range(0, len(uris), size):
        group = uris[i:i + size]
        try:
            send(group)
            outages = 0
        except APIError as e:
            if is_fatal(e):
                raise
            # A single rejected item blocks its whole batch: try them one by one.
            for uri in group:
                try:
                    send([uri])
                    outages = 0
                except APIError as e:
                    outages = outages + 1 if e.code >= 500 else 0
                    if is_fatal(e) or outages >= 5:
                        raise
                    failures.append(f"{uri} ({e})")
        print(f"\r  {label}: {min(i + size, len(uris))}/{len(uris)}", end="", flush=True)
    if uris:
        print()


def copy_playlist(target, p, progress, store):
    if progress.get("done"):
        return
    if "id" not in progress:
        body = {"name": p["name"], "public": p["public"]}
        if p["description"]:
            body["description"] = p["description"]
        progress["id"] = target.call("POST", "/me/playlists", body=body)["id"]
        store()
    path = f"/playlists/{progress['id']}/items"

    def already_copied():
        return target.call("GET", path, {"limit": 1})["total"]

    count, errors = already_copied(), 0
    while count < len(p["uris"]):
        try:
            target.call("POST", path, body={"uris": p["uris"][count:count + 100]})
            count = min(count + 100, len(p["uris"]))
            errors = 0
        except APIError as e:
            errors += 1
            if (e.code and e.code < 500) or errors >= 5:
                raise
            time.sleep(2 ** errors)
            count = already_copied()
    progress["done"] = True
    store()
    print(f"  playlist \"{p['name']}\": {len(p['uris'])} " + t("tracks", "titres"))


def write_links_page(followed):
    """Spotify may refuse to follow a playlist through the API: links to open by hand."""
    unnamed = t("(untitled)", "(sans nom)")
    rows = "\n".join(
        f'<li><a href="https://open.spotify.com/playlist/{html.escape(p["uri"].split(":")[-1])}"'
        f' target="_blank" rel="noopener">{html.escape(p["name"] or unnamed)}</a></li>'
        for p in followed)
    title = t("Playlists to follow", "Playlists à suivre")
    intro = t("Log in to the <b>new</b> account on open.spotify.com, open each link, "
              "then add the playlist to your library with the + button.",
              "Connecte-toi au <b>nouveau</b> compte sur open.spotify.com, ouvre chaque lien, "
              "puis ajoute la playlist à ta bibliothèque avec le bouton +.")
    path = FOLDER / "playlists_to_follow.html"
    path.write_text(f"""<!DOCTYPE html>
<html lang="{LANG}"><meta charset="utf-8"><title>{title}</title>
<style>body{{font:18px/1.5 sans-serif;max-width:40em;margin:2em auto;padding:0 1em}}
li{{margin:.5em 0}}a:visited{{color:#767676}}</style>
<h1>{title}</h1>
<p>{intro}</p>
<ol>
{rows}
</ol></html>
""", encoding="utf-8", errors="replace")
    return path


def copy_library(target, lib, progress, store, exact_order):
    failures = []
    print(t("\nCopying to the new account...", "\nCopie vers le nouveau compte..."))
    # Spotify lists newest first, so copy in reverse to keep the order.
    for key, label in (("tracks", t("liked songs", "titres likés")), ("albums", "albums"),
                       ("shows", "podcasts"), ("episodes", t("episodes", "épisodes")),
                       ("artists", t("artists", "artistes"))):
        if key in progress["steps"]:
            continue
        before = len(failures)
        save(target, lib[key][::-1], label, failures,
             1 if exact_order and key == "tracks" else 40)
        if len(failures) == before:
            progress["steps"].append(key)
            store()
    for p in reversed(lib["playlists"]):
        try:
            copy_playlist(target, p, progress["playlists"].setdefault(p["id"], {}), store)
        except APIError as e:
            if is_fatal(e):
                raise
            failures.append(f"playlist \"{p['name']}\" ({e})")
    if "followed" not in progress["steps"]:
        before = len(failures)
        try:
            save(target, [p["uri"] for p in lib["followed"]][::-1],
                 t("followed playlists", "playlists suivies"), failures)
        except APIError as e:
            if is_fatal(e):
                raise
            failures.append(t(f"followed playlists, stopped early ({e})",
                              f"playlists suivies, arrêt avant la fin ({e})"))
        if len(failures) == before:
            progress["steps"].append("followed")
            store()
        else:
            page = write_links_page(lib["followed"])
            print(t(f"  Playlists to add by hand: open {page}",
                    f"  Playlists à ajouter à la main : ouvre {page}"))
    return failures


# ---------------------------------------------------------------- program

def ask_client_id():
    path = FOLDER / "client_id.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    client_id = input(t("Paste your Spotify app's Client ID: ",
                        "Colle le Client ID de ton application Spotify : ")).strip()
    if len(client_id) != 32 or not client_id.isalnum():
        raise Stop(t("A Client ID is 32 letters and digits. Check what you copied.",
                     "Un Client ID fait 32 lettres et chiffres. Vérifie la copie."))
    path.write_text(client_id, encoding="utf-8")
    return client_id


def main():
    global LANG
    parser = argparse.ArgumentParser(description="Copy a Spotify library to another account.")
    parser.add_argument("--backup", action="store_true",
                        help="read the old account without writing anything to Spotify")
    parser.add_argument("--exact-order", action="store_true",
                        help="copy liked songs one by one (slower)")
    parser.add_argument("--lang", choices=("en", "fr"), help="language of the messages")
    options = parser.parse_args()
    LANG = options.lang or LANG

    client_id = ask_client_id()
    source = Account(client_id).login(READ_SCOPES, t(
        "1) Log in to the OLD account (to copy from).",
        "1) Connecte-toi à l'ANCIEN compte (à copier)."))
    backup = FOLDER / "backup.json"

    if options.backup:
        write_json(backup, read_library(source))
        print(t(f"\nBackup written: {backup}", f"\nSauvegarde écrite : {backup}"))
        return

    target = Account(client_id).login(WRITE_SCOPES, t(
        "2) Close the private window, open another one, "
        "and log in to the NEW account (to copy to).",
        "2) Ferme la fenêtre privée, ouvres-en une autre, "
        "et connecte-toi au NOUVEAU compte (à remplir)."))
    if source.id == target.id:
        raise Stop(t("Both logins are the same account. Use a new private window.",
                     "C'est deux fois le même compte. Utilise une nouvelle fenêtre privée."))

    progress_file = FOLDER / "progress.json"
    progress = read_json(progress_file)
    lib = read_json(backup)
    if (progress and lib and not progress["finished"]
            and progress["source"] == source.id == lib["account"]
            and progress["target"] == target.id):
        print(t("\nResuming the interrupted copy.", "\nReprise de la copie interrompue."))
    else:
        lib = read_library(source)
        write_json(backup, lib)
        progress = {"source": source.id, "target": target.id, "finished": False,
                    "steps": [], "playlists": {}}

    print(t(f"\nCopy \"{source.name}\" to \"{target.name}\"?",
            f"\nCopier « {source.name} » vers « {target.name} » ?"))
    answer = input(t("Type YES to start: ", "Tape OUI pour lancer : "))
    if answer.strip().upper() not in ("YES", "OUI"):
        print(t("Cancelled, nothing was copied.", "Annulé, rien n'a été copié."))
        return

    def store():
        write_json(progress_file, progress)

    store()
    failures = copy_library(target, lib, progress, store, options.exact_order)
    progress["finished"] = not failures
    store()
    if lib["skipped"]:
        print(f"\n{len(lib['skipped'])} " + t("local or unavailable tracks, cannot be copied:",
                                              "titres locaux ou indisponibles, non copiables :"))
        print("\n".join("  - " + x for x in lib["skipped"]))
    if failures:
        print(f"\n{len(failures)} " + t("items refused by Spotify:",
                                        "éléments refusés par Spotify :"))
        print("\n".join("  - " + x for x in failures))
        log("Refused:\n" + "\n".join(failures))
        print(t("Run the script again to retry only what is missing.",
                "Relance le script pour réessayer seulement ce qui manque."))
    else:
        print(t("\nCopy finished.", "\nCopie terminée."))


def run():
    try:
        main()
        return 0
    except KeyboardInterrupt:
        print(t("\nInterrupted. Run the script again to resume.",
                "\nInterrompu. Relance le script pour reprendre."))
    except (Stop, APIError) as e:
        print(t(f"\nStopped: {e}", f"\nArrêt : {e}"))
        log(f"Stopped: {e}")
    except Exception as e:
        path = FOLDER / "log.txt"
        print(t(f"\nUnexpected error: {e!r}\nDetails in {path}",
                f"\nErreur imprévue : {e!r}\nDétails dans {path}"))
        log("Unexpected error:\n" + traceback.format_exc())
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    result = run()
    if sys.stdin and sys.stdin.isatty():  # a double-clicked window would close at once
        input(t("\nPress Enter to close.", "\nAppuie sur Entrée pour fermer."))
    sys.exit(result)

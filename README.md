# Copie Spotify

Copie gratuitement la bibliothèque d'un compte Spotify vers un autre : titres likés, playlists, albums, podcasts, épisodes et artistes suivis.

*Free Python script that copies a Spotify library from one account to another. Prompts are in French.*

- Un seul fichier Python, sans dépendance à installer.
- L'ancien compte est ouvert en lecture seule.
- Les jetons de connexion restent en mémoire, jamais sur le disque.
- Une copie interrompue reprend où elle en était.

## Prérequis

- Python 3.10 ou plus récent.
- Un des deux comptes en Spotify Premium : Spotify l'exige pour créer une application développeur.

## Créer l'accès Spotify

1. Connecte-toi au [tableau de bord développeur](https://developer.spotify.com/dashboard) avec le compte Premium.
2. Clique sur *Create app*.
3. Dans *Redirect URI*, mets exactement `http://127.0.0.1:8888/callback`.
4. Coche *Web API* et enregistre.
5. Dans *User Management*, ajoute l'autre compte.
6. Copie le *Client ID*. Le *Client Secret* n'est pas utilisé.

## Utilisation

Faire un essai, qui lit l'ancien compte sans rien écrire sur Spotify :

```
python copie_spotify.py --sauvegarde
```

Lancer la copie :

```
python copie_spotify.py
```

Le script affiche un lien pour chaque compte. Ouvre chacun dans une fenêtre de navigation privée différente : d'abord l'ancien compte, puis le nouveau.

Ajoute `--ordre-exact` pour copier les titres likés un par un et garder leur ordre exact. C'est plus lent.

## Limites

- Non copiés : fichiers locaux, titres indisponibles, images et dossiers de playlists, historique d'écoute.
- Les playlists d'autres personnes sont suivies, pas dupliquées. Si Spotify refuse (erreur 500), le script crée `playlists_a_suivre.html`, une page de liens pour les ajouter à la main.
- Spotify limite le nombre de requêtes. Si la limite est atteinte, relance le script plus tard.

## Fichiers créés

`client_id.txt`, `sauvegarde.json`, `progression.json`, `journal.txt` et `playlists_a_suivre.html` contiennent des données personnelles. Ne les partage pas.

## Avertissement

Projet non officiel, sans lien avec Spotify, fourni sans garantie.

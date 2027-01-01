# Spotify Library Transfer

[English](README.md) | **Français**

Copie gratuitement la bibliothèque d'un compte Spotify vers un autre : titres likés, playlists, albums, podcasts, épisodes et artistes suivis.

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
python spotify_transfer.py --backup
```

Lancer la copie :

```
python spotify_transfer.py
```

Le script affiche un lien pour chaque compte. Ouvre chacun dans une fenêtre de navigation privée différente : d'abord l'ancien compte, puis le nouveau.

Ajoute `--exact-order` pour copier les titres likés un par un et garder leur ordre exact. C'est plus lent.

Les messages suivent la langue de l'ordinateur. Ajoute `--lang fr` ou `--lang en` pour la choisir.

## Limites

- Non copiés : fichiers locaux, titres indisponibles, images et dossiers de playlists, historique d'écoute.
- Les playlists d'autres personnes sont suivies, pas dupliquées. Si Spotify refuse (erreur 500), le script crée `playlists_to_follow.html`, une page de liens pour les ajouter à la main.
- Spotify limite le nombre de requêtes. Si la limite est atteinte, relance le script plus tard.

## Fichiers créés

`client_id.txt`, `backup.json`, `progress.json`, `log.txt` et `playlists_to_follow.html` contiennent des données personnelles. Ne les partage pas.

## Avertissement

Projet non officiel, sans lien avec Spotify, fourni sans garantie.

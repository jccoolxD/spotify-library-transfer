# Spotify Library Transfer

**English** | [Français](README.fr.md)

Copy a Spotify library from one account to another for free: liked songs, playlists, albums, podcasts, episodes and followed artists.

- A single Python file, with nothing else to install.
- The old account is opened read-only.
- Login tokens stay in memory, never on disk.
- An interrupted copy resumes where it stopped.
- Messages in English or French.

## Requirements

- Python 3.10 or later.
- Spotify Premium on one of the two accounts: Spotify requires it to create a developer app.

## Create the Spotify access

1. Log in to the [developer dashboard](https://developer.spotify.com/dashboard) with the Premium account.
2. Click *Create app*.
3. In *Redirect URI*, enter exactly `http://127.0.0.1:8888/callback`.
4. Tick *Web API* and save.
5. In *User Management*, add the other account.
6. Copy the *Client ID*. The *Client Secret* is not used.

## Usage

Do a trial run, which reads the old account and writes nothing to Spotify:

```
python spotify_transfer.py --backup
```

Start the copy:

```
python spotify_transfer.py
```

The script shows one link per account. Open each in a separate private browsing window: the old account first, then the new one.

Add `--exact-order` to copy liked songs one by one and keep their exact order. This is slower.

Messages follow your computer's language. Add `--lang en` or `--lang fr` to choose it.

## Limits

- Not copied: local files, unavailable tracks, playlist images and folders, listening history.
- Playlists by other people are followed, not duplicated. If Spotify refuses (error 500), the script creates `playlists_to_follow.html`, a page of links to add them by hand.
- Spotify limits the number of requests. If you hit the limit, run the script again later.

## Files created

`client_id.txt`, `backup.json`, `progress.json`, `log.txt` and `playlists_to_follow.html` contain personal data. Do not share them.

## Disclaimer

Unofficial project, not affiliated with Spotify, provided without warranty.

"""Prépare une vidéo pour l'analyste : images clés, sous-titres ou son, et infos (titre, auteur, date).

Sources acceptées :
- un lien (YouTube, X, Reddit, forums... tout ce que yt-dlp sait lire, SANS connexion à un compte) ;
- un fichier vidéo du PC ;
- « ecran » : une capture de ton écran (ton graphique), selon la zone réglée dans config.json.
"""
import json
import io
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import imageio_ffmpeg

from .config import CONFIG, journal

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
NODE = shutil.which("node")
EXTENSIONS_VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".ts"}


class ErreurVideo(Exception):
    pass


class VideoPasPrete(ErreurVideo):
    """18/12/2026 : direct en cours, ou annoncé mais pas commencé. Ce n'est pas une erreur : on réessaiera plus tard."""


def _ffmpeg(args, timeout=180):
    r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args],
                       capture_output=True, timeout=timeout)
    if r.returncode != 0:
        # 18/12/2026 : on retire les longs liens (illisibles, et ils cachaient la vraie erreur dans le journal)
        texte = re.sub(r"https?://\S+", "<lien>", r.stderr.decode("utf-8", "replace"))
        raise ErreurVideo(" ".join(texte.split())[-200:] or f"ffmpeg code {r.returncode}")


def _duree_fichier(chemin):
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(chemin)], capture_output=True, timeout=60)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr.decode("utf-8", "replace"))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def _images(entree, duree, entetes=None):
    """Extrait N images réparties sur la vidéo (sans tout télécharger quand c'est un lien)."""
    cfg = CONFIG["video"]
    n = cfg["images_par_video"]
    duree = min(duree or 0, cfg["duree_max_minutes"] * 60)
    instants = [duree * (i + 0.5) / n for i in range(n)] if duree > 0 else [0]
    images, echecs = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate(instants):
            if echecs >= 2 and not images:  # 18/12/2026 : le lien ne répond plus, inutile d'essayer les 6 autres
                journal.warning(f"   images abandonnées après 2 échecs de suite (le texte et le son restent utilisés)")
                break
            sortie = Path(tmp) / f"img{i}.jpg"
            args = ["-ss", f"{t:.1f}"]
            if entetes:
                args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in entetes.items())]
            args += ["-i", str(entree), "-frames:v", "1", "-vf", f"scale={cfg['largeur_images']}:-2", "-q:v", "4", str(sortie)]
            try:
                _ffmpeg(args, timeout=90)
                images.append((round(t), sortie.read_bytes()))
            except (ErreurVideo, subprocess.TimeoutExpired) as e:
                echecs += 1
                journal.warning(f"   image à {t:.0f}s impossible : {str(e)[-160:]}")
    return images


def _audio(entree, entetes=None):
    """Extrait le début du son en mp3 léger (pour les vidéos sans sous-titres)."""
    with tempfile.TemporaryDirectory() as tmp:
        sortie = Path(tmp) / "son.mp3"
        args = []
        if entetes:
            args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in entetes.items())]
        args += ["-i", str(entree), "-t", str(CONFIG["video"]["audio_max_minutes"] * 60), "-vn",
                 "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k", str(sortie)]
        try:
            _ffmpeg(args, timeout=300)
            data = sortie.read_bytes()
            return data if len(data) > 2000 else None
        except (ErreurVideo, subprocess.TimeoutExpired) as e:
            journal.warning(f"   son impossible à extraire : {str(e)[:100]}")
            return None


def transcrire_son(mp3, timeout=120):
    """18/12/2026 : transforme le son en texte (Whisper chez Groq, via OmniRoute, gratuit) pour les vidéos sans
    sous-titres. Avant, seul Gemini savait écouter le son joint : s'il était saturé, le son était perdu.
    Renvoie "" en cas d'échec (le son reste alors joint pour un modèle qui sait écouter)."""
    import urllib.request
    import uuid
    modele = (CONFIG.get("video") or {}).get("transcription_son_modele")
    if not mp3 or not modele:
        return ""
    borne = uuid.uuid4().hex
    corps = (f'--{borne}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{modele}\r\n'
             f'--{borne}\r\nContent-Disposition: form-data; name="file"; filename="son.mp3"\r\n'
             f'Content-Type: audio/mpeg\r\n\r\n').encode() + mp3 + f"\r\n--{borne}--\r\n".encode()
    requete = urllib.request.Request(CONFIG["omniroute"].rstrip("/") + "/audio/transcriptions", data=corps, headers={
        "content-type": f"multipart/form-data; boundary={borne}", "authorization": "Bearer omniroute-no-auth"})
    try:
        with urllib.request.urlopen(requete, timeout=timeout) as r:
            texte = (json.loads(r.read().decode("utf-8", "replace")).get("text") or "").strip()
    except Exception as e:  # réseau, quota, OmniRoute éteint : on garde le son joint
        journal.warning(f"   transcription du son impossible ({type(e).__name__} {str(e)[:80]}) : le son reste joint")
        return ""
    return texte[: CONFIG["video"]["transcription_max_caracteres"]]


def _texte_vtt(contenu):
    """Sous-titres .vtt/.srt -> texte simple, sans horodatage ni répétitions."""
    vues, texte = set(), []
    for ligne in contenu.splitlines():
        ligne = re.sub(r"<[^>]+>", "", ligne).strip()
        if (not ligne or "-->" in ligne or ligne.isdigit() or ligne.startswith(("WEBVTT", "Kind:", "Language:", "NOTE"))):
            continue
        if ligne not in vues:
            vues.add(ligne)
            texte.append(ligne)
    return " ".join(texte)[: CONFIG["video"]["transcription_max_caracteres"]]


def _choisir_sous_titres(info):
    """Une seule piste : sous-titres écrits (fr puis en), sinon automatiques dans la langue d'origine, fr, en."""
    manuels, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    choix = [(manuels, l) for l in manuels if l.startswith("fr")]
    choix += [(auto, l) for l in auto if l.endswith("-orig")]
    choix += [(manuels, l) for l in manuels if l.startswith("en")]
    choix += [(auto, l) for l in ("fr", "en") if l in auto]
    for pistes, langue in choix:
        formats = pistes.get(langue) or []
        piste = next((f for f in formats if f.get("ext") == "vtt"), None) or next((f for f in formats if f.get("ext") == "srt"), None)
        if piste and piste.get("url"):
            return piste
    return None


def _telecharger_texte(url, entetes=None):
    requete = urllib.request.Request(url, headers=entetes or {"user-agent": "Mozilla/5.0"})
    with urllib.request.urlopen(requete, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def depuis_lien(url):
    import yt_dlp

    options = {
        "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
        "format": "bv*[height<=480]+ba/b[height<=480]/bv*+ba/b",
        "ffmpeg_location": FFMPEG,
    }
    if NODE:
        options["js_runtimes"] = {"node": {"path": NODE}}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        if re.search(r"live event will begin|Premieres in|is_upcoming|This live stream", str(e), re.I):
            raise VideoPasPrete("direct annoncé, pas encore commencé")
        raise ErreurVideo(f"lien illisible sans connexion à un compte : {str(e)[:200]}")
    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]

    transcription = ""
    piste = _choisir_sous_titres(info)
    if piste:
        try:
            transcription = _texte_vtt(_telecharger_texte(piste["url"], piste.get("http_headers") or info.get("http_headers")))
        except Exception as e:
            journal.warning(f"   sous-titres refusés par le site ({str(e)[:60]}) : j'écouterai le son")

    formats = info.get("requested_formats") or [info]
    flux_video = next((f for f in formats if f.get("vcodec") not in (None, "none")), formats[0])
    flux_audio = next((f for f in formats if f.get("acodec") not in (None, "none")), formats[-1])
    entetes = flux_video.get("http_headers") or info.get("http_headers")
    duree = float(info.get("duration") or 0)
    if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        # 18/12/2026 : un direct (en cours ou juste fini) n'a pas encore d'images lisibles : on réessaiera plus tard
        raise VideoPasPrete("vidéo en direct : indisponible pour l'instant")

    journal.info(f"   « {str(info.get('title'))[:70]} » ({duree / 60:.0f} min), extraction des images...")
    images = _images(flux_video["url"], duree, entetes) if flux_video.get("url") else []
    audio = None
    if not transcription and flux_audio.get("url"):
        journal.info("   pas de sous-titres : j'extrais le son pour que l'IA l'écoute")
        audio = _audio(flux_audio["url"], flux_audio.get("http_headers") or entetes)

    return {
        "type": "lien", "source": info.get("webpage_url") or url,
        "titre": info.get("title") or "", "auteur": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "plateforme": info.get("extractor_key") or "", "date": info.get("upload_date") or "",
        "duree_s": duree, "description": (info.get("description") or "")[:3000],
        "transcription": transcription, "images": images, "audio_mp3": audio,
    }


def depuis_fichier(chemin):
    chemin = Path(chemin)
    if chemin.suffix.lower() not in EXTENSIONS_VIDEO:
        raise ErreurVideo(f"{chemin.name} n'est pas une vidéo reconnue")
    duree = _duree_fichier(chemin)
    transcription = ""
    for ext in (".vtt", ".srt"):
        st = chemin.with_suffix(ext)
        if st.exists():
            transcription = _texte_vtt(st.read_text(encoding="utf-8", errors="replace"))
    journal.info(f"   fichier {chemin.name} ({duree / 60:.0f} min), extraction des images...")
    return {
        "type": "fichier", "source": str(chemin), "titre": chemin.stem, "auteur": "", "plateforme": "fichier",
        "date": "", "duree_s": duree, "description": "", "transcription": transcription,
        "images": _images(chemin, duree), "audio_mp3": None if transcription else _audio(chemin),
    }


def depuis_ecran():
    from PIL import ImageGrab

    zone = CONFIG["capture_ecran"].get("zone")
    image = ImageGrab.grab(bbox=tuple(zone) if zone else None, all_screens=True)
    largeur = CONFIG["video"]["largeur_images"] * 2
    if image.width > largeur:
        image = image.resize((largeur, round(image.height * largeur / image.width)))
    tampon = io.BytesIO()
    image.convert("RGB").save(tampon, "JPEG", quality=85)
    return {
        "type": "capture_graphique", "source": "ecran", "titre": "Capture de mon graphique", "auteur": "mon écran",
        "plateforme": "écran", "date": "", "duree_s": 0, "description": "", "transcription": "",
        "images": [(0, tampon.getvalue())], "audio_mp3": None,
    }


def preparer(source):
    source = str(source).strip()
    if source.lower() == "ecran":
        return depuis_ecran()
    if re.match(r"^https?://", source, re.I):
        return depuis_lien(source)
    if Path(source).exists():
        return depuis_fichier(source)
    raise ErreurVideo(f"source inconnue : {source} (lien http, fichier vidéo existant, ou « ecran »)")

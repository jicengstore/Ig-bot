import os
import re
import asyncio
import shutil
import urllib.request
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# Ambil token dari Environment Variable BOT_TOKEN di hosting (lebih aman).
# Kalau jalan lokal/Termux tanpa env var, bisa isi fallback di tanda kutip di bawah.
TOKEN = os.getenv("BOT_TOKEN") or "ISI_TOKEN_DISINI"

BOT_NAME = "Bot Downloader Jae"
GITHUB_REPO = "https://github.com/jicengstore/Ig-bot"

MAX_BYTES = 49 * 1024 * 1024
PENDING_YT = {}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
AUDIO_EXTS = {".mp3", ".m4a", ".ogg", ".opus", ".wav", ".aac"}


def extract_url(text: str) -> str | None:
    if not text:
        return None
    match = re.search(r"(https?://\S+)", text.strip())
    if not match:
        return None
    return match.group(1).rstrip(").,!?\"'")


def detect_platform(url: str) -> str:
    u = url.lower()
    if "instagram.com" in u or "instagr.am" in u:
        return "instagram"
    if "tiktok.com" in u or "vm.tiktok.com" in u or "vt.tiktok.com" in u:
        return "tiktok"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "facebook.com" in u or "fb.watch" in u or "fb.com" in u:
        return "facebook"
    if "twitter.com" in u or "x.com" in u:
        return "twitter"
    if "pinterest.com" in u or "pin.it" in u:
        return "pinterest"
    if "capcut.com" in u:
        return "capcut"
    if "snackvideo.com" in u or "sck.io" in u:
        return "snackvideo"
    if "terabox.com" in u or "1024tera.com" in u or "teraboxapp.com" in u:
        return "terabox"
    return "unsupported"


def cleanup_folder(folder: str):
    if os.path.exists(folder):
        shutil.rmtree(folder, ignore_errors=True)


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]+', "_", name or "media").strip()
    return cleaned[:45] or "media"


def download_direct_url(img_url: str, dest_path: str) -> str | None:
    if not img_url or not img_url.startswith("http"):
        return None
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 13; Mobile) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Mobile Safari/537.36"
        ),
        "Referer": "https://www.instagram.com/",
    }
    req = urllib.request.Request(img_url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
        if not data:
            return None
        ctype = (resp.headers.get("Content-Type") or "").lower()
        ext = os.path.splitext(dest_path)[1].lower()
        if not ext or ext not in IMAGE_EXTS:
            if "png" in ctype:
                ext = ".png"
            elif "webp" in ctype:
                ext = ".webp"
            elif "gif" in ctype:
                ext = ".gif"
            else:
                ext = ".jpg"
            dest_path = os.path.splitext(dest_path)[0] + ext
        with open(dest_path, "wb") as out:
            out.write(data)
    return dest_path if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0 else None


def collect_image_urls_from_info(info: dict) -> list[str]:
    urls = []
    if not isinstance(info, dict):
        return urls

    if isinstance(info.get("entries"), list) and info["entries"]:
        for entry in info["entries"]:
            if not isinstance(entry, dict):
                continue
            has_video = bool(entry.get("formats")) and any(
                (f.get("vcodec") and f.get("vcodec") != "none") for f in entry["formats"]
            )
            if not has_video:
                for key in ("url", "thumbnail", "display_url"):
                    val = entry.get(key)
                    if isinstance(val, str) and val.startswith("http"):
                        urls.append(val)
                thumbs = entry.get("thumbnails")
                if isinstance(thumbs, list) and thumbs:
                    best_t = max(
                        [t for t in thumbs if isinstance(t, dict) and t.get("url")],
                        key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
                        default=None,
                    )
                    if best_t and best_t["url"].startswith("http"):
                        urls.append(best_t["url"])
    else:
        for key in ("url", "thumbnail", "display_url"):
            val = info.get(key)
            if isinstance(val, str) and val.startswith("http"):
                urls.append(val)
        thumbs = info.get("thumbnails")
        if isinstance(thumbs, list) and thumbs:
            best_t = max(
                [t for t in thumbs if isinstance(t, dict) and t.get("url")],
                key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
                default=None,
            )
            if best_t and best_t["url"].startswith("http"):
                urls.append(best_t["url"])

    seen = set()
    unique_urls = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            unique_urls.append(u)
    return unique_urls


def download_photo_fallback(url: str, info: dict | None, out_dir: str) -> list[dict]:
    os.makedirs(out_dir, exist_ok=True)
    photo_dir = os.path.join(out_dir, "photos")
    os.makedirs(photo_dir, exist_ok=True)
    outtmpl = os.path.join(photo_dir, "%(autonumber)03d_%(title).40s.%(ext)s")

    photo_opts = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "writethumbnail": True,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Linux; Android 13; Mobile) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Mobile Safari/537.36"
            )
        },
    }

    collected = []
    try:
        with yt_dlp.YoutubeDL(photo_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception:
        pass

    for root, _, filenames in os.walk(photo_dir):
        for fname in sorted(filenames):
            fpath = os.path.join(root, fname)
            ext = os.path.splitext(fpath)[1].lower()
            if os.path.isfile(fpath) and not fname.endswith(".part") and ext in IMAGE_EXTS:
                collected.append({"path": fpath, "kind": "photo"})

    if not collected and isinstance(info, dict):
        img_urls = collect_image_urls_from_info(info)
        for idx, img_u in enumerate(img_urls, start=1):
            title = sanitize_filename(info.get("title") or "foto")
            target = os.path.join(photo_dir, f"{idx:03d}_{title}.jpg")
            try:
                saved = download_direct_url(img_u, target)
                if saved:
                    collected.append({"path": saved, "kind": "photo"})
            except Exception:
                continue

    return collected


def try_download_tiktok_music(url: str, info: dict | None, out_dir: str) -> list[dict]:
    music_items = []
    if not isinstance(info, dict):
        return music_items

    audio_url = None
    for key in ("audio_url", "music_url", "song_url"):
        val = info.get(key)
        if isinstance(val, str) and val.startswith("http"):
            audio_url = val
            break

    if not audio_url and isinstance(info.get("formats"), list):
        for fmt in reversed(info["formats"]):
            if isinstance(fmt, dict):
                vcodec = fmt.get("vcodec")
                acodec = fmt.get("acodec")
                furl = fmt.get("url")
                if (
                    (not vcodec or vcodec == "none")
                    and acodec
                    and acodec != "none"
                    and isinstance(furl, str)
                    and furl.startswith("http")
                ):
                    audio_url = furl
                    break

    if audio_url:
        music_dir = os.path.join(out_dir, "music")
        os.makedirs(music_dir, exist_ok=True)
        dest = os.path.join(music_dir, "tiktok_sound.mp3")
        try:
            req = urllib.request.Request(
                audio_url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Linux; Android 13; Mobile) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Mobile Safari/537.36"
                    ),
                    "Referer": "https://www.tiktok.com/",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                if data:
                    with open(dest, "wb") as f:
                        f.write(data)
                    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
                        music_items.append({"path": dest, "kind": "audio"})
        except Exception:
            pass

    return music_items
    def run_smart_download(url: str, out_dir: str, platform: str, mode: str = "auto") -> list[dict]:
    os.makedirs(out_dir, exist_ok=True)
    outtmpl = os.path.join(out_dir, "%(autonumber)03d_%(title).40s.%(ext)s")

    base_opts = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "geo_bypass": True,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Linux; Android 13; Mobile) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Mobile Safari/537.36"
            )
        },
    }

    if mode == "mp3":
        opts = {
            **base_opts,
            "format": "bestaudio/best",
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
    elif mode == "360p":
        opts = {
            **base_opts,
            "format": "best[height<=360][ext=mp4]/bestvideo[height<=360]+bestaudio/best[height<=360]/best",
        }
    elif mode == "720p":
        opts = {
            **base_opts,
            "format": "best[height<=720][ext=mp4]/bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        }
    elif mode == "1080p":
        opts = {
            **base_opts,
            "format": "best[height<=1080][ext=mp4]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        }
    else:
        opts = {
            **base_opts,
            "format": "best[ext=mp4]/bestvideo+bestaudio/best",
        }

    info = None
    no_video_triggered = False

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        err_msg = str(exc)
        if "There is no video in this post" in err_msg or "no video" in err_msg.lower():
            no_video_triggered = True
        else:
            raise

    items = []
    seen_paths = set()

    for root, _, filenames in os.walk(out_dir):
        if os.path.abspath(root).startswith(os.path.abspath(os.path.join(out_dir, "photos"))):
            continue
        for fname in sorted(filenames):
            fpath = os.path.join(root, fname)
            if not os.path.isfile(fpath) or fname.endswith(".part"):
                continue
            ext = os.path.splitext(fpath)[1].lower()
            if ext in IMAGE_EXTS:
                kind = "photo"
            elif ext in AUDIO_EXTS or mode == "mp3":
                kind = "audio"
            else:
                kind = "video"
            if fpath not in seen_paths:
                seen_paths.add(fpath)
                items.append({"path": fpath, "kind": kind})

    has_any_video = any(it["kind"] == "video" for it in items)

    if (no_video_triggered or not has_any_video) and mode != "mp3":
        photo_items = download_photo_fallback(url, info, out_dir)
        for p in photo_items:
            if p["path"] not in seen_paths:
                seen_paths.add(p["path"])
                items.append(p)
        if platform == "tiktok":
            music_items = try_download_tiktok_music(url, info, out_dir)
            for m in music_items:
                if m["path"] not in seen_paths:
                    seen_paths.add(m["path"])
                    items.append(m)

    return items


async def send_downloaded_items(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    items: list[dict],
    platform: str,
    mode: str,
):
    chat_id = update.effective_chat.id

    if not items:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "Waduh Jae, medianya nggak ketemu nih 😅\n"
                "Coba pastiin link-nya publik (nggak privat) ya Jae!"
            ),
        )
        return

    sent_count = 0
    for item in items:
        fpath = item["path"]
        kind = item["kind"]

        if not os.path.exists(fpath):
            continue

        size = os.path.getsize(fpath)
        if size > MAX_BYTES:
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    f"Aduh Jae, ukuran file `{os.path.basename(fpath)}` kegedean (>50MB) nih 😅\n"
                    "Coba pilih resolusi lebih kecil ya Jae!"
                ),
                parse_mode="Markdown",
            )
            continue

        try:
            with open(fpath, "rb") as f:
                if kind == "audio" or mode == "mp3":
                    await context.bot.send_audio(
                        chat_id=chat_id,
                        audio=f,
                        caption="Nih musik/audio-nya buat kamu Jae 🎵🔥",
                        read_timeout=120,
                        write_timeout=120,
                        connect_timeout=60,
                    )
                elif kind == "photo":
                    await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=f,
                        caption="Cakep nih fotonya Jae 📸✨",
                        read_timeout=120,
                        write_timeout=120,
                        connect_timeout=60,
                    )
                else:
                    label_tt = " (usahain no watermark ya!)" if platform == "tiktok" else ""
                    await context.bot.send_video(
                        chat_id=chat_id,
                        video=f,
                        caption=f"Beresss Jae! Nih videonya{label_tt} 🎬🔥",
                        supports_streaming=True,
                        read_timeout=120,
                        write_timeout=120,
                        connect_timeout=60,
                    )
            sent_count += 1
        except Exception as err:
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Yah Jae, pas ngirim file sempat nyangkut nih 😅\nError: `{err}`",
                parse_mode="Markdown",
            )

    if sent_count == 0:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "Maaf banget ya Jae, media ini belum berhasil kekirim nih 🙏😅\n"
                "Kadang konten privat, butuh login akun, atau formatnya khusus bikin gagal keambil."
            ),
)
    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    teks = (
        f"Halo Jae! 👋🔥 Selamat datang di *{BOT_NAME}*!\n"
        "Santai aja, kirim link-nya ke sini, nanti aku bantu tarikin satu per satu buat kamu 😎🚀\n\n"
        "📦 *Daftar Yang Bisa Di-download:*\n"
        "📸 *Instagram:* Reels, Foto single, Carousel (banyak foto/video campur), Story, & Post Video\n"
        "🎵 *TikTok:* Video (diusahain tanpa watermark), Foto/Slide/Photo Mode (plus musik kalau ada), & Story TikTok\n"
        "▶️ *YouTube:* Video biasa & Shorts, MP3/Audio lagu doang, plus bisa pilih kualitas!\n"
        "📘 *Facebook:* Video FB, Reels FB, & Foto FB\n"
        "🐦 *Twitter / X:* Video & Foto Twitter/X\n"
        "📌 *Pinterest:* Video & Foto Pinterest\n"
        "✂️ *CapCut / SnackVideo / Terabox:* Dicoba dulu ya Jae, kalau nggak kebuka nanti aku kasih tau sopan 😊\n\n"
        f"🔗 Repo: `{GITHUB_REPO}`\n"
        "Yuk Jae, langsung gas kirim link-nya! 👇✨"
    )
    await update.message.reply_text(teks, parse_mode="Markdown")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    url = extract_url(text)

    if not url:
        await update.message.reply_text(
            "Hehe Jae, itu belum kelihatan link-nya nih 😅\n"
            "Coba kirim link yang diawali `http://` atau `https://` ya Jae! 🔗✨",
            parse_mode="Markdown",
        )
        return

    platform = detect_platform(url)

    if platform == "unsupported":
        await update.message.reply_text(
            "Maaf Jae, link itu belum aku support, coba kirim link IG / TikTok / YouTube / FB / Twitter ya! 🙏😅"
        )
        return

    if platform == "youtube":
        user_id = update.effective_user.id
        PENDING_YT[user_id] = url
        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("🎬 360p", callback_data="yt_360p"),
                    InlineKeyboardButton("🎬 720p", callback_data="yt_720p"),
                    InlineKeyboardButton("🎬 1080p", callback_data="yt_1080p"),
                ],
                [
                    InlineKeyboardButton("🎵 MP3 (Audio Aja)", callback_data="yt_mp3"),
                ],
            ]
        )
        await update.message.reply_text(
            "Asik link YouTube nih Jae! ▶️🔥\n"
            "Mau ambil kualitas berapa atau MP3 aja nih Jae? Pilih di bawah ya 👇😎",
            reply_markup=keyboard,
        )
        return

    if platform in ["capcut", "snackvideo", "terabox"]:
        await update.message.reply_text(
            f"Oke Jae, aku coba cek link *{platform.capitalize()}*-nya dulu ya 🔍✨\n"
            "Kalau ternyata nggak bisa keambil, maafin ya Jae karena platform ini sering dibatesin aksesnya 🙏😅",
            parse_mode="Markdown",
        )
    elif platform == "instagram":
        await update.message.reply_text(
            "Siap Jae! Lagi gas narik konten Instagram (Reels / Foto / Carousel / Story) nih 📸⚡"
        )
    elif platform == "tiktok":
        await update.message.reply_text(
            "Gaskeun Jae! Lagi ambil konten TikTok-nya nih (video / slide foto / musik) 🎵🔥"
        )
    elif platform == "facebook":
        await update.message.reply_text(
            "Otw Jae! Lagi proses ambil video/foto Facebook-nya nih 📘⚡"
        )
    elif platform == "twitter":
        await update.message.reply_text(
            "Sip Jae! Lagi narik media Twitter/X-nya dulu ya 🐦🔥"
        )
    elif platform == "pinterest":
        await update.message.reply_text(
            "Siap Jae! Lagi ngambil pin video/foto Pinterest-nya nih 📌✨"
        )

    work_dir = f"dl_{update.effective_user.id}_{update.message.message_id}"
    mode = "tiktok" if platform == "tiktok" else "auto"

    try:
        items = await asyncio.to_thread(run_smart_download, url, work_dir, platform, mode)

        if not items and platform in ["capcut", "snackvideo", "terabox"]:
            await update.message.reply_text(
                f"Maaf banget ya Jae, untuk *{platform.capitalize()}* belum bisa aku download nih 🙏😅\n"
                "Coba kirim link IG / TikTok / YouTube / FB / Twitter / Pinterest ya Jae! ✨",
                parse_mode="Markdown",
            )
            return

        await send_downloaded_items(update, context, items, platform, mode)

    except Exception as e:
        if platform in ["capcut", "snackvideo", "terabox"]:
            await update.message.reply_text(
                f"Maaf ya Jae, link *{platform.capitalize()}* ini belum bisa kebuka/kedownload nih 🙏😅\n"
                "Kalau ada link IG / TikTok / YouTube / FB / Twitter / Pinterest, kirim aja ke sini Jae! 🔥",
                parse_mode="Markdown",
            )
        else:
            await update.message.reply_text(
                f"Aduh Jae, gagal download nih 😅\n"
                f"Coba cek lagi link-nya publik atau nggak ya Jae.\nDetail: `{e}`",
                parse_mode="Markdown",
            )
    finally:
        cleanup_folder(work_dir)


async def handle_yt_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data or ""
    if not data.startswith("yt_"):
        return

    mode = data.replace("yt_", "", 1)
    user_id = update.effective_user.id
    url = PENDING_YT.get(user_id)

    if not url:
        await query.edit_message_text(
            "Yah Jae, link YouTube-nya udah kedaluwarsa nih 😅\n"
            "Coba kirim ulang link YouTube-nya ya Jae! ▶️✨"
        )
        return

    label = "MP3 (Audio Aja)" if mode == "mp3" else mode
    await query.edit_message_text(
        f"Sip Jae! Lagi proses YouTube (*{label}*) nih, tunggu bentar ya ⏳🔥",
        parse_mode="Markdown",
    )

    work_dir = f"dl_yt_{user_id}_{query.message.message_id}"
    try:
        items = await asyncio.to_thread(run_smart_download, url, work_dir, "youtube", mode)
        await send_downloaded_items(update, context, items, "youtube", mode)
    except Exception as e:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=(
                f"Waduh Jae, gagal proses YouTube (*{label}*) nih 😅\n"
                f"Pastikan `ffmpeg` udah ke-install kalau pilih MP3 ya Jae.\nError: `{e}`"
            ),
            parse_mode="Markdown",
        )
    finally:
        cleanup_folder(work_dir)


def main():
    if not TOKEN or TOKEN == "ISI_TOKEN_DISINI":
        raise RuntimeError(
            "TOKEN belum diisi! Set Environment Variable BOT_TOKEN di hosting atau isi fallback TOKEN."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .connect_timeout(60)
        .read_timeout(120)
        .write_timeout(120)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(handle_yt_choice, pattern="^yt_"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Bot Downloader Jae sedang berjalan...")
    app.run_polling(timeout=30)


main()
    

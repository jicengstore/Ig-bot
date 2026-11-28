import asyncio
import os
import re
import shutil
import urllib.request
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
import yt_dlp

TOKEN = os.getenv("BOT_TOKEN") or "ISI_TOKEN_DISINI"
COOKIES_PATH = os.getenv("IG_COOKIES_FILE") or os.getenv("COOKIES_FILE") or ""
BOT_NAME = "Bot Downloader Jae"
GITHUB_REPO = "https://github.com/jicengstore/Ig-bot"
MAX_BYTES = 49 * 1024 * 1024
PENDING_YT = {}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
AUDIO_EXTS = {".mp3", ".m4a", ".ogg", ".opus", ".wav", ".aac"}
UA = (
    "Mozilla/5.0 (Linux; Android 13; Mobile) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Mobile Safari/537.36"
)


def has_valid_cookies() -> bool:
    return bool(COOKIES_PATH and os.path.isfile(COOKIES_PATH) and os.path.getsize(COOKIES_PATH) > 0)


def build_base_opts(outtmpl: str) -> dict:
    opts = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "geo_bypass": True,
        "http_headers": {"User-Agent": UA},
    }
    if has_valid_cookies():
        opts["cookiefile"] = COOKIES_PATH
    return opts


def extract_url(text: str) -> str | None:
    if not text:
        return None
    match = re.search(r"(https?://\S+)", text.strip())
    return match.group(1).rstrip(").,!?\"'") if match else None


def detect_platform(url: str) -> str:
    low = url.lower()
    if "instagram.com" in low or "instagr.am" in low:
        return "instagram"
    if "tiktok.com" in low or "vm.tiktok.com" in low or "vt.tiktok.com" in low:
        return "tiktok"
    if "youtube.com" in low or "youtu.be" in low:
        return "youtube"
    if "facebook.com" in low or "fb.watch" in low or "fb.com" in low:
        return "facebook"
    if "twitter.com" in low or "x.com" in low:
        return "twitter"
    if "pinterest.com" in low or "pin.it" in low:
        return "pinterest"
    if "capcut.com" in low:
        return "capcut"
    if "snackvideo.com" in low or "sck.io" in low:
        return "snackvideo"
    if "terabox.com" in low or "1024tera.com" in low or "teraboxapp.com" in low:
        return "terabox"
    return "unsupported"


def cleanup_folder(folder: str):
    if os.path.exists(folder):
        shutil.rmtree(folder, ignore_errors=True)


def fetch_bytes(req_url: str, referer: str = "") -> tuple[bytes, str]:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(req_url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read(), (resp.headers.get("Content-Type") or "").lower()


def collect_image_urls(info: dict) -> list[str]:
    urls = []
    if not isinstance(info, dict):
        return urls

    entries = info.get("entries")
    sources = entries if isinstance(entries, list) and entries else [info]
    for item in sources:
        if not isinstance(item, dict):
            continue
        formats = item.get("formats")
        has_video = bool(formats) and any(
            (f.get("vcodec") and f.get("vcodec") != "none")
            for f in formats
            if isinstance(f, dict)
        )
        if not has_video:
            for key in ("url", "thumbnail", "display_url"):
                val = item.get(key)
                if isinstance(val, str) and val.startswith("http"):
                    urls.append(val)
            thumbs = item.get("thumbnails")
            if isinstance(thumbs, list) and thumbs:
                valid_thumbs = [t for t in thumbs if isinstance(t, dict) and t.get("url")]
                if valid_thumbs:
                    best = max(
                        valid_thumbs,
                        key=lambda t: (t.get("width") or 0) * (t.get("height") or 0),
                    )
                    if best["url"].startswith("http"):
                        urls.append(best["url"])

    seen = set()
    result = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            result.append(u)
    return result


def download_photo_fallback(url: str, info: dict | None, out_dir: str) -> list[dict]:
    photo_dir = os.path.join(out_dir, "photos")
    os.makedirs(photo_dir, exist_ok=True)
    opts = build_base_opts(os.path.join(photo_dir, "%(autonumber)03d_%(title).40s.%(ext)s"))
    opts.update({
        "skip_download": True,
        "writethumbnail": True,
    })
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception:
        pass

    found = []
    for root, _, fnames in os.walk(photo_dir):
        for fname in sorted(fnames):
            fpath = os.path.join(root, fname)
            ext = os.path.splitext(fpath)[1].lower()
            if os.path.isfile(fpath) and not fname.endswith(".part") and ext in IMAGE_EXTS:
                found.append({"path": fpath, "kind": "photo"})

    if not found and isinstance(info, dict):
        for idx, img_url in enumerate(collect_image_urls(info), start=1):
            try:
                data, ctype = fetch_bytes(img_url, "https://www.instagram.com/")
                if not data:
                    continue
                if "png" in ctype:
                    ext = ".png"
                elif "webp" in ctype:
                    ext = ".webp"
                else:
                    ext = ".jpg"
                fpath = os.path.join(photo_dir, f"{idx:03d}_foto{ext}")
                with open(fpath, "wb") as f:
                    f.write(data)
                found.append({"path": fpath, "kind": "photo"})
            except Exception:
                continue

    return found


def try_download_tiktok_music(info: dict | None, out_dir: str) -> list[dict]:
    if not isinstance(info, dict):
        return []

    audio_url = None
    for key in ("audio_url", "music_url", "song_url"):
        val = info.get(key)
        if isinstance(val, str) and val.startswith("http"):
            audio_url = val
            break

    formats = info.get("formats")
    if not audio_url and isinstance(formats, list):
        for fmt in reversed(formats):
            if isinstance(fmt, dict):
                vc = fmt.get("vcodec")
                ac = fmt.get("acodec")
                furl = fmt.get("url")
                if (
                    (not vc or vc == "none")
                    and ac
                    and ac != "none"
                    and isinstance(furl, str)
                    and furl.startswith("http")
                ):
                    audio_url = furl
                    break

    if not audio_url:
        return []

    music_dir = os.path.join(out_dir, "music")
    os.makedirs(music_dir, exist_ok=True)
    dest = os.path.join(music_dir, "tiktok_sound.mp3")
    try:
        data, _ = fetch_bytes(audio_url, "https://www.tiktok.com/")
        if data:
            with open(dest, "wb") as f:
                f.write(data)
            return [{"path": dest, "kind": "audio"}]
    except Exception:
        pass
    return []


def run_smart_download(url: str, out_dir: str, platform: str, mode: str = "auto") -> list[dict]:
    os.makedirs(out_dir, exist_ok=True)
    base_opts = build_base_opts(os.path.join(out_dir, "%(autonumber)03d_%(title).40s.%(ext)s"))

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
    no_video = False
    empty_media = False
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        msg = str(exc)
        low_msg = msg.lower()
        if "There is no video in this post" in msg or "no video" in low_msg:
            no_video = True
        elif "empty media response" in low_msg:
            empty_media = True
        else:
            raise

    items = []
    seen = set()
    photo_root = os.path.abspath(os.path.join(out_dir, "photos"))
    for root, _, fnames in os.walk(out_dir):
        if os.path.abspath(root).startswith(photo_root):
            continue
        for fname in sorted(fnames):
            fpath = os.path.join(root, fname)
            if not os.path.isfile(fpath) or fname.endswith(".part") or fpath in seen:
                continue
            ext = os.path.splitext(fpath)[1].lower()
            if ext in IMAGE_EXTS:
                kind = "photo"
            elif ext in AUDIO_EXTS or mode == "mp3":
                kind = "audio"
            else:
                kind = "video"
            seen.add(fpath)
            items.append({"path": fpath, "kind": kind})

    has_video = any(it["kind"] == "video" for it in items)
    if (no_video or empty_media or not has_video) and mode != "mp3":
        for p in download_photo_fallback(url, info, out_dir):
            if p["path"] not in seen:
                seen.add(p["path"])
                items.append(p)
        if platform == "tiktok":
            for m in try_download_tiktok_music(info, out_dir):
                if m["path"] not in seen:
                    seen.add(m["path"])
                    items.append(m)

    if empty_media and not items:
        raise RuntimeError("EMPTY_MEDIA_RESPONSE")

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

    sent = 0
    for item in items:
        fpath = item["path"]
        kind = item["kind"]
        if not os.path.exists(fpath):
            continue
        if os.path.getsize(fpath) > MAX_BYTES:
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
            sent += 1
        except Exception as err:
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Yah Jae, pas ngirim file sempat nyangkut nih 😅\nError: `{err}`",
                parse_mode="Markdown",
            )

    if sent == 0:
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
    url = extract_url(update.message.text or "")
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
        PENDING_YT[update.effective_user.id] = url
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

    status_messages = {
        "capcut": (
            "Oke Jae, aku coba cek link *CapCut*-nya dulu ya 🔍✨\n"
            "Kalau ternyata nggak bisa keambil, maafin ya Jae karena platform ini sering dibatesin aksesnya 🙏😅"
        ),
        "snackvideo": (
            "Oke Jae, aku coba cek link *SnackVideo*-nya dulu ya 🔍✨\n"
            "Kalau ternyata nggak bisa keambil, maafin ya Jae karena platform ini sering dibatesin aksesnya 🙏😅"
        ),
        "terabox": (
            "Oke Jae, aku coba cek link *Terabox*-nya dulu ya 🔍✨\n"
            "Kalau ternyata nggak bisa keambil, maafin ya Jae karena platform ini sering dibatesin aksesnya 🙏😅"
        ),
        "instagram": "Siap Jae! Lagi gas narik konten Instagram (Reels / Foto / Carousel / Story) nih 📸⚡",
        "tiktok": "Gaskeun Jae! Lagi ambil konten TikTok-nya nih (video / slide foto / musik) 🎵🔥",
        "facebook": "Otw Jae! Lagi proses ambil video/foto Facebook-nya nih 📘⚡",
        "twitter": "Sip Jae! Lagi narik media Twitter/X-nya dulu ya 🐦🔥",
        "pinterest": "Siap Jae! Lagi ngambil pin video/foto Pinterest-nya nih 📌✨",
    }
    await update.message.reply_text(status_messages[platform], parse_mode="Markdown")

    work_dir = f"dl_{update.effective_user.id}_{update.message.message_id}"
    try:
        items = await asyncio.to_thread(run_smart_download, url, work_dir, platform, "auto")
        if not items and platform in ("capcut", "snackvideo", "terabox"):
            await update.message.reply_text(
                f"Maaf banget ya Jae, untuk *{platform.capitalize()}* belum bisa aku download nih 🙏😅\n"
                "Coba kirim link IG / TikTok / YouTube / FB / Twitter / Pinterest ya Jae! ✨",
                parse_mode="Markdown",
            )
            return
        await send_downloaded_items(update, context, items, platform, "auto")
    except Exception as e:
        err_text = str(e)
        if "EMPTY_MEDIA_RESPONSE" in err_text:
            await update.message.reply_text(
                "Waduh Jae, Instagram ngirim respons kosong buat link ini 😅🙏\n"
                "Biasanya karena postingan privat/terbatas atau IP server lagi dibatesin sama IG. Coba link publik lain atau tes link TikTok/YouTube/FB/X/Pinterest ya Jae! ✨"
            )
        elif platform in ("capcut", "snackvideo", "terabox"):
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
    url = PENDING_YT.get(update.effective_user.id)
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

    work_dir = f"dl_yt_{update.effective_user.id}_{query.message.message_id}"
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

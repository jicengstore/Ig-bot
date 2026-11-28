import os
import re
import yt_dlp
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes

TOKEN = os.environ.get("TOKEN")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Halo Jae! Kirim aja link IG-nya, aku downloadin 🔥")

async def download(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if "instagram.com" not in text:
        await update.message.reply_text("Itu bukan link IG, Jae!")
        return
    
    await update.message.reply_text("Bentar Jae, lagi download... ⏳")
    
    ydl_opts = {
        'format': 'best',
        'outtmpl': 'video.%(ext)s',
        'quiet': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(text, download=True)
            filename = ydl.prepare_filename(info)
        
        with open(filename, 'rb') as f:
            await update.message.reply_video(video=f, caption="Nih Jae, udah jadi! 🔥")
        os.remove(filename)
    except Exception as e:
        await update.message.reply_text(f"Gagal Jae, linknya private kali? Error: {e}")

if __name__ == '__main__':
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, download))
    print("Bot jalan...")
    app.run_polling()

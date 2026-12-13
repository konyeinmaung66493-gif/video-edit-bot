import os
import subprocess
import tempfile
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

TOKEN = os.getenv("BOT_TOKEN") or "8556068345:AAG1R1LYt3tqnH7_iuwXjFuVa59Q2QlyAiI"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("KoNyeinMaung Video Bot အဆင်သင့်ဖြစ်ပါပြီ။ Video တစ်ခု ပို့ကြည့်ပါ။")


async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    video = update.message.video or update.message.document
    if not video:
        return

    await update.message.reply_text("Video ပြင်ဆင်နေပါတယ်...")
    tg_file = await video.get_file()

    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.join(tmpdir, "input_video")
        out_path = os.path.join(tmpdir, "output_video.mp4")
        await tg_file.download_to_drive(custom_path=in_path)

        cmd = [
            "ffmpeg", "-y", "-i", in_path,
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", out_path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)

        if res.returncode != 0 or not os.path.exists(out_path):
            await update.message.reply_text("Video ပြင်ဆင်ရာမှာ error တက်သွားပါတယ်။")
            return

        with open(out_path, "rb") as f:
            await update.message.reply_video(video=f, caption="ပြီးပါပြီ။")


def main() -> None:
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, handle_video))
    app.run_polling()


if __name__ == "__main__":
    main()

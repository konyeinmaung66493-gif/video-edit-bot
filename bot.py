import os
import re
import subprocess
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFont
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

BOT_TOKEN = os.getenv("8556068345:AAG1R1LYt3tqnH7_iuwXjFuVa59Q2QlyAiI", "YOUR_BOT_TOKEN_HERE")
WORK_DIR = Path("work")
FONT_DIR = Path("fonts")
WORK_DIR.mkdir(exist_ok=True)
FONT_DIR.mkdir(exist_ok=True)

# သင်ပေးထားသော / အသုံးပြုလိုသော ဖောင့်နာမည်များကို ဤနေရာတွင် တစ်ခါတည်း ထည့်ထားနိုင်ပါသည်
KNOWN_FONTS = [
    "Pyidaungsu",
    "NotoSansMyanmar-Regular",
    "Padauk-Regular",
    "MasterpieceUniSans",
    "MyanmarSagar",
    "Roboto-Regular",
    "Poppins-Regular",
]

CROP_RATIOS = {
    "4:3": (4, 3),
    "16:9": (16, 9),
    "9:16": (9, 16),
    "1:1": (1, 1),
    "3:4": (3, 4),
}

BG_COLORS = {
    "black": ("အနက် (Black)", "#000000"),
    "white": ("အဖြူ (White)", "#FFFFFF"),
    "navy": ("အပြာရင့် (Navy)", "#0F172A"),
    "rose": ("ပန်းရောင် (Rose)", "#3B0764"),
}


def get_font_choices() -> list[dict]:
    """fonts/ ဖိုဒါထဲရှိ ဖောင့်ဖိုင်များ နှင့် KNOWN_FONTS စာရင်းကို ပေါင်းစပ်ယူခြင်း"""
    choices = []
    seen_stems = set()

    disk_fonts = sorted(list(FONT_DIR.glob("*.ttf")) + list(FONT_DIR.glob("*.otf")))
    for f in disk_fonts:
        choices.append({"name": f.stem, "path": f})
        seen_stems.add(f.stem.lower())

    for name in KNOWN_FONTS:
        clean_name = Path(name).stem
        if clean_name.lower() not in seen_stems:
            matched_file = None
            for ext in (".ttf", ".otf"):
                candidate = FONT_DIR / f"{clean_name}{ext}"
                if candidate.exists():
                    matched_file = candidate
                    break
            choices.append({"name": clean_name, "path": matched_file})
            seen_stems.add(clean_name.lower())

    return choices


def create_font_preview(font_name: str, font_path: Path | None, sample_text: str, out_img: Path):
    img = Image.new("RGB", (720, 220), color="#18181B")
    draw = ImageDraw.Draw(img)
    try:
        if font_path and font_path.exists():
            font_title = ImageFont.truetype(str(font_path), 24)
            font_body = ImageFont.truetype(str(font_path), 38)
        else:
            font_title = ImageFont.load_default()
            font_body = ImageFont.load_default()
    except Exception:
        font_title = ImageFont.load_default()
        font_body = ImageFont.load_default()

    draw.text((24, 20), f"Font: {font_name}", fill="#A1A1AA", font=font_title)
    draw.text((24, 85), sample_text, fill="#FFFFFF", font=font_body)
    img.save(out_img)


def download_audio_from_url(url: str, out_base: Path) -> Path | None:
    out_template = str(out_base) + ".%(ext)s"
    cmd = ["yt-dlp", "-x", "--audio-format", "mp3", "-o", out_template, url]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0:
        mp3_path = Path(str(out_base) + ".mp3")
        if mp3_path.exists():
            return mp3_path
        for f in out_base.parent.glob(f"{out_base.name}.*"):
            return f

    try:
        resp = requests.get(url, timeout=30, stream=True)
        resp.raise_for_status()
        direct_path = Path(str(out_base) + ".mp3")
        with open(direct_path, "wb") as fp:
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    fp.write(chunk)
        if direct_path.exists() and direct_path.stat().st_size > 0:
            return direct_path
    except Exception:
        pass

    return None


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace("%", "\\%")
    )


def build_ffmpeg_command(
    video_in: Path,
    audio_in: Path | None,
    video_out: Path,
    apply_effects: bool,
    crop_key: str | None,
    bg_hex: str | None,
    caption_text: str | None,
    sub_text: str | None,
    font_path: Path | None,
):
    filters_chain = []
    current_label = "[0:v]"

    if apply_effects:
        filters_chain.append(
            f"{current_label}eq=brightness=0.04:contrast=1.15:saturation=1.25,"
            f"unsharp=5:5:0.8:3:3:0.4,vignette=PI/6[v_fx]"
        )
        current_label = "[v_fx]"

    if crop_key and crop_key in CROP_RATIOS:
        rw, rh = CROP_RATIOS[crop_key]
        filters_chain.append(
            f"{current_label}crop='if(gt(iw/ih,{rw}/{rh}),ih*{rw}/{rh},iw)':'if(gt(iw/ih,{rw}/{rh}),ih,iw*{rh}/{rw})'[v_crop]"
        )
        current_label = "[v_crop]"

    if bg_hex:
        clean_hex = bg_hex.lstrip("#")
        filters_chain.append(
            f"{current_label}pad=iw+80:ih+80:40:40:color=0x{clean_hex}[v_bg]"
        )
        current_label = "[v_bg]"

    font_arg = f":fontfile='{font_path.as_posix()}'" if font_path and font_path.exists() else ""

    if caption_text:
        safe_cap = escape_drawtext(caption_text)
        filters_chain.append(
            f"{current_label}drawtext=text='{safe_cap}'{font_arg}:fontcolor=white:fontsize=42:"
            f"x=(w-text_w)/2:y=h*0.14:box=1:boxcolor=black@0.55:boxborderw=10[v_cap]"
        )
        current_label = "[v_cap]"

    if sub_text:
        safe_sub = escape_drawtext(sub_text)
        filters_chain.append(
            f"{current_label}drawtext=text='{safe_sub}'{font_arg}:fontcolor=yellow:fontsize=34:"
            f"x=(w-text_w)/2:y=h*0.76:box=1:boxcolor=black@0.6:boxborderw=10[v_sub]"
        )
        current_label = "[v_sub]"

    cmd = ["ffmpeg", "-y", "-i", str(video_in)]
    if audio_in:
        cmd += ["-i", str(audio_in)]

    if filters_chain:
        filter_complex = ";".join(filters_chain)
        cmd += ["-filter_complex", filter_complex, "-map", current_label]
    else:
        cmd += ["-map", "0:v"]

    if audio_in:
        cmd += ["-map", "1:a?", "-shortest"]
    else:
        cmd += ["-map", "0:a?"]

    cmd += [
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k",
        str(video_out),
    ]
    return cmd


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "မင်္ဂလာပါ! Video Editing Bot မှ ကြိုဆိုပါတယ်။\n"
        "စတင်ရန် Video ဖိုင်တစ်ခုကို အရင်ပို့ပေးပါ။"
    )


async def handle_any_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    wait_msg = await update.message.reply_text("ခဏစောင့်ပေးပါဦး...")
    ud = context.user_data
    step = ud.get("step")

    is_video = bool(update.message.video) or (
        bool(update.message.document)
        and bool(update.message.document.mime_type)
        and "video" in update.message.document.mime_type
    )
    if is_video and step != "await_music":
        media = update.message.video or update.message.document
        v_path = WORK_DIR / f"{update.effective_user.id}_input.mp4"
        tg_file = await media.get_file()
        await tg_file.download_to_drive(custom_path=str(v_path))

        ud.clear()
        ud["video_path"] = str(v_path)
        ud["apply_effects"] = True
        ud["step"] = "await_music"

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("သီချင်း မထည့်ဘဲ ကျော်မည် (Skip)", callback_data="music_skip")]
        ])
        await wait_msg.edit_text(
            "Video လက်ခံရရှိပါပြီ။ Effects ထည့်ပေးရန် မှတ်သားထားပါတယ်။\n\n"
            "ဘယ်သီချင်းကို ထည့်ပေးရမလဲ?\n"
            "Video (MP4), Audio (MP3/Voice) သို့မဟုတ် သီချင်းလင့်ခ် တစ်ခုခု ပို့ပေးပါ။",
            reply_markup=kb
        )
        return

    if step == "await_music":
        audio_obj = (
            update.message.audio
            or update.message.voice
            or update.message.video
            or update.message.document
        )
        if audio_obj:
            ext = ".mp3" if (update.message.audio or update.message.voice) else ".mp4"
            a_path = WORK_DIR / f"{update.effective_user.id}_music{ext}"
            tg_file = await audio_obj.get_file()
            await tg_file.download_to_drive(custom_path=str(a_path))
            ud["audio_path"] = str(a_path)
            ud["step"] = None
            await wait_msg.edit_text("သီချင်းဖိုင်ကို လက်ခံရရှိပါပြီ။")
            await ask_crop_ratio(wait_msg)
            return

        if update.message.text:
            url_match = re.search(r"(https?://\S+)", update.message.text.strip())
            if url_match:
                url = url_match.group(1)
                await wait_msg.edit_text("လင့်ခ်မှ သီချင်းကို ရယူနေပါသည်... ခဏစောင့်ပေးပါ။")
                out_base = WORK_DIR / f"{update.effective_user.id}_link_music"
                dl_path = download_audio_from_url(url, out_base)
                if dl_path and dl_path.exists():
                    ud["audio_path"] = str(dl_path)
                    ud["step"] = None
                    await wait_msg.edit_text("လင့်ခ်မှ သီချင်းကို ရရှိပါပြီ။")
                    await ask_crop_ratio(wait_msg)
                    return
                else:
                    await wait_msg.edit_text(
                        "ထိုလင့်ခ်မှ သီချင်းကို ဒေါင်းလုဒ်လုပ်၍ မရပါ။\n"
                        "MP4, MP3 သို့မဟုတ် အခြားသီချင်းလင့်ခ် တစ်ခုခု ထပ်ပို့ပေးပါ။"
                    )
                    return

        await wait_msg.edit_text(
            "ကျေးဇူးပြု၍ Video (MP4), MP3 သို့မဟုတ် သီချင်းလင့်ခ် တစ်ခုခု ပို့ပေးပါ။"
        )
        return

    if step == "await_custom_caption" and update.message.text:
        ud["caption_text"] = update.message.text.strip()
        ud["step"] = None
        await wait_msg.edit_text("စာတန်းကို မှတ်သားပြီးပါပြီ။")
        await ask_font_choice(wait_msg, ud)
        return

    if step == "await_lyrics_input" and update.message.text:
        raw_text = update.message.text.strip()
        mode = ud.get("lyrics_mode", "en_mm")
        if mode == "en_mm" and "|" in raw_text:
            en_part, mm_part = [x.strip() for x in raw_text.split("|", 1)]
            ud["sub_text"] = f"{en_part}\n{mm_part}"
        else:
            ud["sub_text"] = raw_text
        ud["step"] = None
        await wait_msg.edit_text("သီချင်းစာသားကို မှတ်သားပြီးပါပြီ။")
        await ask_font_choice(wait_msg, ud)
        return

    await wait_msg.edit_text(
        "ကျေးဇူးပြု၍ Video ဖိုင်တစ်ခုကို အရင်ပို့ပေးပါ (သို့မဟုတ် /start နှိပ်ပါ)။"
    )


async def ask_crop_ratio(msg):
    buttons = [
        [
            InlineKeyboardButton("4:3", callback_data="crop_4:3"),
            InlineKeyboardButton("16:9", callback_data="crop_16:9"),
            InlineKeyboardButton("9:16", callback_data="crop_9:16"),
        ],
        [
            InlineKeyboardButton("1:1", callback_data="crop_1:1"),
            InlineKeyboardButton("3:4", callback_data="crop_3:4"),
            InlineKeyboardButton("မူလအတိုင်း", callback_data="crop_none"),
        ],
    ]
    await msg.edit_text("Crop Ratio ရွေးချယ်ပါ-", reply_markup=InlineKeyboardMarkup(buttons))


async def ask_bg_color(msg):
    buttons = [
        [
            InlineKeyboardButton(BG_COLORS["black"][0], callback_data="bg_black"),
            InlineKeyboardButton(BG_COLORS["white"][0], callback_data="bg_white"),
        ],
        [
            InlineKeyboardButton(BG_COLORS["navy"][0], callback_data="bg_navy"),
            InlineKeyboardButton(BG_COLORS["rose"][0], callback_data="bg_rose"),
        ],
        [InlineKeyboardButton("Color မပြောင်းပါ (Skip)", callback_data="bg_none")],
    ]
    await msg.edit_text("Video နောက်ခံ Color ကို ရွေးချယ်ပါ-", reply_markup=InlineKeyboardMarkup(buttons))


async def ask_text_mode(msg):
    buttons = [
        [InlineKeyboardButton("ကိုယ်ပိုင်စာတန်း ထိုးမည်", callback_data="mode_caption")],
        [InlineKeyboardButton("သီချင်းစာသား (Lyrics) စာတန်းထိုးမည်", callback_data="mode_lyrics")],
        [InlineKeyboardButton("စာတန်းမထိုးဘဲ ဖန်တီးမည် (Render)", callback_data="mode_render")],
    ]
    await msg.edit_text("စာတန်းထိုးခြင်း ရွေးချယ်စရာများ-", reply_markup=InlineKeyboardMarkup(buttons))


async def ask_font_choice(msg, ud):
    choices = get_font_choices()
    if not choices:
        await render_final_video(msg, ud)
        return

    sample = ud.get("caption_text") or ud.get("sub_text") or "နမူနာ Sample Text"
    first_line = sample.splitlines()[0][:28]
    preview_img = WORK_DIR / f"{msg.chat_id}_font_preview.png"
    create_font_preview(choices[0]["name"], choices[0]["path"], first_line, preview_img)

    rows = []
    for idx, item in enumerate(choices[:8]):
        rows.append([InlineKeyboardButton(f"Font: {item['name']}", callback_data=f"font_{idx}")])
    rows.append([InlineKeyboardButton("Default Font သုံးမည်", callback_data="font_none")])

    await msg.reply_photo(
        photo=open(preview_img, "rb"),
        caption="ဖောင့်နမူနာ ပုံစံအလိုက် ကြိုက်နှစ်သက်ရာ ဖောင့်ကို ရွေးချယ်ပါ-",
        reply_markup=InlineKeyboardMarkup(rows)
    )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ud = context.user_data
    data = query.data

    if "video_path" not in ud:
        await query.message.edit_text("Session ကုန်သွားပါပြီ။ Video ဖိုင်ကို ပြန်ပို့ပေးပါ။")
        return

    if data == "music_skip":
        ud["audio_path"] = None
        ud["step"] = None
        await ask_crop_ratio(query.message)

    elif data.startswith("crop_"):
        val = data.split("_", 1)[1]
        ud["crop"] = None if val == "none" else val
        await ask_bg_color(query.message)

    elif data.startswith("bg_"):
        val = data.split("_", 1)[1]
        ud["bg_hex"] = None if val == "none" else BG_COLORS[val][1]
        await ask_text_mode(query.message)

    elif data == "mode_caption":
        ud["step"] = "await_custom_caption"
        await query.message.edit_text(
            "Video ပေါ်တွင် ထိုးလိုသော စာတန်းကို ရိုက်ပို့ပေးပါ။\n"
            "(ဥပမာ- ငါမင်းကိုချစ်တယ်)"
        )

    elif data == "mode_lyrics":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("English သီးသန့်", callback_data="lyr_en")],
            [InlineKeyboardButton("Myanmar စာသီးသန့်", callback_data="lyr_mm")],
            [InlineKeyboardButton("English + အောက်တွင် Myanmar ဘာသာပြန်", callback_data="lyr_en_mm")],
        ])
        await query.message.edit_text("သီချင်းစာသား စာတန်းထိုး ပုံစံကို ရွေးချယ်ပါ-", reply_markup=kb)

    elif data.startswith("lyr_"):
        mode = data.split("_", 1)[1]
        ud["lyrics_mode"] = mode
        ud["step"] = "await_lyrics_input"
        hint = (
            "English စာသားကို `|` ခြားပြီး မြန်မာဘာသာပြန်နှင့်တွဲ၍ ပို့ပေးပါ။\n"
            "ဥပမာ- `I still love you | မင်းကို ငါချစ်နေတုန်းပဲ`"
            if mode == "en_mm"
            else "ထည့်သွင်းလိုသော သီချင်းစာသားကို ပို့ပေးပါ။"
        )
        await query.message.edit_text(hint)

    elif data == "mode_render":
        await render_final_video(query.message, ud)

    elif data.startswith("font_"):
        val = data.split("_", 1)[1]
        if val == "none":
            ud["font_path"] = None
        else:
            choices = get_font_choices()
            idx = int(val)
            if idx < len(choices) and choices[idx]["path"]:
                ud["font_path"] = str(choices[idx]["path"])
            else:
                ud["font_path"] = None
        await render_final_video(query.message, ud)


async def render_final_video(msg, ud):
    status = await msg.reply_text("ခဏစောင့်ပေးပါဦး... Effects, သီချင်း နှင့် စာတန်းများ ပေါင်းစပ်နေပါတယ်။")
    v_in = Path(ud["video_path"])
    a_in = Path(ud["audio_path"]) if ud.get("audio_path") else None
    font_p = Path(ud["font_path"]) if ud.get("font_path") else None
    v_out = WORK_DIR / f"{msg.chat_id}_final.mp4"

    cmd = build_ffmpeg_command(
        video_in=v_in,
        audio_in=a_in,
        video_out=v_out,
        apply_effects=ud.get("apply_effects", True),
        crop_key=ud.get("crop"),
        bg_hex=ud.get("bg_hex"),
        caption_text=ud.get("caption_text"),
        sub_text=ud.get("sub_text"),
        font_path=font_p,
    )

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not v_out.exists():
        await status.edit_text(f"Video ပြုပြင်ရာတွင် အမှားဖြစ်သွားပါသည်-\n{proc.stderr[-500:]}")
        return

    await status.edit_text("ပြီးပါပြီ။ ပြင်ဆင်ပြီးသော Video ကို ပို့ပေးနေပါသည်...")
    await msg.reply_video(video=open(v_out, "rb"), caption="ပြီးပါပြီ။")


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_any_message))
    app.run_polling()


if __name__ == "__main__":
    main()

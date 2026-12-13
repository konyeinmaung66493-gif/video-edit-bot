from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import re
import subprocess
import threading

from PIL import Image, ImageDraw, ImageFont
import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "8556068345:AAG1R1LYt3tqnH7_iuwXjFuVa59Q2QlyAiI")
WORK_DIR = Path("work")
FONT_DIR = Path("fonts")
WORK_DIR.mkdir(exist_ok=True)
FONT_DIR.mkdir(exist_ok=True)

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
    "rose": ("ခရမ်း/ပန်းရင့် (Rose)", "#3B0764"),
}

FONT_STYLES = [
    {
        "key": "pyidaungsu",
        "label": "ပြည်ထောင်စု (ရိုးရှင်းလှပ)",
        "stems": ["Pyidaungsu"],
    },
    {
        "key": "noto_mm",
        "label": "Noto Sans (ခေတ်မီ အလှစာလုံး)",
        "stems": ["NotoSansMyanmar-Regular", "NotoSansMyanmar"],
    },
    {
        "key": "padauk",
        "label": "Padauk (အနုပညာဆန် အလှ)",
        "stems": ["Padauk-Regular", "Padauk"],
    },
    {
        "key": "masterpiece",
        "label": "Masterpiece Uni Sans (ထင်ရှားလှပ)",
        "stems": ["MasterpieceUniSans"],
    },
    {
        "key": "myanmarsagar",
        "label": "Myanmar Sagar (စာလုံးသွယ် အလှ)",
        "stems": ["MyanmarSagar"],
    },
    {
        "key": "roboto",
        "label": "Roboto (English ခေတ်မီ)",
        "stems": ["Roboto-Regular", "Roboto"],
    },
    {
        "key": "poppins",
        "label": "Poppins (English အလှလုံးဝိုင်း)",
        "stems": ["Poppins-Regular", "Poppins"],
    },
]

FALLBACK_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Regular.otf",
    "/usr/share/fonts/truetype/padauk/Padauk-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/mm3.ttf",
    "C:/Windows/Fonts/Pyidaungsu-2.5.3_Regular.ttf",
]

FONT_COLORS = {
    "gold": ("ရွှေဝါရောင် (Gold)", "#FACC15", "yellow"),
    "white": ("အဖြူရောင် (Pure White)", "#FFFFFF", "white"),
    "sky": ("မိုးပြာနု (Sky Blue)", "#7DD3FC", "deepskyblue"),
    "rose_light": ("ပန်းနုရောင် (Soft Rose)", "#FDA4AF", "pink"),
    "mint": ("စိမ်းနုရောင် (Mint)", "#86EFAC", "lightgreen"),
    "dark": ("အနက်ရင့် (Dark)", "#111827", "black"),
}

RECOMMENDED_FONT_COLORS_BY_BG = {
    "black": ["gold", "white", "sky", "rose_light"],
    "navy": ["gold", "white", "sky", "mint"],
    "rose": ["white", "gold", "sky", "mint"],
    "white": ["dark", "navy", "rose_light", "gold"],
    None: ["gold", "white", "sky", "dark"],
}


def start_health_server():
  port = int(os.environ.get("PORT", 10000))

  class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):
      self.send_response(200)
      self.end_headers()
      self.wfile.write(b"OK")

    def do_HEAD(self):
      self.send_response(200)
      self.end_headers()

    def log_message(self, format, *args):
      return

  server = HTTPServer(("0.0.0.0", port), HealthHandler)
  threading.Thread(target=server.serve_forever, daemon=True).start()


def resolve_font_file(stems: list[str]) -> Path | None:
  for stem in stems:
    for ext in (".ttf", ".otf"):
      p = FONT_DIR / f"{stem}{ext}"
      if p.exists():
        return p

  for fb in FALLBACK_FONT_CANDIDATES:
    p = Path(fb)
    if p.exists():
      return p
  return None


def get_font_choices() -> list[dict]:
  choices = []
  used_paths = set()

  for style in FONT_STYLES:
    resolved = resolve_font_file(style["stems"])
    choices.append({
        "name": style["label"],
        "path": resolved,
    })
    if resolved:
      used_paths.add(str(resolved).lower())

  disk_fonts = sorted(
      list(FONT_DIR.glob("*.ttf")) + list(FONT_DIR.glob("*.otf"))
  )
  for f in disk_fonts:
    if str(f).lower() not in used_paths:
      choices.append({
          "name": f"{f.stem} (ဖိုင်တွဲမှ ဖောင့်)",
          "path": f,
      })
      used_paths.add(str(f).lower())

  return choices


def get_recommended_font_colors(
    bg_key: str | None,
) -> list[tuple[str, str, str, str]]:
  keys = RECOMMENDED_FONT_COLORS_BY_BG.get(
      bg_key, ["gold", "white", "sky", "dark"]
  )
  ordered = []
  for k in keys:
    if k in FONT_COLORS:
      label, hex_c, ff_c = FONT_COLORS[k]
      ordered.append((k, f"★ {label}", hex_c, ff_c))
  for k, (label, hex_c, ff_c) in FONT_COLORS.items():
    if k not in keys:
      ordered.append((k, label, hex_c, ff_c))
  return ordered


def verify_caption_or_lyrics(
    raw_text: str | None, is_lyrics: bool = False, lyrics_mode: str = "en_mm"
) -> tuple[bool, str, str]:
  if not raw_text or not raw_text.strip():
    return (
        False,
        "",
        "စာသား ဗလာဖြစ်နေပါသည်။ ကျေးဇူးပြု၍ စာသား မှန်ကန်စွာ ထည့်ပေးပါ။",
    )

  cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw_text).strip()
  cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

  if len(cleaned) > 240:
    return (
        False,
        cleaned[:240],
        "စာသား အလွန်ရှည်နေပါသည် (အများဆုံး ၂၄၀ လုံးအထိသာ)။ တိုတိုရှင်းရှင်း ပြန်ပို့ပေးပါ။",
    )

  if is_lyrics and lyrics_mode == "en_mm" and "|" in cleaned:
    parts = [p.strip() for p in cleaned.split("|", 1)]
    if not parts[0] or not parts[1]:
      return (
          False,
          "",
          "English နှင့် Myanmar စာသား နှစ်ဖက်လုံး ပြည့်စုံစွာ ထည့်ပါ (ဥပမာ- `I miss you | မင်းကို လွမ်းတယ်`)။",
      )
    cleaned = f"{parts[0]}\n{parts[1]}"

  return True, cleaned, "စာသား မှန်ကန်စွာ စစ်ဆေးပြီးပါပြီ။"


def create_font_preview(
    font_name: str,
    font_path: Path | None,
    sample_text: str,
    out_img: Path,
    text_color_hex: str = "#FACC15",
    bg_color_hex: str = "#18181B",
):
  bg_fill = bg_color_hex if bg_color_hex else "#18181B"
  if bg_fill.upper() == "#FFFFFF":
    bg_fill = "#E5E7EB"
  img = Image.new("RGB", (760, 240), color=bg_fill)
  draw = ImageDraw.Draw(img)

  title_font_path = font_path or resolve_font_file(["NotoSansMyanmar-Regular"])
  body_font_path = font_path or resolve_font_file(
      ["Padauk-Regular", "NotoSansMyanmar-Regular"]
  )

  try:
    font_title = (
        ImageFont.truetype(str(title_font_path), 24)
        if title_font_path and title_font_path.exists()
        else ImageFont.load_default()
    )
  except Exception:
    font_title = ImageFont.load_default()

  try:
    font_body = (
        ImageFont.truetype(str(body_font_path), 40)
        if body_font_path and body_font_path.exists()
        else ImageFont.load_default()
    )
  except Exception:
    font_body = ImageFont.load_default()

  title_color = "#111827" if bg_fill == "#E5E7EB" else "#A1A1AA"
  draw.text((24, 22), f"ပုံစံ: {font_name}", fill=title_color, font=font_title)
  draw.text((24, 92), sample_text, fill=text_color_hex, font=font_body)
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
      .replace("[", "\\[")
      .replace("]", "\\]")
  )


def build_verified_color_filters(
    apply_effects: bool, crop_key: str | None, bg_hex: str | None
) -> tuple[list[str], str]:
  filters_chain = []
  current_label = "[0:v]"

  if apply_effects:
    if bg_hex and bg_hex.upper() == "#FFFFFF":
      eq_str = "brightness=0.02:contrast=1.12:saturation=1.18"
    elif bg_hex and bg_hex.upper() in ("#0F172A", "#3B0764"):
      eq_str = "brightness=0.05:contrast=1.14:saturation=1.22"
    else:
      eq_str = "brightness=0.04:contrast=1.15:saturation=1.20"

    filters_chain.append(
        f"{current_label}eq={eq_str},unsharp=5:5:0.7:3:3:0.3,vignette=PI/7[v_fx]"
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

  return filters_chain, current_label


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
    font_color_ff: str = "yellow",
):
  filters_chain, current_label = build_verified_color_filters(
      apply_effects=apply_effects,
      crop_key=crop_key,
      bg_hex=bg_hex,
  )

  font_arg = (
      f":fontfile='{font_path.as_posix()}'"
      if font_path and font_path.exists()
      else ""
  )

  if caption_text:
    safe_cap = escape_drawtext(caption_text)
    filters_chain.append(
        f"{current_label}drawtext=text='{safe_cap}'{font_arg}:fontcolor={font_color_ff}:fontsize=42:"
        f"x=(w-text_w)/2:y=h*0.14:box=1:boxcolor=black@0.55:boxborderw=10[v_cap]"
    )
    current_label = "[v_cap]"

  if sub_text:
    safe_sub = escape_drawtext(sub_text)
    filters_chain.append(
        f"{current_label}drawtext=text='{safe_sub}'{font_arg}:fontcolor={font_color_ff}:fontsize=34:"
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
      "-c:v",
      "libx264",
      "-preset",
      "ultrafast",
      "-crf",
      "25",
      "-threads",
      "2",
      "-c:a",
      "aac",
      "-b:a",
      "128k",
      str(video_out),
  ]
  return cmd


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
  context.user_data.clear()
  await update.message.reply_text(
      "မင်္ဂလာပါ! Video Editing Bot မှ ကြိုဆိုပါတယ်။\n"
      "စတင်ရန် Video ဖိုင်တစ်ခုကို အရင်ပို့ပေးပါ။"
  )


async def handle_any_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
):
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

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "သီချင်း မထည့်ဘဲ ကျော်မည် (Skip)", callback_data="music_skip"
        )
    ]])
    await wait_msg.edit_text(
        "Video လက်ခံရရှိပါပြီ။ Color Effects ကို လိုက်ဖက်အောင် ထည့်ပေးရန် မှတ်သားထားပါတယ်။\n\n"
        "ဘယ်သီချင်းကို ထည့်ပေးရမလဲ?\n"
        "Video (MP4), Audio (MP3/Voice) သို့မဟုတ် သီချင်းလင့်ခ် တစ်ခုခု ပို့ပေးပါ။",
        reply_markup=kb,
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
        await wait_msg.edit_text(
            "လင့်ခ်မှ သီချင်းကို ရယူနေပါသည်... ခဏစောင့်ပေးပါ။"
        )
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
    ok, cleaned, msg_txt = verify_caption_or_lyrics(
        update.message.text, is_lyrics=False
    )
    if not ok:
      await wait_msg.edit_text(msg_txt)
      return
    ud["caption_text"] = cleaned
    ud["step"] = None
    await wait_msg.edit_text(f"{msg_txt}\nစာတန်း: {cleaned}")
    await ask_font_choice(wait_msg, ud)
    return

  if step == "await_lyrics_input" and update.message.text:
    mode = ud.get("lyrics_mode", "en_mm")
    ok, cleaned, msg_txt = verify_caption_or_lyrics(
        update.message.text, is_lyrics=True, lyrics_mode=mode
    )
    if not ok:
      await wait_msg.edit_text(msg_txt)
      return
    ud["sub_text"] = cleaned
    ud["step"] = None
    await wait_msg.edit_text(f"{msg_txt}\nသီချင်းစာသား:\n{cleaned}")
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
  await msg.edit_text(
      "Crop Ratio ရွေးချယ်ပါ-", reply_markup=InlineKeyboardMarkup(buttons)
  )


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
  await msg.edit_text(
      "Video နောက်ခံ Color ကို ရွေးချယ်ပါ-",
      reply_markup=InlineKeyboardMarkup(buttons),
  )


async def ask_text_mode(msg):
  buttons = [
      [
          InlineKeyboardButton(
              "ကိုယ်ပိုင်စာတန်း ထိုးမည်", callback_data="mode_caption"
          )
      ],
      [
          InlineKeyboardButton(
              "သီချင်းစာသား (Lyrics) စာတန်းထိုးမည်", callback_data="mode_lyrics"
          )
      ],
      [
          InlineKeyboardButton(
              "စာတန်းမထိုးဘဲ ဖန်တီးမည် (Render)", callback_data="mode_render"
          )
      ],
  ]
  await msg.edit_text(
      "စာတန်းထိုးခြင်း ရွေးချယ်စရာများ-",
      reply_markup=InlineKeyboardMarkup(buttons),
  )


async def ask_font_choice(msg, ud):
  choices = get_font_choices()
  if not choices:
    await ask_font_color_choice(msg, ud)
    return

  sample = (
      ud.get("caption_text") or ud.get("sub_text") or "မင်္ဂလာပါ - အလှဖောင့် နမူနာ"
  )
  first_line = sample.splitlines()[0][:28]
  preview_img = WORK_DIR / f"{msg.chat_id}_font_list_preview.png"
  create_font_preview(
      choices[0]["name"],
      choices[0]["path"],
      first_line,
      preview_img,
      text_color_hex=ud.get("font_color_hex", "#FACC15"),
      bg_color_hex=ud.get("bg_hex"),
  )

  rows = []
  for idx, item in enumerate(choices[:8]):
    rows.append([
        InlineKeyboardButton(
            f"ပုံစံ: {item['name']}", callback_data=f"font_sample_{idx}"
        )
    ])
  rows.append([
      InlineKeyboardButton(
          "Default ဖောင့်သုံးမည်", callback_data="font_sample_none"
      )
  ])

  with open(preview_img, "rb") as photo_fp:
    await msg.reply_photo(
        photo=photo_fp,
        caption=(
            "စမ်းသပ်ကြည့်လိုသော ဖောင့်ပုံစံကို ရွေးပါ။\n"
            "ရွေးချယ်ပြီးပါက နမူနာစာသား ပြပေးပြီး ကြိုက်မကြိုက် မေးပါမယ်။"
        ),
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def send_font_sample_check(
    msg, ud, font_label: str, font_path_str: str | None
):
  ud["pending_font_path"] = font_path_str
  ud["pending_font_label"] = font_label

  sample = (
      ud.get("caption_text") or ud.get("sub_text") or "မင်္ဂလာပါ - အလှဖောင့် နမူနာ"
  )
  first_line = sample.splitlines()[0][:28]
  sample_img = WORK_DIR / f"{msg.chat_id}_selected_font_sample.png"
  font_p = Path(font_path_str) if font_path_str else None

  create_font_preview(
      font_label,
      font_p,
      first_line,
      sample_img,
      text_color_hex=ud.get("font_color_hex", "#FACC15"),
      bg_color_hex=ud.get("bg_hex"),
  )

  kb = InlineKeyboardMarkup([
      [
          InlineKeyboardButton(
              "ကြိုက်တယ် (ကာလာရွေးရန် ဆက်သွားမည်)", callback_data="font_confirm"
          )
      ],
      [
          InlineKeyboardButton(
              "မကြိုက်ဘူး (အခြားဖောင့် ပြန်ရွေးမည်)", callback_data="font_retry"
          )
      ],
  ])

  with open(sample_img, "rb") as photo_fp:
    await msg.reply_photo(
        photo=photo_fp,
        caption=(
            f"ရွေးထားသော ဖောင့်: {font_label}\n"
            "စာသားထွက်လာမည့် ပုံစံကို ကြည့်ပြီး ကြိုက်ပါသလား?"
        ),
        reply_markup=kb,
    )


async def ask_font_color_choice(msg, ud):
  colors = get_recommended_font_colors(ud.get("bg_key"))
  rows = []
  for key, label, _hex_c, _ff_c in colors:
    rows.append(
        [InlineKeyboardButton(f"ကာလာ: {label}", callback_data=f"fcolor_{key}")]
    )

  await msg.reply_text(
      "Video နဲ့ လိုက်ဖက်မည့် ဖောင့်ကာလာကို ရွေးချယ်ပါ (★ ပါသော အရောင်များမှာ လိုက်ဖက်ဆုံး ဖြစ်ပါသည်)-",
      reply_markup=InlineKeyboardMarkup(rows),
  )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
  query = update.callback_query
  await query.answer()
  ud = context.user_data
  data = query.data

  if "video_path" not in ud:
    await query.message.edit_text(
        "Session ကုန်သွားပါပြီ။ Video ဖိုင်ကို ပြန်ပို့ပေးပါ။"
    )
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
    if val == "none":
      ud["bg_key"] = None
      ud["bg_hex"] = None
    else:
      ud["bg_key"] = val
      ud["bg_hex"] = BG_COLORS[val][1]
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
        [
            InlineKeyboardButton(
                "English + အောက်တွင် Myanmar ဘာသာပြန်", callback_data="lyr_en_mm"
            )
        ],
    ])
    await query.message.edit_text(
        "သီချင်းစာသား စာတန်းထိုး ပုံစံကို ရွေးချယ်ပါ-", reply_markup=kb
    )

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

  elif data.startswith("font_sample_"):
    val = data.split("font_sample_", 1)[1]
    if val == "none":
      await send_font_sample_check(query.message, ud, "Default Font", None)
    else:
      choices = get_font_choices()
      idx = int(val)
      if idx < len(choices):
        chosen = choices[idx]
        chosen_path = str(chosen["path"]) if chosen["path"] else None
        await send_font_sample_check(
            query.message, ud, chosen["name"], chosen_path
        )
      else:
        await send_font_sample_check(query.message, ud, "Default Font", None)

  elif data == "font_confirm":
    ud["font_path"] = ud.get("pending_font_path")
    await ask_font_color_choice(query.message, ud)

  elif data == "font_retry":
    await ask_font_choice(query.message, ud)

  elif data.startswith("fcolor_"):
    ckey = data.split("fcolor_", 1)[1]
    if ckey in FONT_COLORS:
      clabel, chex, cff = FONT_COLORS[ckey]
      ud["font_color_hex"] = chex
      ud["font_color_ff"] = cff
      await query.message.edit_text(
          f"ဖောင့်ကာလာ '{clabel}' ကို ရွေးချယ်ပြီးပါပြီ။ Video ဖန်တီးနေပါသည်..."
      )
    await render_final_video(query.message, ud)


def cleanup_temp_files(chat_id: int, ud: dict):
  for key in ("video_path", "audio_path"):
    p_str = ud.get(key)
    if p_str:
      try:
        Path(p_str).unlink(missing_ok=True)
      except Exception:
        pass
  for f in WORK_DIR.glob(f"{chat_id}_*"):
    try:
      f.unlink(missing_ok=True)
    except Exception:
      pass


async def render_final_video(msg, ud):
  cap_ok, cap_clean, cap_msg = (
      verify_caption_or_lyrics(ud.get("caption_text"), is_lyrics=False)
      if ud.get("caption_text") is not None
      else (True, None, "")
  )
  sub_ok, sub_clean, sub_msg = (
      verify_caption_or_lyrics(
          ud.get("sub_text"),
          is_lyrics=True,
          lyrics_mode=ud.get("lyrics_mode", "en_mm"),
      )
      if ud.get("sub_text") is not None
      else (True, None, "")
  )

  if not cap_ok or not sub_ok:
    err_detail = cap_msg if not cap_ok else sub_msg
    await msg.reply_text(f"စာသားစစ်ဆေးချက် မအောင်မြင်ပါ-\n{err_detail}")
    return

  status = await msg.reply_text(
      "ခဏစောင့်ပေးပါဦး... Color Effects, သီချင်း နှင့် စာတန်းများကို စစ်ဆေးပေါင်းစပ်နေပါတယ်။"
  )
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
      caption_text=cap_clean,
      sub_text=sub_clean,
      font_path=font_p,
      font_color_ff=ud.get("font_color_ff", "yellow"),
  )

  proc = subprocess.run(cmd, capture_output=True, text=True)
  if proc.returncode != 0 or not v_out.exists():
    cleanup_temp_files(msg.chat_id, ud)
    await status.edit_text(
        f"Video ပြုပြင်ရာတွင် အမှားဖြစ်သွားပါသည်-\n{proc.stderr[-500:]}"
    )
    return

  await status.edit_text(
      "ပြီးပါပြီ။ ပြင်ဆင်ပြီးသော Video ကို ပို့ပေးနေပါသည်..."
  )
  with open(v_out, "rb") as vid_fp:
    await msg.reply_video(video=vid_fp, caption="ပြီးပါပြီ။")

  cleanup_temp_files(msg.chat_id, ud)
  ud.clear()


def main():
  start_health_server()
  app = Application.builder().token(BOT_TOKEN).build()
  app.add_handler(CommandHandler("start", start))
  app.add_handler(CallbackQueryHandler(on_callback))
  app.add_handler(
      MessageHandler(filters.ALL & ~filters.COMMAND, handle_any_message)
  )
  app.run_polling()


if __name__ == "__main__":
  main()

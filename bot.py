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

DEFAULT_SAMPLE_TEXT = "ဘဝကိုအကောင်းဆုံးဖြစ်အောင်ကြိုးစားခဲ့ပြီးပြီပဲ"

DEFAULT_AUTO_LINES = [
    "ဖြစ်လေရာဘဝ",
    "ဖြစ်ရာအခြေအနေဘဝဆိုတာ",
    "ကြိုးစားမှုတိုင်းမှာ",
    "အဓိပ္ပာယ်တစ်ခုစီ ရှိတယ်",
]

ONLINE_MM_FONT_URLS = [
    (
        "NotoSansMyanmar-Regular.ttf",
        "https://github.com/google/fonts/raw/main/ofl/notosansmyanmar/NotoSansMyanmar%5Bwght%5D.ttf",
    ),
    (
        "Padauk-Regular.ttf",
        "https://github.com/google/fonts/raw/main/ofl/padauk/Padauk-Regular.ttf",
    ),
]

FALLBACK_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/noto/NotoSansMyanmar-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansMyanmar-Regular.otf",
    "/usr/share/fonts/truetype/padauk/Padauk-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/mm3.ttf",
    "C:/Windows/Fonts/Pyidaungsu-2.5.3_Regular.ttf",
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
    "rose": ("ခရမ်း/ပန်းရင့် (Rose)", "#3B0764"),
}

FONT_STYLES = [
    {
        "key": "pyidaungsu",
        "label": "ပြည်ထောင်စု (ရိုးရှင်းလှပ)",
        "stems": ["Pyidaungsu", "NotoSansMyanmar-Regular"],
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
        "stems": ["MasterpieceUniSans", "Padauk-Regular"],
    },
    {
        "key": "myanmarsagar",
        "label": "Myanmar Sagar (စာလုံးသွယ် အလှ)",
        "stems": ["MyanmarSagar", "NotoSansMyanmar-Regular"],
    },
    {
        "key": "roboto",
        "label": "Roboto (English + Myanmar)",
        "stems": ["Roboto-Regular", "NotoSansMyanmar-Regular"],
    },
    {
        "key": "poppins",
        "label": "Poppins (အလှလုံးဝိုင်း)",
        "stems": ["Poppins-Regular", "Padauk-Regular"],
    },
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


def ensure_myanmar_font() -> Path | None:
  for filename, _url in ONLINE_MM_FONT_URLS:
    p = FONT_DIR / filename
    if p.exists() and p.stat().st_size > 10000:
      return p

  for filename, url in ONLINE_MM_FONT_URLS:
    target = FONT_DIR / filename
    try:
      resp = requests.get(url, timeout=20)
      if resp.status_code == 200 and len(resp.content) > 10000:
        target.write_bytes(resp.content)
        return target
    except Exception:
      continue
  return None


def resolve_font_file(stems: list[str]) -> Path | None:
  for stem in stems:
    for ext in (".ttf", ".otf"):
      p = FONT_DIR / f"{stem}{ext}"
      if p.exists() and p.stat().st_size > 1000:
        return p

  for fb in FALLBACK_FONT_CANDIDATES:
    p = Path(fb)
    if p.exists() and p.stat().st_size > 1000:
      return p

  return ensure_myanmar_font()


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


def split_short_caption_chunks(raw_text: str, max_chars: int = 24) -> list[str]:
  """
    စာတန်းအရှည်ကြီးများ မဖြစ်စေဘဲ စာလုံးအရေအတွက် တိုတိုလှပလှပ ခွဲထုတ်ပေးသည်။
    """
  cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw_text).strip()
  cleaned = re.sub(r"\s+", " ", cleaned)
  if not cleaned:
    return []

  chunks = []
  words = cleaned.split(" ")
  current = ""
  for w in words:
    candidate = f"{current} {w}".strip() if current else w
    if len(candidate) <= max_chars:
      current = candidate
    else:
      if current:
        chunks.append(current)
      while len(w) > max_chars:
        chunks.append(w[:max_chars])
        w = w[max_chars:]
      current = w
  if current:

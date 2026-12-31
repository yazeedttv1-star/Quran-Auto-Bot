import gc
import io
import os
import random
import sys
import time
import traceback
import requests
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

# استيرادات MoviePy 2.x
from moviepy import AudioFileClip, ImageClip, CompositeVideoClip, concatenate_videoclips, concatenate_audioclips
import moviepy.video.fx as vfx

# --- الإعدادات المُعدّلة لزيادة الانتشار ---
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY")
HISTORY_FILE = "history.txt"
LAST_POST_FILE = "last_post.txt"
CAIRO_TZ = ZoneInfo("Africa/Cairo")

# 1. مدة الفيديو = مدة التلاوة بالظبط، من غير قطع في نص آية
HOOK_SECONDS = 2.0    # الهوك في أول ثانيتين
FOLLOW_SECONDS = 2.0  # سؤال في آخر ثانيتين
# سؤال واحد بس في اليوم، بيتغيّر كل يوم بالترتيب — بدل دعوة المتابعة
FOLLOW_QUESTIONS = [
    "اكتب السورة اللي عايزها بكرة",
    "اكتب الآية اللي لمستك",
    "اكتب اسم اللي محتاج دعوة",
]
FOLLOW_TEXT = FOLLOW_QUESTIONS[datetime.now(CAIRO_TZ).timetuple().tm_yday % len(FOLLOW_QUESTIONS)]

# أسئلة قصيرة بتتبدل كل يوم، بتظهر فوق الآية في أول ثانيتين (من غير أي وعد أو معلومة دينية)
QUESTIONS = [
    "إيه اللي واقف في قلبك؟",
    "محتاج طمأنينة في إيه؟",
    "إيه اللي شايله لوحدك؟",
    "إيه أكتر حاجة محتاجها؟",
    "إيه اللي نفسك تسمعه؟",
    "محتاج تسمع إيه دلوقتي؟",
]
TIKTOK_USERNAME = "@a.m_4.4"

RECITERS = [
    {"name": "الشيخ ياسر الدوسري", "id": "ar.yasseraddussary"},
    {"name": "الشيخ محمد صديق المنشاوي", "id": "ar.minshawi"},
    {"name": "الشيخ محمود خليل الحصري", "id": "ar.husary"},
    {"name": "الشيخ حسن صالح", "id": "ar.hassansaleh"},
    {"name": "الشيخ محمود علي البنا", "id": "ar.mahmoudalibanna"},
    {"name": "الشيخ مشاري العفاسي", "id": "ar.alafasy"},
    {"name": "الشيخ ماهر المعيقلي", "id": "ar.mahermuaiqly"},
    {"name": "الشيخ عبد الباسط عبد الصمد", "id": "ar.abdulbasitmurattal"},
]

# السور دي بتنزل كاملة بدل 3 آيات (من الضحى 93 لحد الناس 114)
SURAHS = list(range(93, 115))

# قارئ واحد مثبّت — تجميد بارامترات الفيديو لاختبار السطر (٣٠ ديسمبر ٢٠٢٦)
FIXED_RECITER_ID = "ar.mahermuaiqly"

def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return set(line.strip() for line in f if line.strip())
    return set()

def save_history(entry):
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(f"{entry}\n")

# حراسة التكرار: مفتاح البوست = تاريخ القاهرة + السلوت (صباحي/مسائي)،
# عشان كل سلوت يبعت مرة واحدة بس في اليوم، والرنات اليدوية تبعت عادي.
SLOT_CRONS = {
    "5 4 * * *": "morning",   # 06:05 القاهرة
    "5 18 * * *": "evening",  # 20:05 القاهرة
    "5 6 1 1 *": "morning",   # ١ يناير ٠٨:٠٥ القاهرة (الكهف بدل رن ٧)
}

def cairo_today():
    return datetime.now(CAIRO_TZ).strftime("%Y-%m-%d")

def current_slot():
    """السلوت من الـcron اللي شغّل الرن (مضبوط حتى لو GitHub أخّر الرن ساعات)، وإلا من الساعة."""
    cron = os.getenv("RUN_SCHEDULE", "").strip()
    if cron:
        return SLOT_CRONS.get(cron, "cron-" + cron.replace(" ", "_"))
    if os.getenv("RUN_EVENT_NAME", "").strip() == "workflow_dispatch":
        return ""  # رن يدوي: يبعت عادي من غير حراسة
    return "morning" if datetime.now(CAIRO_TZ).hour < 12 else "evening"

def read_posted_keys():
    if os.path.exists(LAST_POST_FILE):
        with open(LAST_POST_FILE, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    return []

def write_posted_key(key):
    keys = read_posted_keys()
    keys.append(key)
    keys = keys[-20:]
    with open(LAST_POST_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(keys) + "\n")

def get_font():
    font_path = "UthmanicHafs.ttf"
    if not os.path.exists(font_path):
        try:
            url = "https://raw.githubusercontent.com/mottaghy/quran-font/master/fonts/UthmanicHafs1%20Ver13.ttf"
            r = requests.get(url, timeout=10)
            if r.status_code == 200 and len(r.content) > 10000:
                with open(font_path, "wb") as f:
                    f.write(r.content)
            else:
                url_fallback = "https://github.com/google/fonts/raw/main/ofl/amiri/Amiri-Bold.ttf"
                r2 = requests.get(url_fallback, timeout=10)
                with open(font_path, "wb") as f:
                    f.write(r2.content)
        except Exception:
            return None
    return font_path

# خلفية طبيعية حقيقية من Pexels (مجاني) — بترجع None لو المفتاح مش موجود أو الطلب فشل
def fetch_nature_background(width=720, height=1280):
    if not PEXELS_API_KEY:
        return None
    try:
        res = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": PEXELS_API_KEY},
            params={
                "query": random.choice(["nature", "sky clouds", "green trees", "mountain landscape", "sunset sea"]),
                "orientation": "portrait",
                "per_page": 20,
            },
            timeout=15,
        )
        if res.status_code != 200:
            return None
        photos = res.json().get("photos") or []
        random.shuffle(photos)
        fallback = None
        for photo in photos[:10]:
            for key in ("original", "large2x", "portrait"):
                url = (photo.get("src") or {}).get(key)
                if not url:
                    continue
                try:
                    img = Image.open(io.BytesIO(requests.get(url, timeout=20).content)).convert("RGB")
                except Exception:
                    continue
                if img.width >= 1080 and img.height >= 1920:
                    return np.array(ImageOps.fit(img, (width, height), method=Image.LANCZOS))
                if fallback is None:
                    fallback = img
                break
        if fallback is not None:
            return np.array(ImageOps.fit(fallback, (width, height), method=Image.LANCZOS))
    except Exception:
        pass
    return None

# خط الهوك: أوضح وأتقل من خط الآية
def get_hook_font():
    font_path = "Tajawal-Bold.ttf"
    if not os.path.exists(font_path):
        try:
            url = "https://raw.githubusercontent.com/google/fonts/main/ofl/tajawal/Tajawal-Bold.ttf"
            r = requests.get(url, timeout=15)
            if r.status_code == 200 and len(r.content) > 10000:
                with open(font_path, "wb") as f:
                    f.write(r.content)
            else:
                return None
        except Exception:
            return None
    return font_path

# اسم السورة من الـAPI بييجي «سُورَةُ ...» فبنشيل الكلمة عشان متتكررش
def clean_surah_name(name):
    name = (name or "").strip()
    first_word = name.split(" ")[0]
    bare = "".join(ch for ch in first_word
                   if not ("\u064b" <= ch <= "\u065f" or ch == "\u0670" or "\u06d6" <= ch <= "\u06ed"))
    if bare == "سورة" and " " in name:
        return name.split(" ", 1)[1].strip()
    return name

# خط أسماء السورة والقارئ: Amiri Bold (بيظبط التشكيل أحسن من Tajawal)
def get_info_font():
    font_path = "Amiri-Bold.ttf"
    if not os.path.exists(font_path):
        try:
            url = "https://raw.githubusercontent.com/google/fonts/main/ofl/amiri/Amiri-Bold.ttf"
            r = requests.get(url, timeout=15)
            if r.status_code == 200 and len(r.content) > 10000:
                with open(font_path, "wb") as f:
                    f.write(r.content)
            else:
                return None
        except Exception:
            return None
    return font_path

def _load_font(font_path, size):
    try:
        return ImageFont.truetype(font_path, size) if font_path else ImageFont.load_default()
    except Exception:
        return ImageFont.load_default()

# تقسيم النص لسطور من غير ما يتكسر في نص كلمة
def wrap_ayah_lines(text, font, width, draw, max_width):
    lines = []
    current_line = []
    for word in text.split():
        test_line = " ".join(current_line + [word])
        bbox = draw.textbbox((0, 0), test_line, font=font, direction="rtl", language="ar")
        if (bbox[2] - bbox[0]) < max_width or not current_line:
            current_line.append(word)
        else:
            lines.append(" ".join(current_line))
            current_line = [word]
    if current_line:
        lines.append(" ".join(current_line))
    return lines

# تعتيم متدرج تحت منطقة النص بس، وأقوى لو الخلفية فاتحة
def apply_text_scrim(img, band_top, band_bottom):
    width, height = img.size
    gray = np.array(img.convert("L"), dtype=np.float32)
    region = gray[band_top:band_bottom, :]
    lum = float(region.mean()) if region.size else 128.0
    if lum >= 165:
        peak = 0.58
    elif lum >= 120:
        peak = 0.44
    else:
        peak = 0.28

    ys = np.arange(height, dtype=np.float32)
    center = (band_top + band_bottom) / 2.0
    sigma = max((band_bottom - band_top) / 2.0, 1.0)
    alpha = (peak * np.exp(-0.5 * ((ys - center) / sigma) ** 2)).reshape(height, 1, 1)

    arr = np.array(img, dtype=np.float32)
    out = arr * (1.0 - alpha)
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))

# سطر الهوك: أكبر عنصر في أول ثانيتين
def create_hook_image(hook_text, hook_font_path, width=720, height=1280):
    img = Image.new("RGBA", (width, height), color=(0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    size = 58
    max_width = width - 90
    font = _load_font(hook_font_path, size)
    lines = wrap_ayah_lines(hook_text, font, width, draw, max_width)
    while len(lines) > 2 and size > 38:
        size -= 4
        font = _load_font(hook_font_path, size)
        lines = wrap_ayah_lines(hook_text, font, width, draw, max_width)

    line_height = int(size * 1.5)
    y = int(height * 0.30) - (len(lines) * line_height) // 2

    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    yy = y
    for line in lines:
        bbox = sdraw.textbbox((0, 0), line, font=font, direction="rtl", language="ar")
        x = (width - (bbox[2] - bbox[0])) // 2
        sdraw.text((x, yy + 5), line, fill=(0, 0, 0, 160), font=font, direction="rtl", language="ar",
                   stroke_width=4, stroke_fill=(0, 0, 0, 160))
        yy += line_height
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(5)))
    draw = ImageDraw.Draw(img)

    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font, direction="rtl", language="ar")
        w = bbox[2] - bbox[0]
        x = (width - w) // 2
        draw.text((x, y), line, fill=(247, 213, 123, 255), font=font, direction="rtl", language="ar",
                  stroke_width=4, stroke_fill=(0, 0, 0, 255))
        y += line_height

    return np.array(img)

# تصميم الخلفية مع إضافة عبارة تحفيزية للـ Interaction
def create_static_info_image(surah_name, reciter_name, font_path, width=720, height=1280, base_image=None, info_font_path=None):
    if base_image is not None:
        img = Image.fromarray(base_image).convert("RGB")
        # تعتيم متدرج تحت منطقة النص بس عشان المنظر يفضل باين
        img = apply_text_scrim(img, 430, 930)
    else:
        img = Image.new("RGB", (width, height), color=(10, 10, 12))
    draw = ImageDraw.Draw(img)

    try:
        # سطر السورة والقارئ بخط أوضح (Tajawal Bold) عشان الأسماء تبان صح
        font_sub = _load_font(info_font_path or font_path, 30)
        font_user = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()
        font_cta = ImageFont.truetype(font_path, 20) if font_path else ImageFont.load_default()
    except Exception:
        font_sub = font_user = font_cta = ImageFont.load_default()

    # 2. نص تحفيزي للتفاعل (يزود الإعجابات والمشاركات تلقائياً)
    cta_text = "✨ شارك تؤجر | اكتب اسم سورتك المفضلة"
    bbox_cta = draw.textbbox((0, 0), cta_text, font=font_cta, direction="rtl", language="ar")
    w_cta = bbox_cta[2] - bbox_cta[0]
    draw.text(((width - w_cta) // 2, height - 120), cta_text, fill=(255, 215, 0), font=font_cta, direction="rtl", language="ar")

    # 3. اسم السورة والقارئ أسفل الشاشة
    info_text = f"سورة {surah_name} ﴿ {reciter_name} ﴾"
    bbox_info = draw.textbbox((0, 0), info_text, font=font_sub, direction="rtl", language="ar")
    w_info = bbox_info[2] - bbox_info[0]
    x_info = (width - w_info) // 2
    
    y_position = height - 220
    padding = 12
    draw.rounded_rectangle(
        [x_info - padding, y_position - 5, x_info + w_info + padding, y_position + 45],
        radius=12,
        fill=(25, 25, 28),
        outline=(255, 255, 255),
        width=1
    )
    
    draw.text((x_info, y_position), info_text, fill=(240, 240, 240), font=font_sub, direction="rtl", language="ar")
    return np.array(img)

def create_follow_image(text, font_path, width=720, height=1280):
    """سطر متابعة صغير في آخر الفيديو — ذهبي بحد أسود، تحت الآية وفوق كارت السورة."""
    img = Image.new("RGBA", (width, height), color=(0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    size = 42
    font = _load_font(font_path, size)
    bbox = draw.textbbox((0, 0), text, font=font, direction="rtl", language="ar")
    w = bbox[2] - bbox[0]
    while w > width - 120 and size > 26:
        size -= 2
        font = _load_font(font_path, size)
        bbox = draw.textbbox((0, 0), text, font=font, direction="rtl", language="ar")
        w = bbox[2] - bbox[0]

    x = (width - w) // 2
    y = height - 300
    draw.text((x, y + 2), text, fill=(0, 0, 0, 150), font=font, direction="rtl", language="ar",
              stroke_width=3, stroke_fill=(0, 0, 0, 150))
    draw.text((x, y), text, fill=(247, 213, 123, 255), font=font, direction="rtl", language="ar",
              stroke_width=3, stroke_fill=(0, 0, 0, 255))
    return np.array(img)


# نص الآية: أكبر حجم ممكن في سطرين، وبمحاذاة وسط
def create_segment_text_image(text_segment, font_path, width=720, height=1280):
    img = Image.new("RGBA", (width, height), color=(0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    max_width = width - 110
    chosen = None
    for size in (64, 60, 56, 52, 48, 44):
        font_ayah = _load_font(font_path, size)
        lines = wrap_ayah_lines(text_segment, font_ayah, width, draw, max_width)
        if len(lines) <= 2:
            chosen = (font_ayah, size, lines)
            break

    if chosen is None:
        size = 36
        font_ayah = _load_font(font_path, size)
        lines = wrap_ayah_lines(text_segment, font_ayah, width, draw, max_width)
        chosen = (font_ayah, size, lines)

    font_ayah, size, lines = chosen
    line_height = int(size * 1.85)
    max_text_height = height - 560
    while len(lines) * line_height > max_text_height and size > 24:
        size -= 2
        font_ayah = _load_font(font_path, size)
        line_height = int(size * 1.85)
        lines = wrap_ayah_lines(text_segment, font_ayah, width, draw, max_width)
    y_start = int(height * 0.52) - (len(lines) * line_height) // 2

    # حد أسود رفيع معتم (مش شفاف) + ظل ناعم: الحد الشفاف السميك كان بياكل الأبيض
    # فالنص كان بيبان غامق بعد ضغط تيك توك.
    stroke_w = max(3, round(size * 0.05))

    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    y = y_start
    for line in lines:
        bbox = sdraw.textbbox((0, 0), line, font=font_ayah, direction="rtl", language="ar")
        x = (width - (bbox[2] - bbox[0])) // 2
        sdraw.text((x, y + 6), line, fill=(0, 0, 0, 165), font=font_ayah, direction="rtl", language="ar",
                   stroke_width=stroke_w, stroke_fill=(0, 0, 0, 165))
        y += line_height
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(6)))
    draw = ImageDraw.Draw(img)

    y = y_start
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font_ayah, direction="rtl", language="ar")
        w = bbox[2] - bbox[0]
        x = (width - w) // 2
        draw.text((x, y), line, fill=(255, 255, 255, 255), font=font_ayah, direction="rtl", language="ar",
                  stroke_width=stroke_w, stroke_fill=(0, 0, 0, 255))
        y += line_height

    return np.array(img)

def fetch_quran_data(surah=None, start_ayah=None, end_ayah=None):
    used = set(load_history())
    # تجميد بارامترات الفيديو (٣٠ ديسمبر ٢٠٢٦): سور ٩٣–١١٤ بس، السورة كاملة، قارئ واحد.
    # لو كل السور القصيرة اتستخدمت، نبدأ الدورة من الأول بدل ما نقع على الـfallback.
    candidates = [s for s in SURAHS if str(s) not in used] or list(SURAHS)
    reciter = next((r for r in RECITERS if r["id"] == FIXED_RECITER_ID), RECITERS[0])

    for _ in range(30):
        if surah is None:
            surah = random.choice(candidates)
        try:
            url = f"https://api.alquran.cloud/v1/surah/{surah}/{reciter['id']}"
            res = requests.get(url, timeout=10).json()
            ayahs = res["data"]["ayahs"]

            # القارئ ده مفيش له صوت آية بآية على alquran.cloud: نجرب قارئ تاني
            if not any(ayah.get("audio") for ayah in ayahs):
                continue

            # نطاق آيات محدد (رن يدوي) وإلا السورة كاملة
            if start_ayah or end_ayah:
                s = max(1, int(start_ayah or 1))
                e = min(len(ayahs), int(end_ayah or len(ayahs)))
                selected = ayahs[s - 1:e]
            else:
                selected = ayahs

            save_history(str(surah))
            print(f"📖 السورة: {res['data']['name']} ({surah}) | القارئ: {reciter['name']} | "
                  f"الآيات: {[a.get('numberInSurah') for a in selected]}")
            return selected, res["data"]["name"], reciter["name"]
        except Exception:
            continue

    # مش المفروض نوصل هنا: البارامترات مجمّدة (سور ٩٣–١١٤، السورة كاملة، قارئ واحد).
    # النشر من هنا بيكسر التجميد، فبنفشل الجوب بدل ما ننشر فيديو مش مجمّد بصمت.
    print("⚠️ fallback: مش مجمّد — مفيش سورة قصيرة بصوت القارئ المثبّت بعد ٣٠ محاولة", flush=True)
    sys.exit(1)

def download_single_audio(args):
    index, url = args
    filename = f"temp_{index}.mp3"
    try:
        r = requests.get(url, timeout=10)
        if r.status_code == 200 and len(r.content) > 1000:
            with open(filename, "wb") as f:
                f.write(r.content)
            return index, filename
    except Exception:
        pass
    return index, None

def build_batch(surah=None, start_ayah=None, end_ayah=None):
    for _ in range(10):
        ayahs, surah_name, reciter_name = fetch_quran_data(surah, start_ayah, end_ayah)
        
        selected_ayahs = []
        urls_to_download = []
        
        for ayah in ayahs:
            if ayah.get("audio"):
                selected_ayahs.append(ayah)
                urls_to_download.append((len(selected_ayahs) - 1, ayah["audio"]))
            if len(selected_ayahs) >= 15:
                break

        downloaded_files = {}
        with ThreadPoolExecutor(max_workers=5) as executor:
            results = executor.map(download_single_audio, urls_to_download)
            for idx, filepath in results:
                if filepath:
                    downloaded_files[idx] = filepath

        downloaded = []
        current_duration = 0.0
        success = True

        for i, ayah in enumerate(selected_ayahs):
            if i in downloaded_files:
                file_path = downloaded_files[i]
                try:
                    clip = AudioFileClip(file_path)
                    downloaded.append((ayah, file_path, clip))
                    current_duration += clip.duration

                    if len(downloaded) >= 30:
                        break
                except Exception:
                    success = False
                    break
            else:
                success = False
                break

        if success and len(downloaded) > 0:
            return downloaded, surah_name, reciter_name

        for _, f, c in downloaded:
            try:
                c.close()
            except Exception:
                pass
            if os.path.exists(f):
                os.remove(f)

    raise Exception("تعذر جلب مقطع يتجاوز المدة المطلوبة.")

# تحسين الوصف التلقائي لتيك توك بـ الهاشتاجات الذكية
def generate_tiktok_script(surah_name, reciter_name):
    return (
        f"تلاوة خاشعة من سورة {surah_name} 🌿\n"
        f"القارئ: {reciter_name}\n\n"
        f"لا تنسَ المشاركة وإبداء الإعجاب تؤجر 🤍\n"
        f"#قران #تلاوة_خاشعة #قران_كريم #foryou #fyp #القران_الكريم"
    )

def generate_video(surah=None, start_ayah=None, end_ayah=None):
    font_path = get_font()
    downloaded, surah_name, reciter_name = build_batch(surah, start_ayah, end_ayah)
    surah_name = clean_surah_name(surah_name)

    audio_clips = []
    text_clips = []
    accumulated_time = 0.0

    hook_text = QUESTIONS[datetime.now().timetuple().tm_yday % len(QUESTIONS)]
    hook_font_path = get_hook_font() or font_path

    # المقطع اللي اتحدد في fetch_quran_data: سورة كاملة أو 3 آيات متتالية
    chosen = [(ayah, clip) for ayah, file_path, clip in downloaded]

    for ayah, clip in chosen:
        # نص الآية يظهر بمدة صوت نفس الآية بالظبط
        audio_clips.append(clip.subclipped(0, clip.duration))
        ayah_img = create_segment_text_image(ayah['text'], font_path)
        ayah_clip = ImageClip(ayah_img).with_duration(clip.duration)

        if clip.duration > 0.3:
            ayah_clip = ayah_clip.with_effects([
                vfx.FadeIn(0.12),
                vfx.FadeOut(0.12)
            ])
        text_clips.append(ayah_clip)
        accumulated_time += clip.duration

    print(f"🪝 الهوك: {hook_text}")

    full_audio = concatenate_audioclips(audio_clips)

    nature_img = fetch_nature_background()
    print("🖼️ خلفية طبيعية من Pexels" if nature_img is not None else "🖼️ خلفية ثابتة (Pexels مش متاح)")
    info_font_path = get_info_font() or hook_font_path
    static_info_img = create_static_info_image(surah_name, reciter_name, font_path, base_image=nature_img,
                                               info_font_path=info_font_path)
    background_clip = ImageClip(static_info_img).with_duration(accumulated_time)

    concat_texts = concatenate_videoclips(text_clips, method="compose")

    # الهوك أكبر عنصر في أول ثانيتين وبعدين يختفي
    hook_img = create_hook_image(hook_text, hook_font_path)
    hook_clip = ImageClip(hook_img).with_duration(min(HOOK_SECONDS, accumulated_time)).with_effects([vfx.FadeOut(0.35)])

    # سطر المتابعة: بيظهر في آخر ثانيتين ويفضل لحد آخر فريم
    follow_dur = min(FOLLOW_SECONDS, max(0.0, accumulated_time - 0.5))
    follow_img = create_follow_image(FOLLOW_TEXT, info_font_path or hook_font_path or font_path)
    follow_clip = (ImageClip(follow_img)
                   .with_start(max(0.0, accumulated_time - follow_dur))
                   .with_duration(follow_dur)
                   .with_effects([vfx.FadeIn(0.25)]))

    final_video = CompositeVideoClip([background_clip, concat_texts, follow_clip, hook_clip]).with_duration(accumulated_time).with_audio(full_audio)

    output_path = "quran_video.mp4"
    
    final_video.write_videofile(
        output_path, 
        fps=25, 
        codec="libx264", 
        audio_codec="aac", 
        audio_bitrate="128k",
        audio_fps=44100,
        preset="ultrafast",
        ffmpeg_params=["-pix_fmt", "yuv420p"],
        threads=4,
        logger=None
    )

    print(f"🎬 المدة: {final_video.duration:.1f}s | الحجم: {os.path.getsize(output_path) / 1024 / 1024:.1f} MB")

    final_video.close()
    full_audio.close()
    background_clip.close()
    for _, f, c in downloaded:
        c.close()
        if os.path.exists(f):
            os.remove(f)
    gc.collect()

    caption = generate_tiktok_script(surah_name, reciter_name)
    print("📝 الكابشن: " + caption.replace("\n", " | "))

    return output_path, caption

def send_to_telegram(video_path, caption):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        raise RuntimeError("TELEGRAM_TOKEN أو TELEGRAM_CHAT_ID مش موجودين في سيكرتس الريبو")

    if not os.path.exists(video_path) or os.path.getsize(video_path) == 0:
        raise RuntimeError(f"ملف الفيديو مش موجود أو فاضي: {video_path}")

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendVideo"
    max_attempts = 4
    last_error = ""

    for attempt in range(1, max_attempts + 1):
        with open(video_path, "rb") as video_file:
            res = requests.post(
                url,
                files={"video": video_file},
                data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption},
                timeout=300,
            )

        try:
            payload = res.json()
        except Exception:
            payload = {}

        if res.status_code == 200 and payload.get("ok"):
            message_id = (payload.get("result") or {}).get("message_id")
            print(f"📤 تيليجرام: تم الإرسال | message_id={message_id}")
            return message_id

        # 429: تيليجرام بيقول استنى قد إيه، نستنى ونعيد المحاولة
        if res.status_code == 429:
            retry_after = (payload.get("parameters") or {}).get("retry_after") or 30
            last_error = f"تيليجرام 429 Too Many Requests (retry_after={retry_after}s) - محاولة {attempt}/{max_attempts}"
            print(f"⏳ {last_error}")
            if attempt < max_attempts:
                time.sleep(int(retry_after) + 2)
                continue
            raise RuntimeError(last_error)

        last_error = (
            f"تيليجرام رفض الإرسال ({res.status_code}): "
            f"{payload.get('description') or res.text[:300]}"
        )
        print(f"❌ {last_error}")

        # أخطاء السيرفر مؤقتة: نجرب تاني بعد شوية
        if attempt < max_attempts and res.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        raise RuntimeError(last_error)

    raise RuntimeError(last_error or "فشل إرسال الفيديو لتيليجرام")


if __name__ == "__main__":
    try:
        # رن يدوي بسورة وآيات محددة: --surah 18 --start-ayah 1 --end-ayah 10 أو متغيرات بيئة
        def _arg(name, env):
            for i, a in enumerate(sys.argv):
                if a == "--" + name and i + 1 < len(sys.argv):
                    return sys.argv[i + 1]
                if a.startswith("--" + name + "="):
                    return a.split("=", 1)[1]
            v = os.getenv(env, "").strip()
            return v or None

        fixed_surah = _arg("surah", "SURAH")
        fixed_start = _arg("start-ayah", "START_AYAH")
        fixed_end = _arg("end-ayah", "END_AYAH")
        if fixed_surah:
            print(f"🎯 رن بسورة محددة: {fixed_surah} | آيات {fixed_start or 'من الأول'} → {fixed_end or 'لآخر السورة'}")

        today = cairo_today()
        slot = current_slot()
        key = f"{today}:{slot}" if slot else ""

        if key and key in read_posted_keys():
            print(f"⏭️ سلوت {slot} النهاردة ({today}) اتبعت قبل كده - مفيش إرسال تاني.")
            sys.exit(0)

        print("🚀 بدء إنشاء فيديو متوافق ومحسّن للانتشار على تيك توك...")
        output_video, caption_text = generate_video(fixed_surah, fixed_start, fixed_end)
        print(f"✅ تم الإنشاء والتصدير بنجاح: {output_video}")

        message_id = send_to_telegram(output_video, caption_text)
        if key:
            write_posted_key(key)
        print(f"✅ خلصت بنجاح: فيديو النهاردة ({today}) سلوت {slot or 'يدوي'} اتبعت | message_id={message_id}")
    except Exception as err:
        traceback.print_exc()
        print(f"❌ حدث خطأ أثناء التشغيل: {err}")
        sys.exit(1)

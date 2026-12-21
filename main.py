import gc
import io
import os
import random
import requests
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from concurrent.futures import ThreadPoolExecutor

# استيرادات MoviePy 2.x
from moviepy import AudioFileClip, ImageClip, CompositeVideoClip, concatenate_videoclips, concatenate_audioclips
import moviepy.video.fx as vfx

# --- الإعدادات المُعدّلة لزيادة الانتشار ---
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY")
HISTORY_FILE = "history.txt"

# 1. تقليل المدة إلى 15 ثانية لرفع معدل إكمال المشاهدة (Watch Time)
EXACT_DURATION = 15.0
TIKTOK_USERNAME = "@a.m_4.4"

RECITERS = [
    {"name": "الشيخ ياسر الدوسري", "id": "ar.yasseraddussary"},
    {"name": "الشيخ محمد صديق المنشاوي", "id": "ar.minshawi"},
    {"name": "الشيخ محمود خليل الحصري", "id": "ar.husary"},
    {"name": "الشيخ حسن صالح", "id": "ar.hassansaleh"},
    {"name": "الشيخ محمود علي البنا", "id": "ar.mahmoudalibanna"},
]

def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return set(line.strip() for line in f if line.strip())
    return set()

def save_history(entry):
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(f"{entry}\n")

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

# تصميم الخلفية مع إضافة عبارة تحفيزية للـ Interaction
def create_static_info_image(surah_name, reciter_name, font_path, width=720, height=1280, base_image=None):
    if base_image is not None:
        img = Image.fromarray(base_image).convert("RGB")
        # تعتيم خفيف فوق الصورة عشان النص العربي يفضل واضح
        img = Image.blend(img, Image.new("RGB", (width, height), (0, 0, 0)), 0.5)
    else:
        img = Image.new("RGB", (width, height), color=(10, 10, 12))
    draw = ImageDraw.Draw(img)

    try:
        font_sub = ImageFont.truetype(font_path, 26) if font_path else ImageFont.load_default()
        font_user = ImageFont.truetype(font_path, 22) if font_path else ImageFont.load_default()
        font_cta = ImageFont.truetype(font_path, 20) if font_path else ImageFont.load_default()
    except Exception:
        font_sub = font_user = font_cta = ImageFont.load_default()

    # 1. اليوزر في الأعلى
    bbox_user = draw.textbbox((0, 0), TIKTOK_USERNAME, font=font_user)
    w_user = bbox_user[2] - bbox_user[0]
    draw.text(((width - w_user) // 2, 100), TIKTOK_USERNAME, fill=(200, 200, 200), font=font_user)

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

# رسم الآية الكاملة أو تقسيمها لجمل أطول لمنع الحركة السريعة المشتتة
def create_segment_text_image(text_segment, font_path, width=720, height=1280):
    img = Image.new("RGBA", (width, height), color=(0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    try:
        font_ayah = ImageFont.truetype(font_path, 46) if font_path else ImageFont.load_default()
    except Exception:
        font_ayah = ImageFont.load_default()

    words = text_segment.split()
    lines = []
    current_line = []
    
    for word in words:
        test_line = " ".join(current_line + [word])
        bbox = draw.textbbox((0, 0), test_line, font=font_ayah, direction="rtl", language="ar")
        if (bbox[2] - bbox[0]) < (width - 120):
            current_line.append(word)
        else:
            lines.append(" ".join(current_line))
            current_line = [word]
    if current_line:
        lines.append(" ".join(current_line))

    line_height = 85
    y_start = (height // 2) - ((len(lines) * line_height) // 2) - 30
    
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font_ayah, direction="rtl", language="ar")
        w = bbox[2] - bbox[0]
        x = (width - w) // 2
        
        # ظل خلف النص لزيادة الوضوح
        draw.text((x+2, y_start+2), line, fill=(0, 0, 0, 200), font=font_ayah, direction="rtl", language="ar")
        draw.text((x, y_start), line, fill=(255, 255, 255, 255), font=font_ayah, direction="rtl", language="ar")
        y_start += line_height

    return np.array(img)

# زيادة عدد الكلمات للجملة الواحدة ليصبح القراءة مريحة
def split_ayah_text(text, max_words=5):
    words = text.split()
    segments = []
    for i in range(0, len(words), max_words):
        segments.append(" ".join(words[i:i + max_words]))
    return segments

def fetch_quran_data():
    history = load_history()
    reciter = random.choice(RECITERS)

    for _ in range(30):
        surah = random.randint(1, 114)
        try:
            url = f"https://api.alquran.cloud/v1/surah/{surah}/{reciter['id']}"
            res = requests.get(url, timeout=5).json()
            ayahs = res["data"]["ayahs"]

            start = random.randint(0, max(0, len(ayahs) - 3))
            selected = ayahs[start:]
            entry = f"{surah}_{start}_{reciter['id']}"

            if entry not in history:
                save_history(entry)
                return selected, res["data"]["name"], reciter["name"]
        except Exception:
            continue

    fallback_ayahs = [
        {"text": "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ", "audio": "https://cdn.islamic.network/quran/audio/128/ar.alafasy/1.mp3"},
        {"text": "الْحَمْدُ لِلَّهِ رَبِّ الْعَالَمِينَ", "audio": "https://cdn.islamic.network/quran/audio/128/ar.alafasy/2.mp3"},
    ]
    return fallback_ayahs, "الفاتحة", RECITERS[0]["name"]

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

def build_batch():
    for _ in range(10):
        ayahs, surah_name, reciter_name = fetch_quran_data()
        
        selected_ayahs = []
        urls_to_download = []
        
        for i, ayah in enumerate(ayahs):
            if ayah.get("audio"):
                selected_ayahs.append(ayah)
                urls_to_download.append((i, ayah["audio"]))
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

                    if current_duration >= EXACT_DURATION:
                        break
                except Exception:
                    success = False
                    break
            else:
                success = False
                break

        if success and len(downloaded) > 0 and current_duration >= EXACT_DURATION:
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

def generate_video():
    font_path = get_font()
    downloaded, surah_name, reciter_name = build_batch()

    audio_clips = []
    text_clips = []
    accumulated_time = 0.0

    for idx, (ayah, file_path, clip) in enumerate(downloaded):
        remaining_time = EXACT_DURATION - accumulated_time
        if remaining_time <= 0:
            break

        effective_duration = min(clip.duration, remaining_time)
        actual_audio_clip = clip.subclipped(0, effective_duration)
        audio_clips.append(actual_audio_clip)

        # تقسيم إلى جمل أطول بحد أقصى 5 كلمات لتكون مريحة بصرياً
        segments = split_ayah_text(ayah['text'], max_words=5)
        seg_duration = effective_duration / len(segments)

        for seg in segments:
            seg_img = create_segment_text_image(seg, font_path)
            seg_clip = ImageClip(seg_img).with_duration(seg_duration)
            
            if seg_duration > 0.3:
                seg_clip = seg_clip.with_effects([
                    vfx.FadeIn(0.12),
                    vfx.FadeOut(0.12)
                ])
            text_clips.append(seg_clip)

        accumulated_time += effective_duration

    full_audio = concatenate_audioclips(audio_clips).subclipped(0, EXACT_DURATION)

    nature_img = fetch_nature_background()
    print("🖼️ خلفية طبيعية من Pexels" if nature_img is not None else "🖼️ خلفية ثابتة (Pexels مش متاح)")
    static_info_img = create_static_info_image(surah_name, reciter_name, font_path, base_image=nature_img)
    background_clip = ImageClip(static_info_img).with_duration(EXACT_DURATION)

    concat_texts = concatenate_videoclips(text_clips, method="compose").subclipped(0, EXACT_DURATION)
    final_video = CompositeVideoClip([background_clip, concat_texts]).with_duration(EXACT_DURATION).with_audio(full_audio)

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

    return output_path, caption

def send_to_telegram(video_path, caption):
    if TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
        if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendVideo"
            with open(video_path, "rb") as video_file:
                requests.post(
                    url,
                    files={"video": video_file},
                    data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption},
                    timeout=120,
                )

if __name__ == "__main__":
    try:
        print("🚀 بدء إنشاء فيديو متوافق ومحسّن للانتشار على تيك توك...")
        output_video, caption_text = generate_video()
        print(f"✅ تم الإنشاء والتصدير بنجاح: {output_video}")
        send_to_telegram(output_video, caption_text)
    except Exception as err:
        print(f"❌ حدث خطأ أثناء التشغيل: {err}")

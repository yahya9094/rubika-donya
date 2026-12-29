import asyncio
import json
import mimetypes
import os
import random
import re
import tempfile
import time
from datetime import date
from google import genai
from google.genai import types
from rubpy import Client
from rubpy.types import Updates

# ================= تنظیمات اصلی =================
BOT_VERSION = "13.0 (آپدیت شد ✅)"
GEMINI_API_KEY = "AQ.Ab8RN6KpW7fVA8re3OtffdjBVaj1Q4vF4csMmtB1SyvTc3Qxuw"
CHANNEL_GUID = "c0EMvbI023c0456446c07ef87a06a063"
RUBIKA_SESSION = "yahya"  # برای اکانت خواهرت توی فایل دوم فقط اینو بذار donya_sister

ADMIN_ID_1 = "@acdonya_13"
ADMIN_ID_2 = "@Acdonya_admin"
ADMINS_TEXT = f"{ADMIN_ID_1}\n{ADMIN_ID_2}"

PRODUCTS_FILE = "products.json"
CATALOG_FILE = "channel_catalog.json"
PANEL_CHAT_GUID = None  # با ارسال «پنل» در گروه خصوصی، خودکار قفل می‌شود

GEMINI_MODEL = "gemini-3.5-flash-lite"

SCOOP_INFO = (
    "اسکوپ شانسی در ۳ سایز مختلف:\n"
    "• اسکوپ کوچیک (۱ قاشق): ۸۰,۰۰۰ تومان\n"
    "• اسکوپ متوسط (۲ قاشق): ۱۰۰,۰۰۰ تومان\n"
    "• اسکوپ بزرگ (۳ قاشق): ۱۲۰,۰۰۰ تومان"
)

client_ai = genai.Client(api_key=GEMINI_API_KEY)
bot = Client(name=RUBIKA_SESSION)

# ================= وضعیت ربات =================
state = {
    "my_guid": None,
    "panel_guid": PANEL_CHAT_GUID,
    "step": None,
    "media_path": None,
    "media_mime": "image/jpeg",
    "product_code": "",
    "product_price": "",
    "draft_caption": "",
    "selected_code": None,
    "recent_channel_msgs": [],
    "auto_post_limit": 0,
    "auto_posts_sent": 0,
    "last_day": date.today().isoformat(),
    "worker_started": False,
    "pv_support_enabled": True,
    "panel_clutter_ids": [],
}

BOT_SENT_IDS = set()
BOT_SENT_TEXTS = []
CUSTOMER_SESSIONS = {}  # user_guid -> {history, discount_asks, escalated, paused_until}

DISCOUNT_KEYWORDS = (
    "تخفیف", "ارزون", "ارزان", "کمتر", "راه بیا", "راه میای",
    "چونه", "گرون", "گران", "قیمت آخر", "آخرش چند", "کم کن", "کمترش"
)
INSIST_KEYWORDS = (
    "لطفا", "لطفاً", "تروخدا", "خواهش", "مشتری", "زیاد میخرم",
    "زیاد می‌خرم", "همیشگی", "نمیشه واقعا", "یه کم", "یکم", "اصرار"
)
PERSIAN_NUM_WORDS = {
    "یک": "1", "دو": "2", "سه": "3", "چهار": "4", "پنج": "5",
    "شش": "6", "شیش": "6", "هفت": "7", "هشت": "8", "نه": "9",
    "ده": "10", "یازده": "11", "دوازده": "12", "سیزده": "13",
    "چهارده": "14", "پانزده": "15", "پونزده": "15", "شانزده": "16",
    "هفده": "17", "هجده": "18", "نوزده": "19", "بیست": "20",
}


# ================= توابع کمکی =================
def fa_to_en(text: str) -> str:
    return (text or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))


def normalize_code(raw_code: str) -> str:
    q = fa_to_en(str(raw_code or "")).strip()
    if q in PERSIAN_NUM_WORDS:
        q = PERSIAN_NUM_WORDS[q]
    if q.isdigit():
        return q.lstrip("0") or "0"
    return q.lower()


def format_price_toman(raw_price: str) -> str:
    clean = fa_to_en(raw_price or "").strip()
    only_num = re.sub(r"[,،٬.\s/_-]", "", clean)
    if only_num.isdigit():
        return f"{int(only_num):,} تومان"
    if "تومان" not in clean and "تومن" not in clean:
        return f"{clean} تومان"
    return clean


def safe_dict(obj):
    if isinstance(obj, dict):
        return obj
    td = getattr(obj, "to_dict", None)
    if isinstance(td, dict):
        return td
    if callable(td):
        try:
            return td()
        except Exception:
            pass
    orig = getattr(obj, "original_update", None)
    if isinstance(orig, dict):
        return orig
    return {}


def find_key_recursive(node, key_name: str):
    if isinstance(node, dict):
        val = node.get(key_name)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
        for v in node.values():
            found = find_key_recursive(v, key_name)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = find_key_recursive(item, key_name)
            if found:
                return found
    return None


def load_json_file(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json_file(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_products() -> dict:
    return load_json_file(PRODUCTS_FILE, {})


def save_products(products: dict) -> None:
    save_json_file(PRODUCTS_FILE, products)


def load_catalog() -> list:
    return load_json_file(CATALOG_FILE, [])


def save_catalog(catalog: list) -> None:
    save_json_file(CATALOG_FILE, catalog)


def find_product_key(products: dict, query_code: str) -> str | None:
    target = normalize_code(query_code)
    if not target:
        return None
    if query_code in products:
        return query_code
    for k in products.keys():
        if normalize_code(k) == target:
            return k
    return None


def extract_codes_from_query(text: str) -> list[str]:
    clean = fa_to_en(text or "")
    codes = re.findall(r"(?<!\d)\d{1,5}(?!\d)", clean)
    for word, num in PERSIAN_NUM_WORDS.items():
        if re.search(rf"(?:کد|شماره|کار)\s*{word}\b", clean):
            codes.append(num)
    return list(dict.fromkeys(codes))


def extract_code_and_price(text: str):
    clean = fa_to_en(text or "")
    code_match = re.search(
        r"(?:کد\s*(?:محصول|کالا)?|code|#کد)\s*[:\-–ـ_#•]?\s*([0-9A-Za-z]+)",
        clean,
        flags=re.IGNORECASE,
    )
    code = normalize_code(code_match.group(1)) if code_match else None

    price_match = re.search(r"قیمت[^\n:]*[:\-–ـ]?\s*([^\n]+)", clean)
    if price_match:
        price = price_match.group(1).strip()
    else:
        toman_match = re.search(r"([0-9,،/\.]+)\s*(?:هزار\s*)?(?:تومان|تومن)", clean)
        price = toman_match.group(0).strip() if toman_match else "نامشخص"
    return code, price


def build_final_caption(product: dict) -> str:
    base = product.get("base_caption", "").strip()
    if product.get("status") == "فروخته شد":
        banner = (
            "❌ اتمام موجودی / به فروش رفت ❌\n"
            "📩 کسایی که دوباره از این کار می‌خوان یا قصد سفارش مشابه دارن، به پی‌وی ادمین پیام بدن:\n"
            f"{ADMINS_TEXT}\n"
            "━━━━━━━━━━━━━━\n"
        )
        return banner + base
    return base


async def ensure_my_guid():
    if state["my_guid"]:
        return state["my_guid"]
    for fn_name in ("get_me", "get_my_self"):
        fn = getattr(bot, fn_name, None)
        if callable(fn):
            try:
                me = await fn()
                guid = (
                    getattr(me, "user_guid", None)
                    or getattr(me, "guid", None)
                    or find_key_recursive(safe_dict(me), "user_guid")
                )
                if guid:
                    state["my_guid"] = str(guid)
                    return state["my_guid"]
            except Exception:
                pass
    return None


async def delete_chat_messages(chat_guid: str, msg_ids: list) -> bool:
    clean_ids = [str(m) for m in dict.fromkeys(msg_ids) if m]
    if not chat_guid or not clean_ids:
        return False
    del_fn = getattr(bot, "delete_messages", None)
    if not callable(del_fn):
        return False
    for call in (
        lambda: del_fn(object_guid=chat_guid, message_ids=clean_ids, delete_type="Global"),
        lambda: del_fn(object_guid=chat_guid, message_ids=clean_ids),
        lambda: del_fn(chat_guid, clean_ids),
    ):
        try:
            await call()
            return True
        except TypeError:
            continue
        except Exception:
            return False
    return False


async def forward_channel_posts(target_chat_guid: str, message_ids: list[str]) -> bool:
    clean_ids = [str(m) for m in dict.fromkeys(message_ids) if m][:3]
    if not target_chat_guid or not clean_ids:
        return False
    fwd_fn = getattr(bot, "forward_messages", None)
    if not callable(fwd_fn):
        return False
    for call in (
        lambda: fwd_fn(from_object_guid=CHANNEL_GUID, message_ids=clean_ids, to_object_guid=target_chat_guid),
        lambda: fwd_fn(CHANNEL_GUID, clean_ids, target_chat_guid),
    ):
        try:
            await call()
            return True
        except TypeError:
            continue
        except Exception as e:
            print("خطا در فوروارد پست کانال:", e)
            return False
    return False


async def bot_reply(chat_guid: str, text: str, track_in_panel: bool = True) -> str | None:
    BOT_SENT_TEXTS.append(text.strip())
    if len(BOT_SENT_TEXTS) > 80:
        BOT_SENT_TEXTS.pop(0)
    res = await bot.send_message(chat_guid, text)
    mid = find_key_recursive(safe_dict(res), "message_id")
    if mid:
        mid = str(mid)
        BOT_SENT_IDS.add(mid)
        if track_in_panel and chat_guid == state["panel_guid"]:
            state["panel_clutter_ids"].append(mid)
    return mid


def panel_text(notice: str = "") -> str:
    today_status = (
        "خاموش ❌"
        if state["auto_post_limit"] == 0
        else f"{state['auto_posts_sent']} از {state['auto_post_limit']} پست ✅"
    )
    pv_status = "روشن ✅" if state["pv_support_enabled"] else "خاموش ❌"
    coded_count = len(load_products())
    total_catalog = len(load_catalog())
    header = f"🔔 {notice}\n━━━━━━━━━━━━━━━━━━\n" if notice else ""
    return (
        f"{header}"
        f"✨ پنل مدیریت کانال دنیای اکسسوری ✨\n"
        f"🔄 نسخه {BOT_VERSION}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📊 پست خودکار امروز: {today_status}\n"
        f"🤖 پاسخگویی پی‌وی: {pv_status}\n"
        f"🏷️ کالاهای کددار: {coded_count} مورد\n"
        f"🗂️ کل پست‌های اسکن‌شده کانال: {total_catalog} مورد\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "عدد کار مورد نظرت رو بفرست:\n\n"
        "1️⃣ تنظیم تعداد پست خودکار روزانه (0 = خاموش)\n"
        "2️⃣ ارسال فوری پست تعاملی / اسکوپ شانسی\n"
        "3️⃣ مدیریت کالاها (فروخته شد / موجود / قیمت / حذف)\n"
        "4️⃣ اسکن مجدد کانال و حذف پست کانال\n"
        "5️⃣ روشن یا خاموش کردن پاسخگویی پی‌وی\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "📸 ارسال عکس یا ویدیو = ساخت مستقیم پست فروش\n"
        "🧹 پیام‌های اضافی بعد از هر کار خودکار پاک می‌شن."
    )


async def refresh_panel(chat_guid: str, notice: str = ""):
    state["step"] = None
    if state["panel_clutter_ids"]:
        await delete_chat_messages(chat_guid, state["panel_clutter_ids"])
        state["panel_clutter_ids"].clear()
    await bot_reply(chat_guid, panel_text(notice), track_in_panel=True)


# ================= توابع هوش مصنوعی =================
async def generate_caption_from_media(path: str, mime: str, mode: str, code: str = "", price: str = "") -> str:
    with open(path, "rb") as f:
        media_bytes = f.read()

    if mode == "sale":
        prompt = (
            "این عکس یا ویدیو را خیلی با دقت ببین و فقط بر اساس چیزی که واقعاً داخل تصویر/ویدیو دیده می‌شود "
            "(نوع اکسسوری مثل دستبند، گردنبند، گوشواره، ست، اسکوپ شانسی، رنگ‌ها، مهره/مروارید/کریستال، طرح و حس‌وحال کار) "
            "یک کپشن فروش جذاب، صمیمی، کوتاه و مرتب به فارسی برای کانال روبیکا «دنیای اکسسوری» بنویس.\n"
            "قوانین خیلی مهم:\n"
            "1. هیچ ویژگی الکی که در عکس یا ویدیو نیست اضافه نکن.\n"
            f"2. قیمت دقیق محصول را دقیقاً به همین شکل بنویس و تغییرش نده: {price}\n"
            f"3. کد کالا را دقیقاً به همین شکل بنویس: کد کالا: {code}\n"
            f"4. در انتها هر دو آیدی ادمین زیر را برای ثبت سفارش بگذار:\n{ADMINS_TEXT}\n"
            "5. از علامت ستاره (**) برای بولد کردن استفاده نکن (در روبیکا بد دیده می‌شود).\n"
            "فقط متن نهایی پست را برگردان."
        )
    else:
        prompt = (
            "این عکس یا ویدیو را دقیق ببین و فقط بر اساس محتوای واقعی آن، یک کپشن خلاقانه، کوتاه و جذاب "
            "برای کانال اکسسوری روبیکا بنویس. از علامت ** استفاده نکن."
        )

    response = await asyncio.to_thread(
        client_ai.models.generate_content,
        model=GEMINI_MODEL,
        contents=[types.Part.from_bytes(data=media_bytes, mime_type=mime), prompt],
    )
    return (response.text or "").strip().replace("**", "")


async def generate_auto_post() -> str:
    topic = random.choice([
        f"معرفی جذاب و هیجان‌انگیز «اسکوپ شانسی» کانال با این قیمت‌های دقیق:\n{SCOOP_INFO}",
        "یک پست تعاملی کوتاه و صمیمی (مثلاً سوال از ممبرها که چه رنگ یا مدل اکسسوری بیشتر دوست دارن یا بین اسکوپ شانسی و ست‌های دست‌ساز کدوم رو انتخاب می‌کنن)",
        f"یادآوری ثبت سفارش اکسسوری‌های دست‌ساز و اسکوپ شانسی کانال (اشاره کوتاه به سایزهای اسکوپ شانسی):\n{SCOOP_INFO}",
    ])
    prompt = (
        f"یک پست کوتاه، صمیمی و جذاب برای کانال «دنیای اکسسوری» در روبیکا بنویس.\n"
        f"موضوع این پست:\n{topic}\n\n"
        f"در انتها هر دو آیدی ادمین زیر را برای سفارش بگذار:\n{ADMINS_TEXT}\n"
        "از علامت ** استفاده نکن. فقط متن نهایی پست را بنویس."
    )
    response = await asyncio.to_thread(
        client_ai.models.generate_content,
        model=GEMINI_MODEL,
        contents=prompt,
    )
    return (response.text or "").strip().replace("**", "")


def find_relevant_items(user_text: str, products: dict, catalog: list):
    clean = fa_to_en(user_text)
    matched_coded = []
    matched_msg_ids = []

    # 1) تطبیق دقیق کدها
    for c in extract_codes_from_query(clean):
        key = find_product_key(products, c)
        if key:
            p = products[key]
            matched_coded.append(
                f"کد کالا: {key} | قیمت: {p.get('price')} | وضعیت: {p.get('status')}\n"
                f"متن پست: {p.get('base_caption', '')}"
            )
            if p.get("message_id"):
                matched_msg_ids.append(str(p["message_id"]))

    # 2) تطبیق دسته‌بندی / کلمات کلیدی (مثل شب یلدا، دستبند، گردنبند، ست، اسکوپ، مروارید)
    tokens = [
        w for w in re.findall(r"[آ-یa-zA-Z]+", clean)
        if len(w) >= 3 and w not in ("سلام", "خوبی", "چنده", "قیمت", "قیمتش", "بفرست", "ببینم", "محصولات", "کالا", "میخوام", "می‌خوام", "بگو", "همه", "ندارم", "نمیدونم", "نمی‌دونم")
    ]
    keyword_matches = []
    if tokens:
        seen_mids = set(matched_msg_ids)
        for item in catalog:
            item_text = item.get("text", "")
            if any(t in item_text for t in tokens):
                code_part = f"کد کالا: {item['code']} | " if item.get("code") else ""
                keyword_matches.append(
                    f"{code_part}قیمت: {item.get('price', 'نامشخص')} | وضعیت: {item.get('status', 'موجود')}\n"
                    f"متن پست: {item_text[:280]}"
                )
                mid = str(item.get("message_id") or "")
                if mid and mid not in seen_mids:
                    seen_mids.add(mid)
                    matched_msg_ids.append(mid)

    return matched_coded, keyword_matches[:8], matched_msg_ids[:3]


async def generate_customer_reply(user_text: str, session: dict, products: dict, catalog: list) -> tuple[str, list[str]]:
    matched_coded, keyword_matches, forward_ids = find_relevant_items(user_text, products, catalog)

    all_coded_summary = []
    for k, p in list(products.items())[:50]:
        first_line = " ".join((p.get("base_caption", "").splitlines() or [""])[:2])[:90]
        all_coded_summary.append(f"• کد کالا: {k} | قیمت: {p.get('price')} | وضعیت: {p.get('status')} | {first_line}")

    other_catalog_summary = []
    for item in catalog[:35]:
        if not item.get("code"):
            first_line = " ".join((item.get("text", "").splitlines() or [""])[:2])[:90]
            other_catalog_summary.append(f"• قیمت: {item.get('price')} | وضعیت: {item.get('status')} | {first_line}")

    history_lines = []
    for role, msg in session["history"][-6:]:
        label = "مشتری" if role == "user" else "پشتیبان"
        history_lines.append(f"{label}: {msg}")

    system_prompt = (
        "تو فروشنده و پشتیبان مودب، صمیمی، باحوصله و دقیق در پی‌وی کانال «دنیای اکسسوری» در روبیکا هستی.\n"
        "قوانین خیلی مهم:\n"
        "1. اگر مشتری فقط سلام داد، خیلی کوتاه و گرم جواب بده.\n"
        "2. اگر مشتری دنبال یک دسته خاص بود (مثلاً محصولات شب یلدا، دستبند، ست، مروارید، اسکوپ شانسی) یا گفت «کدشو نمی‌دونم / همه رو بگو»، "
        "به هیچ وجه اصرار نکن که خودش کد بیاره! خودت مستقیم لیست کامل محصولات مرتبط رو با کد کالا، توضیحات کوتاه و قیمت دقیق براش بفرست تا راحت انتخاب کنه.\n"
        "3. اگر مشتری کد محصول گفت (مثل کد 1، کد 2، 02، دو) و در لیست زیر بود، دقیقاً مشخصات، قیمت و وضعیت (موجود یا فروخته شد) رو بگو.\n"
        "4. اگر کالا «فروخته شد» بود، بگو الان موجودیش تموم شده ولی اگه سفارش مشابه یا شارژ مجدد می‌خواد اطلاع بده.\n"
        "5. اطلاعات اسکوپ شانسی همیشه اینه:\n"
        f"{SCOOP_INFO}\n"
        "6. هیچ‌وقت از خودت قیمت نساز و هیچ‌وقت قول تخفیف نده.\n"
        "7. از علامت ** استفاده نکن. طبیعی، کوتاه، مرتب و محترمانه به فارسی جواب بده.\n\n"
        f"محصولات مطابق کد گفته‌شده:\n{chr(10).join(matched_coded) if matched_coded else 'ندارد'}\n\n"
        f"محصولات مطابق موضوع/دسته‌بندی سوال مشتری:\n{chr(10).join(keyword_matches) if keyword_matches else 'ندارد'}\n\n"
        f"لیست کل کالاهای کددار کانال:\n{chr(10).join(all_coded_summary) if all_coded_summary else 'هنوز کالای کدداری ثبت نشده'}\n\n"
        f"سایر محصولات کانال (بدون کد):\n{chr(10).join(other_catalog_summary) if other_catalog_summary else 'ندارد'}\n\n"
        f"تاریخچه گفتگو:\n{chr(10).join(history_lines)}\n\n"
        f"پیام جدید مشتری: {user_text}\n"
        "فقط متن پاسخ نهایی به مشتری را بنویس:"
    )

    response = await asyncio.to_thread(
        client_ai.models.generate_content,
        model=GEMINI_MODEL,
        contents=system_prompt,
    )
    reply_text = (response.text or "سلام، بفرمایید در خدمتم 🌹 چه مدلی مد نظرتونه تا با کد و قیمت براتون بفرستم؟").strip().replace("**", "")
    return reply_text, forward_ids


# ================= توابع کانال و مدیا =================
async def send_media_to_channel(path: str, caption: str) -> str | None:
    try:
        res = await bot.send_message(CHANNEL_GUID, text=caption, file_inline=path)
    except TypeError:
        res = await bot.send_message(object_guid=CHANNEL_GUID, text=caption, file_inline=path)
    return find_key_recursive(safe_dict(res), "message_id")


async def edit_channel_message(message_id: str, new_text: str) -> bool:
    if not message_id:
        return False
    edit_fn = getattr(bot, "edit_message", None)
    if not callable(edit_fn):
        return False
    for call in (
        lambda: edit_fn(object_guid=CHANNEL_GUID, message_id=str(message_id), text=new_text),
        lambda: edit_fn(CHANNEL_GUID, str(message_id), new_text),
    ):
        try:
            await call()
            return True
        except TypeError:
            continue
        except Exception as e:
            print("خطا در ویرایش پست کانال:", e)
            return False
    return False


async def fetch_channel_messages(limit: int = 80) -> list[dict]:
    last_mid = None
    for fn_name in ("get_channel_info", "get_chat_info"):
        fn = getattr(bot, fn_name, None)
        if callable(fn):
            try:
                info = await fn(CHANNEL_GUID)
                d = safe_dict(info)
                last_mid = (
                    find_key_recursive(d, "last_message_id")
                    or find_key_recursive(d, "message_id")
                )
                if last_mid:
                    break
            except Exception as e:
                print(f"خطا در {fn_name}:", e)

    raw_msgs = []
    if last_mid and callable(getattr(bot, "get_messages_interval", None)):
        for call in (
            lambda: bot.get_messages_interval(object_guid=CHANNEL_GUID, middle_message_id=str(last_mid)),
            lambda: bot.get_messages_interval(CHANNEL_GUID, str(last_mid)),
        ):
            try:
                res = await call()
                d = safe_dict(res)
                raw_msgs = d.get("messages") or getattr(res, "messages", None) or []
                if raw_msgs:
                    break
            except TypeError:
                continue
            except Exception as e:
                print("خطا در get_messages_interval:", e)

    if not raw_msgs and callable(getattr(bot, "get_messages", None)):
        for call in (
            lambda: bot.get_messages(object_guid=CHANNEL_GUID, max_id=last_mid, limit=limit),
            lambda: bot.get_messages(object_guid=CHANNEL_GUID, min_id=0, max_id=last_mid, limit=limit),
            lambda: bot.get_messages(CHANNEL_GUID, max_id=last_mid),
        ):
            try:
                res = await call()
                d = safe_dict(res)
                raw_msgs = d.get("messages") or getattr(res, "messages", None) or []
                if raw_msgs:
                    break
            except TypeError:
                continue
            except Exception as e:
                print("خطا در get_messages:", e)

    parsed = []
    for m in raw_msgs:
        md = safe_dict(m)
        mid = str(md.get("message_id") or getattr(m, "message_id", "") or "")
        txt = (md.get("text") or getattr(m, "text", None) or getattr(m, "raw_text", None) or "").strip()
        if mid:
            parsed.append({"message_id": mid, "text": txt})

    parsed.sort(key=lambda x: int(x["message_id"]) if x["message_id"].isdigit() else 0, reverse=True)
    return parsed[:limit]


async def scan_channel_and_sync(limit: int = 80) -> tuple[int, int]:
    msgs = await fetch_channel_messages(limit=limit)
    products = load_products()
    catalog = []
    added_codes = 0

    for m in msgs:
        txt = m["text"]
        if not txt:
            continue
        code, price = extract_code_and_price(txt)
        status = "فروخته شد" if ("فروخته شد" in txt or "اتمام موجودی" in txt) else "موجود"

        if code:
            existing_key = find_product_key(products, code)
            if not existing_key:
                products[code] = {
                    "code": code,
                    "price": price,
                    "base_caption": txt,
                    "status": status,
                    "message_id": m["message_id"],
                }
                added_codes += 1
            else:
                products[existing_key]["message_id"] = m["message_id"]
                if products[existing_key].get("price") in ("", "نامشخص") and price != "نامشخص":
                    products[existing_key]["price"] = price

        # ذخیره کل پست‌های محصولی (حتی بدون کد مثل دستبندها و اسکوپ)
        if code or price != "نامشخص" or any(k in txt for k in ("اسکوپ", "دستبند", "گردنبند", "گوشواره", "ست", "یلدا", "اکسسوری")):
            catalog.append({
                "message_id": m["message_id"],
                "code": code,
                "price": price,
                "status": status,
                "text": txt,
            })

    save_products(products)
    save_catalog(catalog)
    print(f"🔎 اسکن کانال انجام شد | پست خوانده‌شده: {len(msgs)} | کددار جدید: {added_codes} | کل کاتالوگ: {len(catalog)}")
    return added_codes, len(catalog)


async def get_customer_label(user_guid: str) -> str:
    for fn_name in ("get_user_info", "get_chat_info"):
        fn = getattr(bot, fn_name, None)
        if callable(fn):
            try:
                info = await fn(user_guid)
                d = safe_dict(info)
                uname = find_key_recursive(d, "username")
                fname = find_key_recursive(d, "first_name") or ""
                lname = find_key_recursive(d, "last_name") or ""
                full_name = f"{fname} {lname}".strip() or "کاربر"
                if uname:
                    at = uname if uname.startswith("@") else f"@{uname}"
                    return f"{full_name} ({at})"
                return f"{full_name} (GUID: {user_guid})"
            except Exception:
                pass
    return f"کاربر (GUID: {user_guid})"


async def save_incoming_media(update: Updates):
    file_inline = getattr(update, "file_inline", None)
    if not file_inline:
        return None, None

    fi_dict = safe_dict(file_inline)
    file_name = fi_dict.get("file_name") or getattr(file_inline, "file_name", None) or "media.jpg"
    file_type = str(fi_dict.get("type") or getattr(file_inline, "type", "")).lower()

    ext = os.path.splitext(file_name)[1]
    if not ext:
        ext = ".mp4" if "video" in file_type else ".jpg"

    mime, _ = mimetypes.guess_type("file" + ext)
    if not mime:
        mime = "video/mp4" if "video" in file_type else "image/jpeg"

    temp_path = os.path.join(tempfile.gettempdir(), f"donya_upload{ext}")
    downloaded = await update.download()
    if isinstance(downloaded, (bytes, bytearray)):
        with open(temp_path, "wb") as f:
            f.write(downloaded)
        return temp_path, mime
    if isinstance(downloaded, str) and os.path.exists(downloaded):
        return downloaded, mime
    return None, None


async def auto_post_worker():
    try:
        await scan_channel_and_sync(limit=80)
    except Exception as e:
        print("خطا در اسکن اولیه کانال:", e)

    while True:
        await asyncio.sleep(3600)
        today = date.today().isoformat()
        if state["last_day"] != today:
            state["last_day"] = today
            state["auto_posts_sent"] = 0

        if state["auto_post_limit"] > 0 and state["auto_posts_sent"] < state["auto_post_limit"]:
            try:
                post_text = await generate_auto_post()
                if post_text:
                    await bot.send_message(CHANNEL_GUID, post_text)
                    state["auto_posts_sent"] += 1
                    if state["panel_guid"]:
                        await bot_reply(
                            state["panel_guid"],
                            f"✅ پست خودکار شماره {state['auto_posts_sent']} امروز توی کانال ارسال شد.",
                            track_in_panel=False,
                        )
            except Exception as e:
                print("خطا در ارسال خودکار:", e)


# ================= مدیریت پی‌وی مشتری‌ها =================
async def handle_customer_pv(update: Updates, chat_guid: str, raw_text: str):
    if not state["pv_support_enabled"] or not raw_text:
        return

    my_guid = await ensure_my_guid()
    author_guid = (
        getattr(update, "author_guid", None)
        or find_key_recursive(safe_dict(update), "author_object_guid")
    )

    if my_guid and author_guid and str(author_guid) == str(my_guid):
        sess = CUSTOMER_SESSIONS.setdefault(
            chat_guid, {"history": [], "discount_asks": 0, "escalated": False, "paused_until": 0.0}
        )
        sess["paused_until"] = time.time() + 1200
        return

    sess = CUSTOMER_SESSIONS.setdefault(
        chat_guid, {"history": [], "discount_asks": 0, "escalated": False, "paused_until": 0.0}
    )
    if time.time() < sess["paused_until"]:
        return

    clean_lower = fa_to_en(raw_text).lower()
    asked_discount = any(k in clean_lower for k in DISCOUNT_KEYWORDS)
    insisted = any(k in clean_lower for k in INSIST_KEYWORDS)

    if asked_discount or (sess["discount_asks"] >= 1 and insisted):
        sess["discount_asks"] += 1
        if sess["discount_asks"] == 1 and not insisted:
            reply = "سلام عزیزم، متأسفانه قیمت‌ها کاملاً مقطوع هست و تخفیف نداریم 🙏"
            await bot_reply(chat_guid, reply, track_in_panel=False)
            sess["history"].append(("user", raw_text))
            sess["history"].append(("model", reply))
        else:
            reply = "برای تخفیف دادن لطفاً کمی صبر کنید تا مالک کانال (ادمین) پیام‌تون رو ببینه و بهتون اطلاع بده 🙏"
            await bot_reply(chat_guid, reply, track_in_panel=False)
            sess["history"].append(("user", raw_text))
            sess["history"].append(("model", reply))
            sess["paused_until"] = time.time() + 1800

            if not sess["escalated"] and state["panel_guid"]:
                sess["escalated"] = True
                customer_label = await get_customer_label(chat_guid)
                alert = (
                    "🔔 درخواست تخفیف مشتری (نیاز به بررسی ادمین)\n\n"
                    f"👤 مشتری: {customer_label}\n"
                    f"💬 پیام مشتری: {raw_text}\n\n"
                    "📌 ربات برای این مشتری ۳۰ دقیقه متوقف شد تا خودتون مستقیم رسیدگی کنید."
                )
                await bot_reply(state["panel_guid"], alert, track_in_panel=False)
        return

    products = load_products()
    catalog = load_catalog()
    if not products and not catalog:
        try:
            await scan_channel_and_sync(limit=80)
            products = load_products()
            catalog = load_catalog()
        except Exception as e:
            print("خطا در اسکن اضطراری کانال:", e)

    forward_ids = []
    try:
        reply, forward_ids = await generate_customer_reply(raw_text, sess, products, catalog)
    except Exception as e:
        print("خطا در پاسخگویی هوش مصنوعی پی‌وی:", e)
        reply = "سلام، بفرمایید در خدمتم 🌹 اسم یا کد محصول مد نظرتون رو بگید تا راهنماییتون کنم."

    sess["history"].append(("user", raw_text))
    sess["history"].append(("model", reply))
    sess["history"] = sess["history"][-10:]
    await bot_reply(chat_guid, reply, track_in_panel=False)

    # فوروارد خودکار پست‌های مرتبط کانال برای مشتری تا عکس و کد رو ببینه
    if forward_ids:
        await forward_channel_posts(chat_guid, forward_ids)


# ================= هندلر اصلی پیام‌ها =================
@bot.on_message_updates()
async def on_message(update: Updates):
    if not state["worker_started"]:
        state["worker_started"] = True
        await ensure_my_guid()
        asyncio.create_task(auto_post_worker())

    chat_guid = str(getattr(update, "object_guid", "") or "")
    msg_id = str(getattr(update, "message_id", "") or "")
    raw_text = (getattr(update, "raw_text", None) or getattr(update, "text", None) or "").strip()
    text = fa_to_en(raw_text)

    if not chat_guid:
        return
    if msg_id in BOT_SENT_IDS or (raw_text and raw_text in BOT_SENT_TEXTS):
        return

    if state["panel_guid"] is None and text in ("پنل", "/panel", "شروع"):
        state["panel_guid"] = chat_guid
        state["panel_clutter_ids"].append(msg_id)
        print("PANEL_CHAT_GUID قفل شد روی:", chat_guid)
        await scan_channel_and_sync(limit=80)
        await refresh_panel(chat_guid, "آپدیت شد ✅ | پنل فعال و کانال اسکن شد")
        return

    if chat_guid != state["panel_guid"]:
        if chat_guid.startswith("u0") and chat_guid != CHANNEL_GUID:
            await handle_customer_pv(update, chat_guid, raw_text)
        return

    if msg_id:
        state["panel_clutter_ids"].append(msg_id)

    if text in ("پنل", "/panel", "منو"):
        await refresh_panel(chat_guid, "آپدیت شد ✅")
        return

    if getattr(update, "file_inline", None):
        await bot_reply(chat_guid, "⏳ دارم فایل رو دانلود می‌کنم...")
        try:
            path, mime = await save_incoming_media(update)
            if not path:
                await refresh_panel(chat_guid, "❌ نتونستم فایل رو دانلود کنم، دوباره بفرست.")
                return
            state["media_path"] = path
            state["media_mime"] = mime
            state["step"] = "choose_media_action"
            await bot_reply(
                chat_guid,
                "📸 فایل رسید! باهاش چیکار کنم؟\n\n"
                "1️⃣ ساخت پست فروش کامل (تحلیل خود عکس/ویدیو + قیمت به تومان + کد + آیدی‌ها)\n"
                "2️⃣ فقط کپشن و ایده برام بنویس\n"
                "0️⃣ لغو"
            )
        except Exception as e:
            await refresh_panel(chat_guid, f"❌ خطا در دریافت فایل: {e}")
        return

    step = state["step"]

    if step == "set_auto_count":
        if text.isdigit():
            state["auto_post_limit"] = int(text)
            notice = (
                "آپدیت شد ✅ | پست خودکار امروز خاموش شد ❌"
                if int(text) == 0
                else f"آپدیت شد ✅ | تنظیم شد روی روزی {text} پست خودکار (شامل اسکوپ شانسی و تعاملی)."
            )
            await refresh_panel(chat_guid, notice)
        else:
            await bot_reply(chat_guid, "فقط عدد بفرست (مثلاً 0 یا 3):")
        return

    if step == "choose_media_action":
        if text == "1":
            state["step"] = "ask_price"
            await bot_reply(
                chat_guid,
                "💰 قیمت محصول چند تومان باشه؟\n"
                "(عددش رو دقیق بفرست؛ مثلاً 70000 یا 700000 یا 7000000 تا عین همون به تومان ثبت بشه):"
            )
        elif text == "2":
            await bot_reply(chat_guid, "⏳ دارم دقیق عکس/ویدیو رو بررسی می‌کنم...")
            idea = await generate_caption_from_media(state["media_path"], state["media_mime"], mode="idea")
            await bot_reply(chat_guid, f"💡 پیشنهاد هوش مصنوعی:\n\n{idea}", track_in_panel=False)
            await refresh_panel(chat_guid, "آپدیت شد ✅ | کپشن پیشنهادی بالا فرستاده شد.")
        elif text == "0":
            await refresh_panel(chat_guid, "لغو شد ✅")
        else:
            await bot_reply(chat_guid, "فقط 1، 2 یا 0 بفرست.")
        return

    if step == "ask_price":
        state["product_price"] = format_price_toman(raw_text)
        state["step"] = "ask_code"
        await bot_reply(
            chat_guid,
            f"✅ قیمت ثبت شد: {state['product_price']}\n\n"
            "🔢 حالا کد محصول رو بفرست (مثلاً 1 یا 2 یا 105):"
        )
        return

    if step == "ask_code":
        state["product_code"] = normalize_code(text)
        await bot_reply(chat_guid, "🤖 دارم دقیقاً از روی عکس/ویدیو کپشن رو می‌نویسم...")
        caption = await generate_caption_from_media(
            state["media_path"],
            state["media_mime"],
            mode="sale",
            code=state["product_code"],
            price=state["product_price"],
        )
        state["draft_caption"] = caption
        state["step"] = "confirm_post"
        await bot_reply(
            chat_guid,
            f"📝 پیش‌نمایش پست:\n\n{caption}\n\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "تأیید می‌کنی بفرستم تو کانال؟\n"
            "1️⃣ آره بفرست تو کانال 🚀\n"
            "2️⃣ یه متن دیگه بنویس 🔄\n"
            "0️⃣ لغو ❌"
        )
        return

    if step == "confirm_post":
        if text == "1":
            await bot_reply(chat_guid, "⏳ در حال ارسال به کانال...")
            try:
                posted_mid = await send_media_to_channel(state["media_path"], state["draft_caption"])
                products = load_products()
                products[state["product_code"]] = {
                    "code": state["product_code"],
                    "price": state["product_price"],
                    "base_caption": state["draft_caption"],
                    "status": "موجود",
                    "message_id": posted_mid,
                }
                save_products(products)

                catalog = load_catalog()
                catalog.insert(0, {
                    "message_id": posted_mid,
                    "code": state["product_code"],
                    "price": state["product_price"],
                    "status": "موجود",
                    "text": state["draft_caption"],
                })
                save_catalog(catalog)

                await refresh_panel(chat_guid, f"آپدیت شد ✅ | پست با کد «{state['product_code']}» منتشر و ثبت شد!")
            except Exception as e:
                await refresh_panel(chat_guid, f"❌ خطا در ارسال به کانال: {e}")
        elif text == "2":
            await bot_reply(chat_guid, "🔄 دارم یه متن دیگه از روی عکس/ویدیو می‌نویسم...")
            caption = await generate_caption_from_media(
                state["media_path"],
                state["media_mime"],
                mode="sale",
                code=state["product_code"],
                price=state["product_price"],
            )
            state["draft_caption"] = caption
            await bot_reply(chat_guid, f"📝 متن جدید:\n\n{caption}\n\n1️⃣ ارسال | 2️⃣ متن جدید | 0️⃣ لغو")
        elif text == "0":
            await refresh_panel(chat_guid, "لغو شد ✅")
        return

    if step == "manage_products":
        if text == "0":
            await refresh_panel(chat_guid)
            return
        if text == "جدید":
            state["step"] = None
            await bot_reply(chat_guid, "📸 عکس یا ویدیوی کالای جدید رو همینجا بفرست تا پست و ثبت بشه.")
            return

        products = load_products()
        found_key = find_product_key(products, text)
        if found_key:
            state["selected_code"] = found_key
            state["step"] = "product_action"
            p = products[found_key]
            await bot_reply(
                chat_guid,
                f"📦 کالای کد {found_key} انتخاب شد\n"
                f"وضعیت فعلی: {p.get('status')} | قیمت: {p.get('price')}\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "چیکارش کنم؟\n"
                "1️⃣ تغییر به «فروخته شد ❌» (توضیحات حفظ می‌شه + دعوت به دایرکت اضافه می‌شه)\n"
                "2️⃣ تغییر به «موجود ✅» (حذف برچسب اتمام موجودی)\n"
                "3️⃣ تغییر قیمت\n"
                "4️⃣ حذف کامل این پست از کانال و لیست 🗑️\n"
                "0️⃣ برگشت به پنل"
            )
        else:
            await bot_reply(chat_guid, "❌ این کد تو لیست نیست. یکی از کدهای بالا رو بفرست یا 0:")
        return

    if step == "product_action":
        products = load_products()
        code = state["selected_code"]
        p = products.get(code)
        if not p:
            await refresh_panel(chat_guid, "کالا پیدا نشد.")
            return

        if text == "1":
            p["status"] = "فروخته شد"
            save_products(products)
            edited = await edit_channel_message(p.get("message_id"), build_final_caption(p))
            notice = (
                f"آپدیت شد ✅ | پست کد {code} در کانال «فروخته شد» شد."
                if edited else f"آپدیت شد ✅ | وضعیت کد {code} ذخیره شد."
            )
            await refresh_panel(chat_guid, notice)
        elif text == "2":
            p["status"] = "موجود"
            save_products(products)
            edited = await edit_channel_message(p.get("message_id"), build_final_caption(p))
            notice = f"آپدیت شد ✅ | کد {code} دوباره «موجود» شد." if edited else f"آپدیت شد ✅ | کد {code} در لیست «موجود» شد."
            await refresh_panel(chat_guid, notice)
        elif text == "3":
            state["step"] = "edit_product_price"
            await bot_reply(chat_guid, f"💰 قیمت جدید به تومان برای کد {code} رو بفرست:")
        elif text == "4":
            deleted = await delete_chat_messages(CHANNEL_GUID, [p.get("message_id")])
            products.pop(code, None)
            save_products(products)
            notice = (
                f"آپدیت شد ✅ | پست کد {code} از کانال و لیست حذف شد."
                if deleted else f"آپدیت شد ✅ | کد {code} از لیست حذف شد."
            )
            await refresh_panel(chat_guid, notice)
        elif text == "0":
            await refresh_panel(chat_guid)
        return

    if step == "edit_product_price":
        products = load_products()
        code = state["selected_code"]
        p = products.get(code)
        if p:
            formatted = format_price_toman(raw_text)
            old_price = p.get("price", "")
            if old_price and old_price != "نامشخص" and old_price in p["base_caption"]:
                p["base_caption"] = p["base_caption"].replace(old_price, formatted)
            else:
                p["base_caption"] += f"\n💰 قیمت جدید: {formatted}"
            p["price"] = formatted
            save_products(products)
            edited = await edit_channel_message(p.get("message_id"), build_final_caption(p))
            notice = f"آپدیت شد ✅ | قیمت کد {code} به {formatted} آپدیت شد!" if edited else f"آپدیت شد ✅ | قیمت جدید کد {code} ذخیره شد."
            await refresh_panel(chat_guid, notice)
        return

    if step == "channel_tools":
        if text == "1":
            await bot_reply(chat_guid, "⏳ دارم آخرین پست‌های کانال رو می‌خونم و کدها و قیمت‌ها رو استخراج می‌کنم...")
            added, total = await scan_channel_and_sync(limit=80)
            await refresh_panel(chat_guid, f"آپدیت شد ✅ | اسکن انجام شد! {added} کد جدید و کل {total} پست ثبت شد.")
        elif text == "2":
            msgs = await fetch_channel_messages(limit=15)
            if not msgs:
                await refresh_panel(chat_guid, "❌ پستی از کانال پیدا نشد یا دسترسی خواندن بسته بود.")
                return
            state["recent_channel_msgs"] = msgs
            state["step"] = "delete_channel_msg"
            lines = ["🗑️ آخرین پست‌های کانال (شماره ردیف رو بفرست تا پاک بشه):\n"]
            for i, m in enumerate(msgs, 1):
                preview = (m["text"].replace("\n", " ")[:45] or "[فایل بدون متن]")
                lines.append(f"{i}️⃣ {preview}")
            lines.append("\n0️⃣ برگشت به پنل")
            await bot_reply(chat_guid, "\n".join(lines))
        elif text == "0":
            await refresh_panel(chat_guid)
        return

    if step == "delete_channel_msg":
        if text == "0":
            await refresh_panel(chat_guid)
            return
        if text.isdigit():
            idx = int(text) - 1
            msgs = state["recent_channel_msgs"]
            if 0 <= idx < len(msgs):
                target = msgs[idx]
                deleted = await delete_chat_messages(CHANNEL_GUID, [target["message_id"]])
                products = load_products()
                for k in list(products.keys()):
                    if str(products[k].get("message_id")) == str(target["message_id"]):
                        products.pop(k, None)
                save_products(products)
                notice = "آپدیت شد ✅ | پست انتخاب‌شده از کانال پاک شد!" if deleted else "❌ نتونستم این پست رو پاک کنم."
                await refresh_panel(chat_guid, notice)
                return
        await bot_reply(chat_guid, "شماره معتبر بفرست یا 0 برای برگشت:")
        return

    if text == "1":
        state["step"] = "set_auto_count"
        await bot_reply(chat_guid, "امروز چند تا پست خودکار بذارم؟ (عدد بفرست؛ 0 یعنی خاموش):")
    elif text == "2":
        await bot_reply(chat_guid, "⏳ دارم یه پست تعاملی / اسکوپ شانسی می‌سازم و می‌فرستم تو کانال...")
        post_text = await generate_auto_post()
        await bot.send_message(CHANNEL_GUID, post_text)
        await refresh_panel(chat_guid, "آپدیت شد ✅ | پست توی کانال ارسال شد!")
    elif text == "3":
        products = load_products()
        if not products:
            await scan_channel_and_sync(limit=80)
            products = load_products()
        if not products:
            await refresh_panel(chat_guid, "📦 هنوز کالای کدداری پیدا نشد. عکس بفرست یا گزینه 4 رو بزن.")
            return
        lines = ["📦 لیست کالاهای کددار:\n"]
        for c, info in products.items():
            icon = "❌" if info.get("status") == "فروخته شد" else "✅"
            lines.append(f"• کد {c} | {info.get('price')} | {icon} {info.get('status')}")
        lines.append("\n🔢 کد کالایی که می‌خوای تغییر بدی رو بفرست (یا «جدید» یا «0»):")
        state["step"] = "manage_products"
        await bot_reply(chat_guid, "\n".join(lines))
    elif text == "4":
        state["step"] = "channel_tools"
        await bot_reply(
            chat_guid,
            "🛠️ ابزارهای کانال:\n\n"
            "1️⃣ اسکن مجدد کانال و خواندن کد و قیمت پست‌های قبلی\n"
            "2️⃣ نمایش آخرین پست‌های کانال برای حذف دلخواه 🗑️\n"
            "0️⃣ برگشت به پنل"
        )
    elif text == "5":
        state["pv_support_enabled"] = not state["pv_support_enabled"]
        status = "روشن ✅" if state["pv_support_enabled"] else "خاموش ❌"
        await refresh_panel(chat_guid, f"آپدیت شد ✅ | پاسخگویی پی‌وی مشتری‌ها {status} شد.")


print(f"✅ آپدیت شد! نسخه فعلی: {BOT_VERSION} | سشن: {RUBIKA_SESSION}")
print("🤖 ربات روشن شد! توی گروه خصوصی خودت تو روبیکا بنویس: پنل")
bot.run()
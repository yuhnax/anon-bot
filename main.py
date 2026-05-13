import asyncio
import logging
import random
import string
import time
from datetime import datetime

from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
import aiosqlite

# ==========================================
# الإعدادات
# ==========================================
API_ID = 25649319
API_HASH = "e94f25bb71b94a71b2b1a4bf76daf028"
BOT_TOKEN = "8988728642:AAFS3BStNVBujum6QPiQ87l3Sp54nXRI0FM"
BOT_USERNAME = "xSmailbot"

SPAM_SECONDS = 10
MAX_MESSAGE_LENGTH = 1000
DATABASE_PATH = "database.db"

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

app = Client("anonymous_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)
spam_memory = {}

# ==========================================
# دوال المساعدة
# ==========================================
def generate_code():
    return ''.join(random.choices(string.ascii_letters + string.digits, k=10))

def escape_markdown(text):
    special_chars = ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
    for char in special_chars:
        text = text.replace(char, f'\\{char}')
    return text

# ==========================================
# قاعدة البيانات
# ==========================================
async def init_db():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, code TEXT UNIQUE)")
        await db.execute("CREATE TABLE IF NOT EXISTS blocked (owner_id INTEGER, blocked_id INTEGER, PRIMARY KEY (owner_id, blocked_id))")
        await db.execute("CREATE TABLE IF NOT EXISTS stats (user_id INTEGER PRIMARY KEY, messages_received INTEGER DEFAULT 0)")
        await db.execute("CREATE TABLE IF NOT EXISTS sessions (sender_id INTEGER PRIMARY KEY, owner_id INTEGER)")
        await db.commit()
    logger.info("✅ قاعدة البيانات جاهزة")

async def get_user_code(user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT code FROM users WHERE user_id = ?", (user_id,))
        return await cursor.fetchone()

async def create_user_code(user_id, code):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO users (user_id, code) VALUES (?, ?)", (user_id, code))
        await db.commit()

async def delete_user_code(user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        await db.commit()

async def is_blocked(owner_id, sender_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT 1 FROM blocked WHERE owner_id = ? AND blocked_id = ?", (owner_id, sender_id))
        return await cursor.fetchone() is not None

async def block_user(owner_id, sender_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO blocked (owner_id, blocked_id) VALUES (?, ?)", (owner_id, sender_id))
        await db.commit()

async def increment_stats(user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            INSERT INTO stats (user_id, messages_received) VALUES (?, 1)
            ON CONFLICT(user_id) DO UPDATE SET messages_received = messages_received + 1
        """, (user_id,))
        await db.commit()

async def get_stats(user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT messages_received FROM stats WHERE user_id = ?", (user_id,))
        received = await cursor.fetchone()
        cursor = await db.execute("SELECT COUNT(*) FROM blocked WHERE owner_id = ?", (user_id,))
        blocked_count = await cursor.fetchone()
        cursor = await db.execute("SELECT 1 FROM users WHERE user_id = ?", (user_id,))
        has_link = await cursor.fetchone()
        return {
            "messages_received": received[0] if received else 0,
            "blocked_count": blocked_count[0] if blocked_count else 0,
            "has_link": has_link is not None
        }

async def create_session(sender_id, owner_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO sessions (sender_id, owner_id) VALUES (?, ?)", (sender_id, owner_id))
        await db.commit()

async def get_session(sender_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT owner_id FROM sessions WHERE sender_id = ?", (sender_id,))
        return await cursor.fetchone()

async def delete_session(sender_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM sessions WHERE sender_id = ?", (sender_id,))
        await db.commit()

async def get_user_id_by_code(code):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("SELECT user_id FROM users WHERE code = ?", (code,))
        return await cursor.fetchone()

# ==========================================
# أوامر البوت
# ==========================================

@app.on_message(filters.command("start"))
async def handle_start(_, message: Message):
    """معالج أمر /start - للدخول العادي وعبر الروابط"""
    args = message.command
    logger.info(f"👤 مستخدم {message.from_user.id} أرسل /start")
    
    # دخول عادي بدون رابط
    if len(args) == 1:
        await message.reply(
            "👋 أهلاً بك في بوت الاعترافات المجهولة\n\n"
            "📌 **الأوامر المتاحة:**\n"
            "/start - عرض هذه الرسالة\n"
            "/رابطي - إنشاء رابطك الشخصي\n"
            "/الغاء - حذف رابطك\n"
            "/احصائياتي - عرض إحصائياتك"
        )
        return
    
    # دخول عبر رابط
    code = args[1]
    logger.info(f"🔗 محاولة دخول بالكود: {code}")
    
    row = await get_user_id_by_code(code)
    if not row:
        await message.reply("❌ الرابط غير صالح أو منتهي الصلاحية")
        return
    
    owner_id = row[0]
    
    if owner_id == message.from_user.id:
        await message.reply("❌ هذا الرابط يخصك! لا يمكنك إرسال رسالة لنفسك")
        return
    
    if await is_blocked(owner_id, message.from_user.id):
        await message.reply("🚫 لا يمكنك إرسال رسائل لهذا الشخص (تم حظرك)")
        return
    
    await create_session(message.from_user.id, owner_id)
    await message.reply(f"✉️ أرسل رسالتك المجهولة الآن (بحد أقصى {MAX_MESSAGE_LENGTH} حرف)")

@app.on_message(filters.command("رابطي"))
async def handle_my_link(_, message: Message):
    user_id = message.from_user.id
    row = await get_user_code(user_id)
    
    if row:
        code = row[0]
    else:
        code = generate_code()
        await create_user_code(user_id, code)
    
    link = f"https://t.me/{BOT_USERNAME}?start={code}"
    await message.reply(f"🔗 **رابطك الشخصي:**\n\n`{link}`", disable_web_page_preview=True)

@app.on_message(filters.command("الغاء"))
async def handle_cancel_link(_, message: Message):
    user_id = message.from_user.id
    row = await get_user_code(user_id)
    
    if not row:
        await message.reply("❌ ليس لديك رابط لحذفه")
        return
    
    await delete_user_code(user_id)
    await message.reply("🗑 تم حذف رابطك بنجاح")

@app.on_message(filters.command("احصائياتي"))
async def handle_my_stats(_, message: Message):
    stats = await get_stats(message.from_user.id)
    await message.reply(
        f"📊 **إحصائياتك:**\n\n"
        f"📨 **الرسائل المستلمة:** {stats['messages_received']}\n"
        f"🔗 **الرابط:** {'✅ مفعل' if stats['has_link'] else '❌ غير مفعل'}\n"
        f"🚫 **المحظورين:** {stats['blocked_count']}"
    )

# ==========================================
# استقبال الرسائل المجهولة
# ==========================================

@app.on_message(filters.private & filters.text)
async def handle_anonymous_message(_, message: Message):
    sender_id = message.from_user.id
    
    # تجاهل الأوامر
    if message.text.startswith("/"):
        return
    
    session = await get_session(sender_id)
    if not session:
        await message.reply("⚠️ لا توجد جلسة نشطة. استخدم رابط شخص ما أولاً")
        return
    
    owner_id = session[0]
    
    # حماية السبام
    now = time.time()
    if sender_id in spam_memory:
        if now - spam_memory[sender_id] < SPAM_SECONDS:
            remaining = int(SPAM_SECONDS - (now - spam_memory[sender_id]))
            await message.reply(f"⏳ انتظر {remaining} ثانية قبل إرسال رسالة أخرى")
            return
    
    # التحقق من طول الرسالة
    if len(message.text) > MAX_MESSAGE_LENGTH:
        await message.reply(f"❌ الرسالة طويلة جداً (الحد الأقصى {MAX_MESSAGE_LENGTH} حرف)")
        return
    
    spam_memory[sender_id] = now
    
    # إرسال الرسالة
    try:
        block_button = InlineKeyboardMarkup([[
            InlineKeyboardButton("🚫 حظر المرسل", callback_data=f"block_{sender_id}")
        ]])
        
        await app.send_message(
            owner_id,
            f"📩 **رسالة مجهولة**\n\n{escape_markdown(message.text)}",
            reply_markup=block_button
        )
        
        await increment_stats(owner_id)
        await delete_session(sender_id)
        await message.reply("✅ تم إرسال رسالتك المجهولة بنجاح")
        logger.info(f"✅ تم إرسال رسالة من {sender_id} إلى {owner_id}")
        
    except Exception as e:
        logger.error(f"❌ خطأ في الإرسال: {e}")
        await message.reply("❌ حدث خطأ في إرسال الرسالة، حاول مرة أخرى")

# ==========================================
# معالجة أزرار الحظر
# ==========================================

@app.on_callback_query()
async def handle_block_callback(_, callback_query):
    data = callback_query.data
    
    if data.startswith("block_"):
        sender_id = int(data.split("_")[1])
        owner_id = callback_query.from_user.id
        
        if sender_id == owner_id:
            await callback_query.answer("❌ لا يمكنك حظر نفسك", show_alert=True)
            return
        
        await block_user(owner_id, sender_id)
        await callback_query.answer("✅ تم حظر المرسل بنجاح", show_alert=True)
        
        # إزالة الزر بعد الحظر
        await callback_query.message.edit_reply_markup(reply_markup=None)
        logger.info(f"🚫 تم حظر المستخدم {sender_id} بواسطة {owner_id}")

# ==========================================
# مهام الخلفية
# ==========================================

async def cleanup_spam_memory():
    """تنظيف ذاكرة السبام كل دقيقة"""
    while True:
        try:
            now = time.time()
            expired = [uid for uid, ts in spam_memory.items() 
                      if now - ts > SPAM_SECONDS * 2]
            for uid in expired:
                del spam_memory[uid]
        except Exception as e:
            logger.error(f"خطأ في تنظيف السبام: {e}")
        await asyncio.sleep(60)

# ==========================================
# التشغيل الرئيسي
# ==========================================

async def main():
    """تشغيل البوت"""
    logger.info("🚀 جاري تشغيل البوت...")
    
    # تهيئة قاعدة البيانات
    await init_db()
    
    # تشغيل البوت
    await app.start()
    
    # الحصول على معلومات البوت - هذا هو الجزء الذي تم إصلاحه
    bot_info = await app.get_me()
    bot_username = bot_info.username  # ✅ صحيح: نصل إلى username من bot_info
    
    logger.info(f"✅ البوت @{bot_username} يعمل بنجاح!")
    logger.info(f"🔗 رابط البوت: https://t.me/{bot_username}")
    logger.info("✨ البوت جاهز للاستخدام 24 ساعة")
    
    # تشغيل مهام الخلفية
    asyncio.create_task(cleanup_spam_memory())
    
    # إبقاء البوت يعمل
    await asyncio.Event().wait()

# ==========================================
# تشغيل البوت
# ==========================================

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 تم إيقاف البوت يدوياً")
    except Exception as e:
        logger.error(f"💥 خطأ فادح: {e}")
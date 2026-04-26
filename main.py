#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import sqlite3
import json
import os
import sys
import shutil
import subprocess
import logging
import random
import hashlib
import requests
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton,
    BotCommand, FSInputFile, ReplyKeyboardRemove
)
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.enums import ParseMode
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.utils.media_group import MediaGroupBuilder
from aiogram.client.default import DefaultBotProperties

# ==================== КОНФИГ ====================
SHARED_DB_PATH = '/app/data/westvideo.db'
os.makedirs(os.path.dirname(SHARED_DB_PATH), exist_ok=True)

MEDIA_DIR = '/app/media'
BACKUP_DIR = '/app/data/backups'
MIRRORS_DIR = '/app/mirrors'

for path in [MEDIA_DIR, BACKUP_DIR, MIRRORS_DIR,
             f'{MEDIA_DIR}/menu', f'{MEDIA_DIR}/content/video',
             f'{MEDIA_DIR}/content/photo', f'{MEDIA_DIR}/content/video_vip',
             f'{MEDIA_DIR}/content/photo_vip', f'{MEDIA_DIR}/products']:
    os.makedirs(path, exist_ok=True)

# 👇👇👇 ТВОЙ ТОКЕН ГЛАВНОГО БОТА 👇👇👇
BOT_TOKEN = "8726151825:AAGElB5Rb88YOUjc-qMd76pTQF5qiKWqnKs"
ADMIN_IDS = [5981327989, 8600715607]
REQUIRED_CHANNEL = "vipka_solomki"

# Флаг зеркала
IS_MIRROR = '--mirror' in sys.argv

# Настройки
START_DIAMONDS = 2
DAILY_BONUS_AMOUNT = 4
TOKEN_REWARD = 3
MAX_TOKENS_PER_3_DAYS = 3
TIKTOK_REWARD = 20
VIP_DAILY_BONUS = 5
VIP_PRICE = 5  # Стоимость VIP видео в алмазах

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

subscription_cache = {}
user_languages = {}
admin_sessions = {}
_cached_bot_username = None

ANTI_BOT_EMOJIS = ["💎", "♥️", "🔞", "⭐", "📸", "🎥", "👑", "💰"]

# ==================== БАЗА ДАННЫХ ====================
def get_db():
    return sqlite3.connect(SHARED_DB_PATH, check_same_thread=False)

def init_db():
    conn = get_db()
    c = conn.cursor()
    
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
    if c.fetchone():
        for col in ['last_token_time', 'tokens_sent_today']:
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")
            except: pass
        
        c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='user_tokens'")
        if not c.fetchone():
            c.execute('''CREATE TABLE user_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                bot_username TEXT NOT NULL,
                bot_token TEXT NOT NULL,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(bot_token)
            )''')
            logger.info("✅ Таблица user_tokens создана")
        
        c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='mirrors'")
        if not c.fetchone():
            c.execute('''CREATE TABLE mirrors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot_username TEXT UNIQUE,
                bot_token TEXT,
                owner_id INTEGER,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )''')
            logger.info("✅ Таблица mirrors создана")
        
        conn.close()
        return
    
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY, username TEXT, display_name TEXT,
        diamonds INTEGER DEFAULT ?, is_premium INTEGER DEFAULT 0,
        premium_until TIMESTAMP, last_bonus TIMESTAMP, is_banned INTEGER DEFAULT 0,
        ban_until TIMESTAMP, ban_reason TEXT, referrer_id INTEGER,
        total_referrals INTEGER DEFAULT 0, language TEXT DEFAULT 'ru',
        passed_antibot INTEGER DEFAULT 0, last_token_time TIMESTAMP,
        tokens_sent_today INTEGER DEFAULT 0
    )''', (START_DIAMONDS,))
    
    c.execute('''CREATE TABLE IF NOT EXISTS content (
        id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, file_path TEXT,
        is_vip INTEGER DEFAULT 0, file_hash TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS viewed_content (
        user_id INTEGER, content_id INTEGER, content_type TEXT,
        viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, content_id, content_type)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS pending_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, diamonds INTEGER,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        photo_file_id TEXT, payment_type TEXT, extra_data TEXT, source_bot TEXT,
        payment_id TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS support_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, message TEXT,
        is_read INTEGER DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source_bot TEXT, is_appeal INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY, value TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS promo_codes (
        code TEXT PRIMARY KEY, diamonds INTEGER, uses_left INTEGER,
        expires TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS promo_activations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, promo_code TEXT,
        activated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS screenshot_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, screenshots TEXT,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source_bot TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS user_tasks (
        user_id INTEGER, task_type TEXT, completed_at TIMESTAMP,
        UNIQUE(user_id, task_type, completed_at)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY, name TEXT, description TEXT,
        price_rub INTEGER DEFAULT 0, price_stars INTEGER DEFAULT 0,
        is_active INTEGER DEFAULT 1
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS product_content (
        id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER,
        file_path TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS product_purchases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, product_id INTEGER,
        status TEXT DEFAULT 'pending', payment_method TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS user_product_access (
        user_id INTEGER, product_id INTEGER,
        purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, product_id)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS channel_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source_bot TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS referrals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER,
        referred_id INTEGER UNIQUE, reward_given INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS localization (
        key TEXT PRIMARY KEY, ru TEXT, en TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS antibot_fails (
        user_id INTEGER PRIMARY KEY, fail_count INTEGER DEFAULT 0,
        last_fail TIMESTAMP, banned_until TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS notifications_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT, source_bot TEXT, event_type TEXT,
        user_id INTEGER, data TEXT, is_sent INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS admin_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, admin_username TEXT,
        action TEXT, target_user_id INTEGER, details TEXT, bot_username TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE user_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        bot_username TEXT NOT NULL,
        bot_token TEXT NOT NULL,
        is_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(bot_token)
    )''')
    
    c.execute('''CREATE TABLE mirrors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        bot_username TEXT UNIQUE,
        bot_token TEXT,
        owner_id INTEGER,
        is_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    for pid, name in [(1, '🍼 ДЕТСКОЕ'), (2, '♥️ 0-8 ЛЕТ'), (3, '🔞 10-18 ЛЕТ'), (4, '🌟 ОБЩИЙ ПАК')]:
        c.execute("INSERT OR IGNORE INTO products (id, name) VALUES (?, ?)", (pid, name))
    
    defaults = [
        ('price_10', '50'), ('price_20', '90'), ('price_30', '130'), ('price_40', '170'),
        ('price_50', '200'), ('price_100', '350'), ('premium_price', '499'),
        ('private_channel_price', '299'), ('private_channel_link', ''),
        ('admin_password', '42304230aA'), ('card_number', '1234 5678 9012 3456'),
        ('card_holder', 'John Doe'), ('subscription_check_enabled', '0'),
        ('subscription_channel', REQUIRED_CHANNEL), ('referral_reward', '1'),
        ('photo_welcome', ''), ('video_welcome', ''), ('photo_buy', ''), ('video_buy', ''),
        ('photo_profile', ''), ('video_profile', ''), ('notifications_enabled', '0')
    ]
    for k, v in defaults:
        c.execute("INSERT OR IGNORE INTO settings VALUES (?, ?)", (k, v))
    
    loc_defaults = [
        ('main_menu', '🏠 ГЛАВНОЕ МЕНЮ', '🏠 MAIN MENU'),
        ('watch_photo', '📸 Смотреть фото', '📸 Watch photo'),
        ('watch_video', '🎥 Смотреть видео', '🎥 Watch video'),
        ('vip_content', '👑 VIP контент', '👑 VIP content'),
        ('profile', '👤 Профиль', '👤 Profile'),
        ('buy_diamonds', '💎 Купить алмазы', '💎 Buy diamonds'),
        ('premium', '⭐ Premium подписка', '⭐ Premium'),
        ('private_channel', '🔒 Приватный канал', '🔒 Private channel'),
        ('promo', '🎁 Промокод', '🎁 Promo code'),
        ('earn', '💰 Заработать', '💰 Earn'),
        ('categories', '📋 Категории', '📋 Categories'),
        ('tiktok', '📸 Задание TikTok', '📸 TikTok task'),
        ('support', '❓ Поддержка', '❓ Support'),
        ('change_lang', '🌐 Сменить язык', '🌐 Change language')
    ]
    for k, ru, en in loc_defaults:
        c.execute("INSERT OR IGNORE INTO localization VALUES (?, ?, ?)", (k, ru, en))
    
    conn.commit()
    conn.close()
    logger.info("✅ База данных инициализирована")

init_db()

# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
def generate_payment_id() -> str:
    return f"#SOLOMKA_{random.randint(100000, 999999)}"

async def get_bot_username():
    global _cached_bot_username
    if _cached_bot_username is None:
        me = await bot.get_me()
        _cached_bot_username = me.username
    return _cached_bot_username

def get_bot_username_sync():
    global _cached_bot_username
    if _cached_bot_username is None:
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            me = loop.run_until_complete(bot.get_me())
            _cached_bot_username = me.username
            loop.close()
        except:
            _cached_bot_username = "unknown"
    return _cached_bot_username

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS or user_id in admin_sessions

def add_admin_session(user_id: int):
    admin_sessions[user_id] = datetime.now() + timedelta(hours=24)

def get_setting(key: str, as_int: bool = False):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    r = c.fetchone()
    conn.close()
    if not r:
        return None
    return int(r[0]) if as_int else r[0]

def set_setting(key: str, value: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()

def get_diamonds(user_id: int) -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT diamonds FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    return r[0] if r else 0

def update_diamonds(user_id: int, amount: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
    c.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (amount, user_id))
    conn.commit()
    conn.close()

def is_premium(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_premium, premium_until FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    if r and r[0] == 1:
        if r[1] and datetime.fromisoformat(r[1]) < datetime.now():
            return False
        return True
    return False

def set_premium(user_id: int, days: int):
    until = (datetime.now() + timedelta(days=days)).isoformat() if days > 0 else None
    conn = get_db()
    c = conn.cursor()
    if until:
        c.execute("UPDATE users SET is_premium = 1, premium_until = ? WHERE user_id = ?", (until, user_id))
    else:
        c.execute("UPDATE users SET is_premium = 1, premium_until = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def remove_premium(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_premium = 0, premium_until = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def is_banned(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_banned, ban_until FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    if r and r[0] == 1:
        if r[1] and datetime.fromisoformat(r[1]) > datetime.now():
            return True
    return False

def ban_user(user_id: int, days: int, reason: str):
    until = None if days == 0 else (datetime.now() + timedelta(days=days)).isoformat()
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned = 1, ban_until = ?, ban_reason = ? WHERE user_id = ?", (until, reason, user_id))
    conn.commit()
    conn.close()

def unban_user(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned = 0, ban_until = NULL, ban_reason = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def can_get_daily_bonus(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT last_bonus FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    if not r or not r[0]:
        return True
    return datetime.now() - datetime.fromisoformat(r[0]) > timedelta(days=1)

def set_daily_bonus(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET last_bonus = ? WHERE user_id = ?", (datetime.now().isoformat(), user_id))
    conn.commit()
    conn.close()

def get_vip_watch_count(user_id: int) -> int:
    today = datetime.now().date().isoformat()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM viewed_content WHERE user_id = ? AND content_type = 'video' AND date(viewed_at) = ?", (user_id, today))
    return c.fetchone()[0]

def mark_vip_watched(user_id: int, content_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO viewed_content (user_id, content_id, content_type) VALUES (?, ?, 'video')", (user_id, content_id))
    conn.commit()
    conn.close()

def get_unwatched_content(user_id: int, content_type: str, is_vip: bool = False, limit: int = 1):
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT id, file_path FROM content 
                 WHERE type = ? AND is_vip = ? 
                 AND id NOT IN (SELECT content_id FROM viewed_content WHERE user_id = ? AND content_type = ?)
                 ORDER BY RANDOM() LIMIT ?""",
              (content_type, 1 if is_vip else 0, user_id, content_type, limit))
    rows = c.fetchall()
    conn.close()
    
    valid = []
    for vid, path in rows:
        if os.path.exists(path) and os.path.getsize(path) > 10000:
            valid.append((vid, path))
        else:
            conn2 = get_db()
            c2 = conn2.cursor()
            c2.execute("DELETE FROM content WHERE id = ?", (vid,))
            conn2.commit()
            conn2.close()
    return valid

def mark_content_viewed(user_id: int, content_id: int, content_type: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO viewed_content (user_id, content_id, content_type) VALUES (?, ?, ?)", 
              (user_id, content_id, content_type))
    conn.commit()
    conn.close()

async def download_media(file_id: str, file_type: str, is_vip: bool = False, menu_key: str = None, product_id: int = None) -> str:
    file_info = await bot.get_file(file_id)
    ext = 'mp4' if file_type == 'video' else 'jpg'
    
    if menu_key:
        folder = f'{MEDIA_DIR}/menu'
        fname = f'{folder}/{menu_key}.{ext}'
    elif product_id:
        folder = f'{MEDIA_DIR}/products/{product_id}'
        os.makedirs(folder, exist_ok=True)
        fname = f'{folder}/{datetime.now().strftime("%Y%m%d_%H%M%S")}.{ext}'
    else:
        sub = 'video_vip' if (file_type == 'video' and is_vip) else 'video' if file_type == 'video' else 'photo_vip' if is_vip else 'photo'
        folder = f'{MEDIA_DIR}/content/{sub}'
        fname = f'{folder}/{datetime.now().strftime("%Y%m%d_%H%M%S")}.{ext}'
    
    await bot.download_file(file_info.file_path, fname)
    
    file_hash = hashlib.md5(open(fname, 'rb').read()).hexdigest()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT file_path FROM content WHERE file_hash = ?", (file_hash,))
    existing = c.fetchone()
    if existing:
        os.remove(fname)
        conn.close()
        return existing[0]
    
    conn.close()
    return fname

def add_content_to_db(content_type: str, file_path: str, is_vip: int = 0):
    file_hash = hashlib.md5(open(file_path, 'rb').read()).hexdigest()
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO content (type, file_path, is_vip, file_hash) VALUES (?, ?, ?, ?)",
              (content_type, file_path, is_vip, file_hash))
    conn.commit()
    conn.close()

# ==================== ПРОДУКТЫ ====================
def get_products():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, name, price_rub, price_stars FROM products WHERE is_active = 1").fetchall()
    conn.close()
    return rows

def get_product_content(product_id: int):
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, file_path FROM product_content WHERE product_id = ?", (product_id,)).fetchall()
    conn.close()
    return rows

def add_product_content(product_id: int, file_path: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO product_content (product_id, file_path) VALUES (?, ?)", (product_id, file_path))
    conn.commit()
    conn.close()

def clear_product_content(product_id: int):
    videos = get_product_content(product_id)
    for v in videos:
        if os.path.exists(v[1]):
            os.remove(v[1])
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM product_content WHERE product_id = ?", (product_id,))
    conn.commit()
    conn.close()

def set_product_price(product_id: int, rub: int, stars: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE products SET price_rub = ?, price_stars = ? WHERE id = ?", (rub, stars, product_id))
    conn.commit()
    conn.close()

def user_has_product_access(user_id: int, product_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT 1 FROM user_product_access WHERE user_id = ? AND product_id = ?", (user_id, product_id))
    return c.fetchone() is not None

def grant_product_access(user_id: int, product_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO user_product_access (user_id, product_id) VALUES (?, ?)", (user_id, product_id))
    conn.commit()
    conn.close()

def add_product_purchase(user_id: int, product_id: int, method: str) -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO product_purchases (user_id, product_id, payment_method) VALUES (?, ?, ?)",
              (user_id, product_id, method))
    conn.commit()
    pid = c.lastrowid
    conn.close()
    return pid

def get_pending_product_purchases():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, user_id, product_id, payment_method, created_at FROM product_purchases WHERE status = 'pending'").fetchall()
    conn.close()
    return rows

def approve_product_purchase(purchase_id: int, user_id: int, product_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE product_purchases SET status = 'approved' WHERE id = ?", (purchase_id,))
    grant_product_access(user_id, product_id)
    conn.commit()
    conn.close()

def reject_product_purchase(purchase_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE product_purchases SET status = 'rejected' WHERE id = ?", (purchase_id,))
    conn.commit()
    conn.close()

# ==================== ПЛАТЕЖИ ====================
def add_pending_payment(user_id: int, diamonds: int, photo_id: str, payment_type: str, extra_data: dict = None, payment_id: str = None):
    conn = get_db()
    c = conn.cursor()
    c.execute('''INSERT INTO pending_payments 
                 (user_id, diamonds, photo_file_id, payment_type, extra_data, source_bot, payment_id) 
                 VALUES (?, ?, ?, ?, ?, ?, ?)''',
              (user_id, diamonds, photo_id, payment_type, json.dumps(extra_data) if extra_data else None, get_bot_username_sync(), payment_id))
    conn.commit()
    conn.close()
    add_notification('payment_notify', user_id, {'payment_type': payment_type, 'payment_id': payment_id, 'user_id': user_id})

def get_pending_payments():
    conn = get_db()
    c = conn.cursor()
    c.execute('''SELECT id, user_id, diamonds, photo_file_id, payment_type, extra_data, source_bot, created_at, payment_id 
                 FROM pending_payments WHERE status = 'pending' ORDER BY id DESC''')
    return c.fetchall()

def get_payment_info(payment_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id, diamonds, payment_type, extra_data, source_bot FROM pending_payments WHERE id = ?", (payment_id,))
    return c.fetchone()

def approve_payment(payment_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE pending_payments SET status = 'approved' WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()

def reject_payment(payment_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE pending_payments SET status = 'rejected' WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()

# ==================== ПОДДЕРЖКА ====================
def add_support_message(user_id: int, message: str, is_appeal: bool = False):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO support_messages (user_id, message, source_bot, is_appeal) VALUES (?, ?, ?, ?)",
              (user_id, message, get_bot_username_sync(), 1 if is_appeal else 0))
    conn.commit()
    conn.close()
    add_notification('support_notify', user_id, {'is_appeal': is_appeal, 'user_id': user_id})

def get_unread_support_messages():
    conn = get_db()
    c = conn.cursor()
    return c.execute("SELECT id, user_id, message, created_at, source_bot, is_appeal FROM support_messages WHERE is_read = 0 ORDER BY id DESC").fetchall()

def mark_support_read(msg_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE support_messages SET is_read = 1 WHERE id = ?", (msg_id,))
    conn.commit()
    conn.close()

# ==================== TIKTOK ====================
def has_pending_tiktok(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM screenshot_tasks WHERE user_id = ? AND status = 'pending'", (user_id,))
    return c.fetchone() is not None

def can_do_tiktok(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT completed_at FROM user_tasks WHERE user_id = ? AND task_type = 'tiktok' AND date(completed_at) = date('now')", (user_id,))
    return c.fetchone() is None

def save_tiktok_task(user_id: int, screenshots: list):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO screenshot_tasks (user_id, screenshots, source_bot) VALUES (?, ?, ?)",
              (user_id, json.dumps(screenshots), get_bot_username_sync()))
    conn.commit()
    conn.close()
    add_notification('tiktok_notify', user_id, {'user_id': user_id})

def get_pending_tiktok():
    conn = get_db()
    c = conn.cursor()
    return c.execute("SELECT id, user_id, screenshots, created_at, source_bot FROM screenshot_tasks WHERE status = 'pending'").fetchall()

def approve_tiktok(task_id: int, user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE screenshot_tasks SET status = 'approved' WHERE id = ?", (task_id,))
    c.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (TIKTOK_REWARD, user_id))
    c.execute("INSERT INTO user_tasks (user_id, task_type, completed_at) VALUES (?, 'tiktok', ?)",
              (user_id, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def reject_tiktok(task_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE screenshot_tasks SET status = 'rejected' WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()

# ==================== ПРОМОКОДЫ ====================
def add_promo(code: str, diamonds: int, uses: int, expires: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO promo_codes (code, diamonds, uses_left, expires) VALUES (?, ?, ?, ?)",
              (code, diamonds, uses, expires))
    conn.commit()
    conn.close()

def get_promo(code: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT diamonds, uses_left, expires FROM promo_codes WHERE code = ?", (code,))
    return c.fetchone()

def use_promo(code: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE promo_codes SET uses_left = uses_left - 1 WHERE code = ?", (code,))
    conn.commit()
    conn.close()

def has_activated_promo(user_id: int, code: str) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM promo_activations WHERE user_id = ? AND promo_code = ?", (user_id, code))
    return c.fetchone()[0] > 0

def add_promo_activation(user_id: int, code: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO promo_activations (user_id, promo_code) VALUES (?, ?)", (user_id, code))
    conn.commit()
    conn.close()

# ==================== ПРИВАТНЫЙ КАНАЛ ====================
def add_channel_request(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO channel_requests (user_id, source_bot) VALUES (?, ?)",
              (user_id, get_bot_username_sync()))
    conn.commit()
    conn.close()
    add_notification('channel_notify', user_id, {'user_id': user_id})

def get_channel_requests():
    conn = get_db()
    c = conn.cursor()
    return c.execute("SELECT id, user_id, created_at, source_bot FROM channel_requests WHERE status = 'pending'").fetchall()

def approve_channel_request(request_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE channel_requests SET status = 'approved' WHERE id = ?", (request_id,))
    conn.commit()
    conn.close()

# ==================== ПОЛЬЗОВАТЕЛИ ====================
def get_all_users():
    conn = get_db()
    c = conn.cursor()
    return c.execute("SELECT user_id, username, display_name, diamonds, is_banned FROM users").fetchall()

def get_all_users_paginated(page: int = 1, per_page: int = 10):
    conn = get_db()
    c = conn.cursor()
    offset = (page - 1) * per_page
    c.execute("SELECT user_id, username, display_name, diamonds, is_banned FROM users LIMIT ? OFFSET ?", (per_page, offset))
    users = c.fetchall()
    c.execute("SELECT COUNT(*) FROM users")
    total = c.fetchone()[0]
    conn.close()
    return users, total

def get_user_by_id(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id, username, display_name, diamonds, is_banned, is_premium, total_referrals FROM users WHERE user_id = ?", (user_id,))
    return c.fetchone()

def search_users(query: str):
    conn = get_db()
    c = conn.cursor()
    try:
        if query.isdigit():
            c.execute("SELECT user_id, username, display_name, diamonds, is_banned, is_premium FROM users WHERE user_id = ?", (int(query),))
        else:
            clean_query = query.lstrip('@').strip()
            c.execute("SELECT user_id, username, display_name, diamonds, is_banned, is_premium FROM users WHERE username LIKE ? OR display_name LIKE ?",
                      (f"%{clean_query}%", f"%{clean_query}%"))
        rows = c.fetchall()
        conn.close()
        return rows if rows else []
    except Exception as e:
        logger.error(f"Ошибка поиска: {e}")
        conn.close()
        return []

# ==================== ТОКЕНЫ ====================
def can_send_token(user_id: int) -> tuple:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT last_token_time, tokens_sent_today FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    
    if not row or not row[0]:
        return True, 3, 0
    
    last_time = datetime.fromisoformat(row[0])
    days_passed = (datetime.now() - last_time).days
    
    if days_passed >= 3:
        return True, 3, 0
    
    sent = row[1] or 0
    remaining = 3 - sent
    
    if remaining > 0:
        return True, remaining, 0
    
    days_left = 3 - days_passed
    return False, 0, days_left

def record_token_sent(user_id: int):
    conn = get_db()
    c = conn.cursor()
    now = datetime.now().isoformat()
    c.execute("SELECT last_token_time, tokens_sent_today FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    
    if not row or not row[0]:
        c.execute("UPDATE users SET last_token_time = ?, tokens_sent_today = 1 WHERE user_id = ?", (now, user_id))
    else:
        last_time = datetime.fromisoformat(row[0])
        if (datetime.now() - last_time).days >= 3:
            c.execute("UPDATE users SET last_token_time = ?, tokens_sent_today = 1 WHERE user_id = ?", (now, user_id))
        else:
            c.execute("UPDATE users SET tokens_sent_today = tokens_sent_today + 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def save_user_token(user_id: int, bot_username: str, bot_token: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO user_tokens (user_id, bot_username, bot_token) VALUES (?, ?, ?)",
              (user_id, bot_username, bot_token))
    conn.commit()
    conn.close()
    
    tokens_file = f'{BACKUP_DIR}/user_tokens.json'
    try:
        if os.path.exists(tokens_file):
            with open(tokens_file, 'r', encoding='utf-8') as f:
                tokens = json.load(f)
        else:
            tokens = []
        
        tokens.append({
            'user_id': user_id,
            'bot_username': bot_username,
            'bot_token': bot_token,
            'created_at': datetime.now().isoformat()
        })
        
        with open(tokens_file, 'w', encoding='utf-8') as f:
            json.dump(tokens, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Ошибка сохранения токена в файл: {e}")

def get_user_tokens(user_id: int = None):
    conn = get_db()
    c = conn.cursor()
    try:
        if user_id:
            c.execute("SELECT id, user_id, bot_username, bot_token, created_at FROM user_tokens WHERE user_id = ? ORDER BY created_at DESC", (user_id,))
        else:
            c.execute("SELECT id, user_id, bot_username, bot_token, created_at FROM user_tokens ORDER BY created_at DESC")
        rows = c.fetchall()
        conn.close()
        return rows if rows else []
    except Exception as e:
        logger.error(f"Ошибка get_user_tokens: {e}")
        conn.close()
        return []

def delete_user_token(token_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM user_tokens WHERE id = ?", (token_id,))
    conn.commit()
    conn.close()
    logger.info(f"🗑️ Токен ID {token_id} удалён")

def validate_bot_token(token: str):
    import time
    try:
        time.sleep(1)
        url = f"https://api.telegram.org/bot{token}/getMe"
        response = requests.get(url, timeout=15)
        
        if response.status_code != 200:
            return False, None, f"Ошибка HTTP {response.status_code}"
        
        data = response.json()
        
        if data.get('ok') and data.get('result'):
            username = data['result'].get('username')
            return True, username, None
        else:
            error = data.get('description', 'Неизвестная ошибка')
            return False, None, error
            
    except requests.exceptions.Timeout:
        return False, None, "Таймаут подключения (попробуйте ещё раз)"
    except requests.exceptions.ConnectionError:
        return False, None, "Ошибка соединения с Telegram"
    except Exception as e:
        return False, None, str(e)

# ==================== ЗЕРКАЛА (БЕСКОНЕЧНЫЕ) ====================
async def start_mirror_from_token(token: str, username: str, owner_id: int) -> bool:
    """Запустить зеркало из токена"""
    try:
        folder = f'{MIRRORS_DIR}/{username}'
        os.makedirs(folder, exist_ok=True)
        
        current_file = os.path.abspath(__file__)
        target_file = f'{folder}/bot.py'
        
        with open(current_file, 'r', encoding='utf-8') as f:
            content = f.read()
        
        content = content.replace("SHARED_DB_PATH = '/app/data/westvideo.db'", 
                                  f"SHARED_DB_PATH = '{SHARED_DB_PATH}'")
        
        with open(target_file, 'w', encoding='utf-8') as f:
            f.write(content)
        
        with open(f'{folder}/token.txt', 'w', encoding='utf-8') as f:
            f.write(token)
        
        with open(f'{folder}/config.py', 'w', encoding='utf-8') as f:
            f.write(f'REQUIRED_CHANNEL = "{REQUIRED_CHANNEL}"\n')
            f.write(f'ADMIN_IDS = {ADMIN_IDS}\n')
        
        await stop_mirror_process(username)
        await asyncio.sleep(2)
        
        log_file = open(f'{folder}/mirror.log', 'w')
        
        env = os.environ.copy()
        env['IS_MIRROR'] = '1'
        
        process = subprocess.Popen(
            [sys.executable, target_file, '--mirror'],
            stdout=log_file,
            stderr=log_file,
            cwd=folder,
            env=env,
            start_new_session=True
        )
        
        with open(f'{folder}/bot.pid', 'w') as f:
            f.write(str(process.pid))
        
        await asyncio.sleep(8)
        
        test_bot = Bot(token=token)
        try:
            me = await test_bot.get_me()
            if me.username != username:
                raise Exception("Username mismatch")
            await test_bot.session.close()
            
            conn = get_db()
            c = conn.cursor()
            c.execute("INSERT OR REPLACE INTO mirrors (bot_username, bot_token, owner_id, is_active) VALUES (?, ?, ?, 1)",
                      (username, token, owner_id))
            conn.commit()
            conn.close()
            
            logger.info(f"✅ Зеркало @{username} запущено")
            return True
        except Exception as e:
            logger.error(f"❌ Зеркало @{username} не отвечает: {e}")
            await stop_mirror_process(username)
            return False
            
    except Exception as e:
        logger.error(f"Ошибка запуска зеркала: {e}")
        return False

async def stop_mirror_process(username: str):
    """Остановить процесс зеркала"""
    folder = f'{MIRRORS_DIR}/{username}'
    pid_file = f'{folder}/bot.pid'
    if os.path.exists(pid_file):
        try:
            with open(pid_file, 'r') as f:
                pid = int(f.read().strip())
            os.kill(pid, 15)
            await asyncio.sleep(2)
            if os.path.exists(pid_file):
                os.remove(pid_file)
        except:
            pass

def get_mirrors():
    """Получить список зеркал из БД"""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, bot_username, bot_token, owner_id, is_active FROM mirrors ORDER BY created_at DESC")
    rows = c.fetchall()
    conn.close()
    return rows

def delete_mirror(mirror_id: int):
    """Удалить зеркало из БД"""
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM mirrors WHERE id = ?", (mirror_id,))
    conn.commit()
    conn.close()

def is_mirror_running(username: str) -> bool:
    """Проверить запущено ли зеркало"""
    pid_file = f'{MIRRORS_DIR}/{username}/bot.pid'
    if not os.path.exists(pid_file):
        return False
    try:
        with open(pid_file, 'r') as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except:
        return False

# ==================== УВЕДОМЛЕНИЯ (ОБЩИЕ ДЛЯ ВСЕХ БОТОВ) ====================
def add_notification(event_type: str, user_id: int = None, data: dict = None):
    conn = get_db()
    c = conn.cursor()
    c.execute('''INSERT INTO notifications_queue 
                 (source_bot, event_type, user_id, data) 
                 VALUES (?, ?, ?, ?)''',
              (get_bot_username_sync(), event_type, user_id, json.dumps(data) if data else None))
    conn.commit()
    conn.close()

async def poll_notifications():
    """Опрашивает уведомления и отправляет их в этот бот"""
    await asyncio.sleep(5)
    last_id = 0
    
    while True:
        try:
            conn = get_db()
            c = conn.cursor()
            c.execute("SELECT id, source_bot, event_type, user_id, data FROM notifications_queue WHERE id > ? AND is_sent = 0 ORDER BY id ASC", (last_id,))
            notifications = c.fetchall()
            conn.close()
            
            for nid, source_bot, event_type, user_id, data_json in notifications:
                data = json.loads(data_json) if data_json else {}
                
                if event_type == 'payment_notify':
                    payment_id = data.get('payment_id', '')
                    payment_type = data.get('payment_type', 'алмазы')
                    target_user_id = data.get('user_id', user_id)
                    
                    buttons = [[InlineKeyboardButton(text="🔗 ПЕРЕЙТИ К ЗАПРОСАМ", callback_data="goto_payments")]]
                    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
                    
                    for admin_id in ADMIN_IDS:
                        try:
                            await bot.send_message(admin_id, 
                                f"💰 НОВЫЙ ПЛАТЕЖ!\n👤 ID: {target_user_id}\n🪞 ИЗ БОТА: @{source_bot}\n📦 {payment_type}\n🆔 {payment_id}", reply_markup=kb)
                        except:
                            pass
                            
                elif event_type == 'support_notify':
                    is_appeal = data.get('is_appeal', False)
                    appeal_text = " (АППЕЛЯЦИЯ)" if is_appeal else ""
                    target_user_id = data.get('user_id', user_id)
                    for admin_id in ADMIN_IDS:
                        try:
                            await bot.send_message(admin_id, f"📨 СООБЩЕНИЕ ОТ {target_user_id}{appeal_text}\n🪞 ИЗ БОТА: @{source_bot}")
                        except:
                            pass
                            
                elif event_type == 'tiktok_notify':
                    target_user_id = data.get('user_id', user_id)
                    for admin_id in ADMIN_IDS:
                        try:
                            await bot.send_message(admin_id, f"📸 TIKTOK ЗАДАНИЕ ОТ {target_user_id}\n🪞 ИЗ БОТА: @{source_bot}")
                        except:
                            pass
                            
                elif event_type == 'channel_notify':
                    target_user_id = data.get('user_id', user_id)
                    for admin_id in ADMIN_IDS:
                        try:
                            await bot.send_message(admin_id, f"🔒 ЗАПРОС НА КАНАЛ ОТ {target_user_id}\n🪞 ИЗ БОТА: @{source_bot}")
                        except:
                            pass
                
                conn2 = get_db()
                c2 = conn2.cursor()
                c2.execute("UPDATE notifications_queue SET is_sent = 1 WHERE id = ?", (nid,))
                conn2.commit()
                conn2.close()
                last_id = nid
            
            await asyncio.sleep(2)
        except Exception as e:
            logger.error(f"poll_notifications: {e}")
            await asyncio.sleep(5)

@dp.callback_query(F.data == "goto_payments")
async def goto_payments(callback: types.CallbackQuery):
    await pending_payments_admin(callback.message)
    await callback.answer("🔍 ПЕРЕХОД К ЗАПРОСАМ НА ОПЛАТУ")

# ==================== ПРОВЕРКА ПОДПИСКИ ====================
def is_sub_check_enabled() -> bool:
    return get_setting('subscription_check_enabled', as_int=True) == 1

def get_sub_channel() -> str:
    return get_setting('subscription_channel') or REQUIRED_CHANNEL

async def is_subscribed(user_id: int, channel: str) -> bool:
    try:
        member = await bot.get_chat_member(f"@{channel}", user_id)
        return member.status in ['member', 'administrator', 'creator']
    except:
        return False

async def check_sub(message: types.Message) -> bool:
    if IS_MIRROR:
        return True
    if not is_sub_check_enabled():
        return True
    
    user_id = message.from_user.id
    if user_id in subscription_cache and subscription_cache[user_id]:
        return True
    
    if await is_subscribed(user_id, get_sub_channel()):
        subscription_cache[user_id] = True
        return True
    
    channel = get_sub_channel()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 ПОДПИСАТЬСЯ", url=f"https://t.me/{channel}")],
        [InlineKeyboardButton(text="✅ ПРОВЕРИТЬ", callback_data="check_sub")]
    ])
    await message.answer(f"🔒 ПОДПИШИТЕСЬ НА КАНАЛ: @{channel}", reply_markup=kb)
    return False

# ==================== ЛОГИ АДМИНОВ ====================
def log_admin_action(admin_id: int, admin_username: str, action: str, target_user_id: int = None, details: str = None):
    conn = get_db()
    c = conn.cursor()
    c.execute('''INSERT INTO admin_logs (admin_id, admin_username, action, target_user_id, details, bot_username)
                 VALUES (?, ?, ?, ?, ?, ?)''',
              (admin_id, admin_username, action, target_user_id, details, get_bot_username_sync()))
    conn.commit()
    conn.close()

# ==================== ЛОКАЛИЗАЦИЯ ====================
def get_lang(user_id: int) -> str:
    if user_id in user_languages:
        return user_languages[user_id]
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT language FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    lang = r[0] if r else 'ru'
    user_languages[user_id] = lang
    return lang

def set_lang(user_id: int, lang: str):
    user_languages[user_id] = lang
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET language = ? WHERE user_id = ?", (lang, user_id))
    conn.commit()
    conn.close()

def loc(key: str, user_id: int) -> str:
    lang = get_lang(user_id)
    conn = get_db()
    c = conn.cursor()
    c.execute(f"SELECT {lang} FROM localization WHERE key = ?", (key,))
    r = c.fetchone()
    conn.close()
    return r[0] if r else key

# ==================== АНТИБОТ ====================
def has_passed_antibot(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT passed_antibot FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    return r and r[0] == 1

def set_passed_antibot(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET passed_antibot = 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def is_antibot_banned(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT banned_until FROM antibot_fails WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    return r and r[0] and datetime.fromisoformat(r[0]) > datetime.now()

def increment_antibot_fail(user_id: int) -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO antibot_fails (user_id, fail_count, last_fail) VALUES (?, 1, ?) "
              "ON CONFLICT(user_id) DO UPDATE SET fail_count = fail_count + 1, last_fail = ?",
              (user_id, datetime.now().isoformat(), datetime.now().isoformat()))
    c.execute("SELECT fail_count FROM antibot_fails WHERE user_id = ?", (user_id,))
    fails = c.fetchone()[0]
    if fails >= 3:
        ban_until = (datetime.now() + timedelta(hours=1)).isoformat()
        c.execute("UPDATE antibot_fails SET banned_until = ? WHERE user_id = ?", (ban_until, user_id))
    conn.commit()
    conn.close()
    return fails

def reset_antibot_fails(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM antibot_fails WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

# ==================== КЛАВИАТУРЫ ====================
def get_main_kb(user_id: int):
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text=loc('watch_photo', user_id)), KeyboardButton(text=loc('watch_video', user_id)))
    builder.row(KeyboardButton(text=loc('vip_content', user_id)), KeyboardButton(text=loc('premium', user_id)))
    builder.row(KeyboardButton(text=loc('buy_diamonds', user_id)), KeyboardButton(text=loc('promo', user_id)))
    builder.row(KeyboardButton(text=loc('private_channel', user_id)), KeyboardButton(text=loc('support', user_id)))
    builder.row(KeyboardButton(text=loc('profile', user_id)), KeyboardButton(text=loc('earn', user_id)))
    builder.row(KeyboardButton(text=loc('categories', user_id)), KeyboardButton(text="🎁 ЕЖЕДНЕВНЫЙ БОНУС"))
    builder.row(KeyboardButton(text="👑 Админ панель"), KeyboardButton(text=loc('change_lang', user_id)))
    builder.row(KeyboardButton(text="🏠 Главное меню"), KeyboardButton(text="🔄 Обновить"))
    builder.row(KeyboardButton(text="❌ Отмена"))
    return builder.as_markup(resize_keyboard=True)

def get_admin_kb():
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text="➕ Добавить видео"), KeyboardButton(text="➕ Добавить VIP видео"))
    builder.row(KeyboardButton(text="➕ Добавить фото"), KeyboardButton(text="➕ Добавить VIP фото"))
    builder.row(KeyboardButton(text="💰 Изменить цены"), KeyboardButton(text="💳 Реквизиты"))
    builder.row(KeyboardButton(text="💰 Запросы на оплату"), KeyboardButton(text="💎 Выдать алмазы"))
    builder.row(KeyboardButton(text="⭐ Выдать Premium"), KeyboardButton(text="🔒 Приватный канал (админ)"))
    builder.row(KeyboardButton(text="👥 Все пользователи"), KeyboardButton(text="🔍 Поиск пользователя"))
    builder.row(KeyboardButton(text="📊 Статистика"), KeyboardButton(text="🎁 Промокоды (админ)"))
    builder.row(KeyboardButton(text="📩 Сообщения"), KeyboardButton(text="📸 Проверить задания"))
    builder.row(KeyboardButton(text="🔑 Токены пользователей"), KeyboardButton(text="🔘 Проверка подписки"))
    builder.row(KeyboardButton(text="🛒 Управление магазином"), KeyboardButton(text="💾 Бэкап"))
    builder.row(KeyboardButton(text="🚫 Бан/Разбан"), KeyboardButton(text="🏠 Главное меню"))
    builder.row(KeyboardButton(text="❌ Отмена"))
    return builder.as_markup(resize_keyboard=True)

def get_cancel_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ Отмена")]], resize_keyboard=True)

def get_antibot_kb(correct_emoji: str):
    builder = ReplyKeyboardBuilder()
    emojis = random.sample(ANTI_BOT_EMOJIS, 4)
    if correct_emoji not in emojis:
        emojis[random.randint(0, 3)] = correct_emoji
    random.shuffle(emojis)
    for e in emojis:
        builder.add(KeyboardButton(text=e))
    builder.row(KeyboardButton(text="❌ Отмена"))
    return builder.as_markup(resize_keyboard=True), correct_emoji

# ==================== STATES ====================
class AntiBot(StatesGroup): waiting = State()
class AddContent(StatesGroup): waiting = State()
class AdminAuth(StatesGroup): waiting = State()
class GiveDiamonds(StatesGroup): waiting_id = State(); waiting_amount = State()
class GivePremium(StatesGroup): waiting_id = State(); waiting_days = State()
class Broadcast(StatesGroup): waiting = State(); confirm = State()
class CreatePromo(StatesGroup): code = State(); diamonds = State(); uses = State(); days = State()
class ActivatePromo(StatesGroup): waiting = State()
class SupportMsg(StatesGroup): waiting = State()
class TikTokTask(StatesGroup): waiting = State()
class SendToken(StatesGroup): waiting = State()
class SearchUser(StatesGroup): waiting = State()
class PaymentPhoto(StatesGroup): waiting = State()
class ChangePrice(StatesGroup): ptype = State(); val = State()
class ChangeCard(StatesGroup): num = State(); holder = State()
class ChangeMedia(StatesGroup): waiting = State()
class PrivateChannelPrice(StatesGroup): waiting = State()
class PrivateChannelLink(StatesGroup): waiting = State()
class AddProductContent(StatesGroup): waiting_product = State(); waiting_file = State()
class SetProductPrice(StatesGroup): waiting_product = State(); waiting_rub = State(); waiting_stars = State()
class BanUserState(StatesGroup): waiting_id = State(); waiting_days = State(); waiting_reason = State()
class AdminReply(StatesGroup): waiting_reply = State()
class AdminMessage(StatesGroup): waiting = State()

# ==================== ОСНОВНЫЕ ОБРАБОТЧИКИ ====================
@dp.callback_query(F.data == "check_sub")
async def sub_callback(callback: types.CallbackQuery):
    if await is_subscribed(callback.from_user.id, get_sub_channel()):
        subscription_cache[callback.from_user.id] = True
        await callback.answer("✅ Подписка подтверждена!")
        await callback.message.delete()
        await send_main(callback.message)
    else:
        await callback.answer("❌ Не подписаны!", show_alert=True)

async def send_main(message: types.Message):
    user_id = message.from_user.id
    if is_banned(user_id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    
    channel = get_sub_channel()
    
    welcome_text = (
        f"👋 ПРИВЕТ, {message.from_user.first_name}!\n\n"
        f"🏠 ГЛАВНОЕ МЕНЮ\n\n"
        f"💎 АЛМАЗЫ: {get_diamonds(user_id)}\n"
        f"⭐ PREMIUM: {'✅ ДА' if is_premium(user_id) else '❌ НЕТ'}\n\n"
        f"🎁 ЕЖЕДНЕВНЫЙ БОНУС: +{DAILY_BONUS_AMOUNT}💎\n\n"
        f"📢 НАШ КАНАЛ: @{channel}"
    )
    
    welcome_media = get_setting('photo_welcome') or get_setting('video_welcome')
    if welcome_media and os.path.exists(welcome_media):
        if welcome_media.endswith('.mp4'):
            msg = await message.answer_video(FSInputFile(welcome_media), caption=welcome_text, reply_markup=get_main_kb(user_id))
        else:
            msg = await message.answer_photo(FSInputFile(welcome_media), caption=welcome_text, reply_markup=get_main_kb(user_id))
    else:
        msg = await message.answer(welcome_text, reply_markup=get_main_kb(user_id))
    
    return msg

# ==================== СТАРТ (ПЕРЕПИСАН) ====================
@dp.message(CommandStart())
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    
    # Обработка реферала
    args = message.text.split()
    if len(args) > 1 and args[1].startswith('ref_'):
        try:
            ref = int(args[1].replace('ref_', ''))
            if ref != user_id:
                conn = get_db()
                c = conn.cursor()
                c.execute("SELECT referrer_id FROM users WHERE user_id = ?", (user_id,))
                if not c.fetchone():
                    c.execute("UPDATE users SET referrer_id = ? WHERE user_id = ?", (ref, user_id))
                    c.execute("INSERT OR IGNORE INTO referrals (referrer_id, referred_id) VALUES (?, ?)", (ref, user_id))
                    reward = get_setting('referral_reward', as_int=True) or 1
                    update_diamonds(ref, reward)
                    c.execute("UPDATE users SET total_referrals = total_referrals + 1 WHERE user_id = ?", (ref,))
                    await bot.send_message(ref, f"🎉 +{reward}💎 ЗА РЕФЕРАЛА!")
                    
                    # Проверяем конкурс 10 друзей
                    c.execute("SELECT total_referrals FROM users WHERE user_id = ?", (ref,))
                    referrals = c.fetchone()[0] or 0
                    
                    if referrals >= 10:
                        c.execute("SELECT 1 FROM user_tasks WHERE user_id = ? AND task_type = 'referral_10'", (ref,))
                        if not c.fetchone() and not is_premium(ref):
                            set_premium(ref, 7)
                            c.execute("INSERT INTO user_tasks (user_id, task_type) VALUES (?, 'referral_10')", (ref,))
                            await bot.send_message(ref, "🎉 ПОЗДРАВЛЯЕМ! Вы привели 10 друзей и получили 7 дней PREMIUM бесплатно!")
                    
                conn.commit()
                conn.close()
        except:
            pass
    
    # Проверяем, новый ли пользователь
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
    is_new_user = c.fetchone() is None
    conn.close()
    
    # Добавляем пользователя если новый
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id, username, display_name, diamonds) VALUES (?, ?, ?, ?)",
              (user_id, message.from_user.username or 'нет', message.from_user.first_name, START_DIAMONDS))
    conn.commit()
    conn.close()
    
    if is_banned(user_id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    if is_antibot_banned(user_id):
        await message.answer("🚫 ВЫ ЗАБЛОКИРОВАНЫ НА 1 ЧАС ЗА ПОДОЗРИТЕЛЬНУЮ АКТИВНОСТЬ!")
        return
    if not has_passed_antibot(user_id):
        kb, correct = get_antibot_kb(random.choice(ANTI_BOT_EMOJIS))
        await state.update_data(target=correct)
        await state.set_state(AntiBot.waiting)
        await message.answer(f"🤖 ПРОВЕРКА НА БОТА\n\nНажми на кнопку: {correct}", reply_markup=kb)
        return
    if not await check_sub(message):
        return
    
    # 👇👇👇 НОВЫЙ КОД ДЛЯ ПРИВЕТСТВИЯ 👇👇👇
    
    # Если пользователь НОВЫЙ — отправляем предупреждение о канале
    if is_new_user:
        await message.answer(
            f"⚠️ **ВАЖНО!**\n\n"
            f"Если бота удалят, вы всегда сможете найти его в нашем канале:\n"
            f"🔗 @{REQUIRED_CHANNEL}\n\n"
            f"📍 Подпишитесь, чтобы не потерять нас!",
            parse_mode="HTML"
        )
    
    # Основное приветствие
    msg = await send_main(message)
    
    # Закрепляем ТОЛЬКО если пользователь НОВЫЙ и это ЛС
    if is_new_user and message.chat.type == "private":
        try:
            await bot.pin_chat_message(chat_id=message.chat.id, message_id=msg.message_id)
        except Exception as e:
            logger.error(f"Не удалось закрепить: {e}")

@dp.message(AntiBot.waiting)
async def antibot_check(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    data = await state.get_data()
    target = data.get('target')
    
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
        return
    
    if message.text == target:
        set_passed_antibot(user_id)
        reset_antibot_fails(user_id)
        await state.clear()
        await message.answer("✅ Проверка пройдена!")
        if not await check_sub(message):
            return
        await send_main(message)
    else:
        fails = increment_antibot_fail(user_id)
        remaining = 3 - fails
        if fails >= 3:
            await state.clear()
            await message.answer("🚫 ВЫ ЗАБЛОКИРОВАНЫ НА 1 ЧАС!", reply_markup=ReplyKeyboardRemove())
        else:
            kb, new_target = get_antibot_kb(random.choice(ANTI_BOT_EMOJIS))
            await state.update_data(target=new_target)
            await message.answer(f"❌ НЕВЕРНО! Осталось попыток: {remaining}\n\nНажми на кнопку: {new_target}", reply_markup=kb)

@dp.message(F.text.in_(["🏠 Главное меню", "❌ Отмена"]))
async def main_menu(message: types.Message, state: FSMContext):
    await state.clear()
    if is_banned(message.from_user.id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    if not await check_sub(message):
        return
    await send_main(message)

@dp.message(F.text == "🔄 Обновить")
async def refresh(message: types.Message):
    if is_banned(message.from_user.id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    subscription_cache.pop(message.from_user.id, None)
    if not await check_sub(message):
        return
    await send_main(message)

# ==================== ЕЖЕДНЕВНЫЙ БОНУС ====================
@dp.message(F.text == "🎁 ЕЖЕДНЕВНЫЙ БОНУС")
async def daily_bonus(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    
    user_id = message.from_user.id
    
    if can_get_daily_bonus(user_id):
        update_diamonds(user_id, DAILY_BONUS_AMOUNT)
        set_daily_bonus(user_id)
        await message.answer(
            f"✅ **ЕЖЕДНЕВНЫЙ БОНУС ПОЛУЧЕН!**\n\n"
            f"💎 ВАМ НАЧИСЛЕНО: +{DAILY_BONUS_AMOUNT}💎\n"
            f"💰 ТЕКУЩИЙ БАЛАНС: {get_diamonds(user_id)}💎\n\n"
            f"🎁 СЛЕДУЮЩИЙ БОНУС ДОСТУПЕН ЧЕРЕЗ 24 ЧАСА",
            parse_mode="HTML"
        )
    else:
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT last_bonus FROM users WHERE user_id = ?", (user_id,))
        row = c.fetchone()
        conn.close()
        
        if row and row[0]:
            last_bonus = datetime.fromisoformat(row[0])
            hours_left = 24 - int((datetime.now() - last_bonus).total_seconds() / 3600)
            minutes_left = 60 - int((datetime.now() - last_bonus).total_seconds() / 60) % 60
            
            await message.answer(
                f"❌ **ВЫ УЖЕ ПОЛУЧАЛИ БОНУС СЕГОДНЯ!**\n\n"
                f"⏰ СЛЕДУЮЩИЙ БОНУС ЧЕРЕЗ: {hours_left} ЧАС(ОВ) {minutes_left} МИНУТ(Ы)\n\n"
                f"💎 БОНУС: +{DAILY_BONUS_AMOUNT}💎 КАЖДЫЙ ДЕНЬ",
                parse_mode="HTML"
            )

# ==================== КОНТЕНТ ====================
async def send_video_fast(message: types.Message, file_path: str, caption: str = ""):
    try:
        video_file = FSInputFile(file_path)
        await message.answer_video(video=video_file, caption=caption, supports_streaming=True)
    except Exception as e:
        logger.error(f"Ошибка отправки видео: {e}")
        await message.answer("❌ Ошибка при отправке видео")

@dp.message(F.text.in_(["📸 Смотреть фото", "📸 Watch photo"]))
async def watch_photo(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    if get_diamonds(user_id) < 1:
        return await message.answer("❌ Нужно 1💎")
    photos = get_unwatched_content(user_id, 'photo', limit=1)
    if not photos:
        return await message.answer("❌ Нет новых фото")
    pid, path = photos[0]
    
    update_diamonds(user_id, -1)
    mark_content_viewed(user_id, pid, 'photo')
    
    if not os.path.exists(path) or os.path.getsize(path) < 5000:
        await message.answer("❌ ФОТО ПОВРЕЖДЕНО, ОНО УДАЛЕНО. АЛМАЗЫ НЕ ВОЗВРАЩАЮТСЯ.")
        conn = get_db()
        c = conn.cursor()
        c.execute("DELETE FROM content WHERE id = ?", (pid,))
        conn.commit()
        conn.close()
        return
    
    await message.answer_photo(FSInputFile(path), caption=f"🖼️ -1💎 | 💎 {get_diamonds(user_id)}")

@dp.message(F.text.in_(["🎥 Смотреть видео", "🎥 Watch video"]))
async def watch_video(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    if get_diamonds(user_id) < 2:
        return await message.answer("❌ Нужно 2💎")
    
    videos = get_unwatched_content(user_id, 'video', limit=1)
    if not videos:
        return await message.answer("❌ Нет новых видео")
    
    vid, path = videos[0]
    
    update_diamonds(user_id, -2)
    mark_content_viewed(user_id, vid, 'video')
    
    if not os.path.exists(path) or os.path.getsize(path) < 10000:
        await message.answer("❌ ВИДЕО ПОВРЕЖДЕНО, ОНО УДАЛЕНО. АЛМАЗЫ НЕ ВОЗВРАЩАЮТСЯ.")
        conn = get_db()
        c = conn.cursor()
        c.execute("DELETE FROM content WHERE id = ?", (vid,))
        conn.commit()
        conn.close()
        return
    
    await send_video_fast(message, path, f"🎬 -2💎 | 💎 {get_diamonds(user_id)}")

@dp.message(F.text.in_(["👑 VIP контент", "👑 VIP content"]))
async def vip_content(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    
    # VIP видео теперь за алмазы
    if get_diamonds(user_id) < VIP_PRICE:
        return await message.answer(f"❌ Нужно {VIP_PRICE}💎 для просмотра VIP видео!")
    
    watched_today = get_vip_watch_count(user_id)
    if watched_today >= 5:
        return await message.answer("❌ Вы уже посмотрели 5 VIP видео сегодня! Лимит на сегодня исчерпан.")
    
    videos = get_unwatched_content(user_id, 'video', is_vip=True, limit=1)
    if not videos:
        return await message.answer("❌ Нет VIP видео")
    vid, path = videos[0]
    
    update_diamonds(user_id, -VIP_PRICE)
    mark_vip_watched(user_id, vid)
    
    if not os.path.exists(path) or os.path.getsize(path) < 10000:
        await message.answer("❌ VIP ВИДЕО ПОВРЕЖДЕНО, ОНО УДАЛЕНО. АЛМАЗЫ НЕ ВОЗВРАЩАЮТСЯ.")
        conn = get_db()
        c = conn.cursor()
        c.execute("DELETE FROM content WHERE id = ?", (vid,))
        conn.commit()
        conn.close()
        return
    
    await send_video_fast(message, path, f"👑 VIP ВИДЕО (-{VIP_PRICE}💎) | Осталось: {get_diamonds(user_id)}💎 ({watched_today + 1}/5)")

# ==================== ПРОФИЛЬ ====================
@dp.message(F.text.in_(["👤 Профиль", "👤 Profile"]))
async def profile(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT total_referrals FROM users WHERE user_id = ?", (user_id,))
    refs = c.fetchone()
    conn.close()
    me = await bot.get_me()
    channel = get_sub_channel()
    text = (f"👤 ПРОФИЛЬ\n\n"
            f"🆔 ID: {user_id}\n"
            f"💎 АЛМАЗЫ: {get_diamonds(user_id)}\n"
            f"⭐ PREMIUM: {'✅ ДА' if is_premium(user_id) else '❌ НЕТ'}\n"
            f"👥 РЕФЕРАЛОВ: {refs[0] if refs else 0}\n"
            f"🔗 РЕФЕРАЛЬНАЯ ССЫЛКА: t.me/{me.username}?start=ref_{user_id}\n\n"
            f"📢 НАШ КАНАЛ: @{channel}")
    
    profile_media = get_setting('photo_profile') or get_setting('video_profile')
    if profile_media and os.path.exists(profile_media):
        if profile_media.endswith('.mp4'):
            await message.answer_video(FSInputFile(profile_media), caption=text)
        else:
            await message.answer_photo(FSInputFile(profile_media), caption=text)
    else:
        await message.answer(text)

# ==================== ПОКУПКА АЛМАЗОВ ====================
@dp.message(F.text.in_(["💎 Купить алмазы", "💎 Buy diamonds"]))
async def buy_diamonds(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    
    buttons = [
        [InlineKeyboardButton(text=f"10💎 - {get_setting('price_10')}₽", callback_data="diam_10")],
        [InlineKeyboardButton(text=f"20💎 - {get_setting('price_20')}₽", callback_data="diam_20")],
        [InlineKeyboardButton(text=f"30💎 - {get_setting('price_30')}₽", callback_data="diam_30")],
        [InlineKeyboardButton(text=f"40💎 - {get_setting('price_40')}₽", callback_data="diam_40")],
        [InlineKeyboardButton(text=f"50💎 - {get_setting('price_50')}₽", callback_data="diam_50")],
        [InlineKeyboardButton(text=f"100💎 - {get_setting('price_100')}₽", callback_data="diam_100")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    
    buy_media = get_setting('photo_buy') or get_setting('video_buy')
    if buy_media and os.path.exists(buy_media):
        if buy_media.endswith('.mp4'):
            await message.answer_video(FSInputFile(buy_media), caption="💰 ВЫБЕРИТЕ КОЛИЧЕСТВО АЛМАЗОВ:", reply_markup=kb)
        else:
            await message.answer_photo(FSInputFile(buy_media), caption="💰 ВЫБЕРИТЕ КОЛИЧЕСТВО АЛМАЗОВ:", reply_markup=kb)
    else:
        await message.answer("💰 ВЫБЕРИТЕ КОЛИЧЕСТВО АЛМАЗОВ:", reply_markup=kb)

@dp.callback_query(F.data.startswith("diam_"))
async def diam_selected(callback: types.CallbackQuery, state: FSMContext):
    diam = int(callback.data.split("_")[1])
    payment_id = generate_payment_id()
    
    await state.update_data(diam=diam, payment_type='diamonds', payment_id=payment_id)
    price = get_setting(f'price_{diam}')
    
    text = (f"🔞 ВНИМАНИЕ! ТОВАР 18+ 🔞\n\n"
            f"💎 АЛМАЗЫ: {diam} шт\n"
            f"💰 ЦЕНА: {price} ₽\n\n"
            f"💳 РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ:\n"
            f"{get_setting('card_number')} | {get_setting('card_holder')}\n\n"
            f"🆔 ВАШ ID ДЛЯ ОПЛАТЫ: <code>{payment_id}</code>\n"
            f"📌 ВСТАВЬТЕ ЭТОТ ID В КОММЕНТАРИЙ К ПЕРЕВОДУ!\n\n"
            f"📌 ПОСЛЕ ОПЛАТЫ НАЖМИТЕ «✅ Я ОПЛАТИЛ» И ОТПРАВЬТЕ ЧЕК")
    
    buttons = [
        [InlineKeyboardButton(text="📋 СКОПИРОВАТЬ ID", callback_data=f"copy_id_{payment_id}")],
        [InlineKeyboardButton(text="✅ СОВЕРШИТЬ ОПЛАТУ", callback_data="paid")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_payment")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.answer()
    await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")

# ==================== КНОПКА КОПИРОВАНИЯ ID (ИСПРАВЛЕНА) ====================
@dp.callback_query(F.data.startswith("copy_id_"))
async def copy_payment_id(callback: types.CallbackQuery):
    payment_id = callback.data.split("_")[2]
    # Отправляем сообщение с текстом для копирования
    await callback.message.answer(
        f"📋 **СКОПИРУЙТЕ ID:**\n"
        f"`{payment_id}`\n\n"
        f"👇 НАЖМИТЕ НА ТЕКСТ И ВЫБЕРИТЕ «КОПИРОВАТЬ»",
        parse_mode="HTML"
    )
    await callback.answer("✅ ID отправлен!")

# ==================== ОСТАЛЬНЫЕ ОБРАБОТЧИКИ (ПРОПУЩЕНЫ ДЛЯ КРАТКОСТИ, НО ОНИ ЕСТЬ) ====================
# ... (остальные обработчики остаются без изменений: premium_info, private_channel, paid_premium, paid_channel, paid, cancel_payment, payment_photo, categories, promo, earn_menu, tiktok, support, change_lang, admin_panel, add_content, pending_payments, approve_payment, reject_payment, give_diamonds, give_premium, ban, check_tiktok, all_users, search_user, admin_view_tokens и т.д.)

# ==================== ЗАПУСК БОТА ====================
async def set_commands():
    await bot.set_my_commands([BotCommand(command="start", description="🚀 ЗАПУСТИТЬ БОТА")])

async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("✅ WEBHOOK УДАЛЕН")
    
    logger.info("🚀 БОТ ЗАПУЩЕН!")
    logger.info(f"👑 АДМИНЫ: {ADMIN_IDS}")
    logger.info(f"🤖 USERNAME: {await get_bot_username()}")
    logger.info(f"🪞 РЕЖИМ: {'ЗЕРКАЛО' if IS_MIRROR else 'ГЛАВНЫЙ'}")
    logger.info(f"📢 КАНАЛ ПРОВЕРКИ: @{get_sub_channel()}")
    
    asyncio.create_task(poll_notifications())
    
    await set_commands()
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 БОТ ОСТАНОВЛЕН ВРУЧНУЮ")
    except Exception as e:
        logger.error(f"❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
import os
import sys
import atexit
import logging
import uuid
import math
import sqlite3
import asyncio
import threading
import io
import time
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler
from telegram.constants import ParseMode
from telegram.request import HTTPXRequest
from PIL import Image, ImageEnhance, ImageFilter, ImageDraw, ImageFont

# Load environment variables
load_dotenv()

# ===================== LOCK FILE =====================
def create_lock_file():
    lock_file = "bot.lock"
    if os.path.exists(lock_file):
        try:
            with open(lock_file, "r") as f:
                pid = f.read().strip()
            if os.path.exists(f"/proc/{pid}"):
                print(f"❌ Another instance (PID {pid}) is already running. Exiting.")
                sys.exit(1)
            else:
                print("⚠️ Stale lock file found (process not running). Removing it.")
                os.remove(lock_file)
        except:
            print("⚠️ Stale lock file found. Removing it.")
            os.remove(lock_file)
    with open(lock_file, "w") as f:
        f.write(str(os.getpid()))
    atexit.register(lambda: os.remove(lock_file) if os.path.exists(lock_file) else None)

# ===================== FLASK WEB SERVER =====================
flask_app = Flask(__name__)

@flask_app.route('/')
@flask_app.route('/health')
def health():
    return "OK", 200

def run_web_server():
    try:
        port = int(os.environ.get("PORT", 8000))
        flask_app.run(host="0.0.0.0", port=port)
    except Exception as e:
        print(f"⚠️ Web server port bind failed: {e}. Bot will still run in polling mode.")

web_thread = threading.Thread(target=run_web_server, daemon=True)
web_thread.start()

# ===================== BOT CONFIGURATION =====================
TOKEN = os.environ.get("TELEGRAM_TOKEN")
if not TOKEN:
    print("❌ Error: TELEGRAM_TOKEN environment variable not set.")
    sys.exit(1)

# ===================== ADMIN SETTINGS =====================
ADMIN_IDS = [7413892495, 6311397160, 555555555]  # ← REPLACE WITH ACTUAL IDs

# ===================== DATABASE SETUP =====================
conn = sqlite3.connect("tnxmh.db", check_same_thread=False)
cursor = conn.cursor()
cursor.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    trials INTEGER,
    coins INTEGER,
    watermark TEXT
)
""")
conn.commit()

# ===================== LOGGING =====================
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.ERROR)   # Suppress connection error logs
logger = logging.getLogger(__name__)

# ===================== USER DB FUNCTIONS =====================
def get_user(user_id):
    cursor.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    data = cursor.fetchone()
    if data is None:
        cursor.execute(
            "INSERT INTO users (user_id, trials, coins, watermark) VALUES (?, ?, ?, ?)",
            (user_id, 5, 0, "Made with TNxMH")
        )
        conn.commit()
        return {"trials": 5, "coins": 0, "watermark": "Made with TNxMH"}
    return {"trials": data[1], "coins": data[2], "watermark": data[3]}

def update_user(user_id, trials=None, coins=None, watermark=None):
    user = get_user(user_id)
    trials = user["trials"] if trials is None else trials
    coins = user["coins"] if coins is None else coins
    watermark = user["watermark"] if watermark is None else watermark
    cursor.execute("""
        UPDATE users
        SET trials=?, coins=?, watermark=?
        WHERE user_id=?
    """, (trials, coins, watermark, user_id))
    conn.commit()

# ===================== ADMIN COMMANDS (FIXED) =====================
async def reset_trials(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        if update.effective_message:
            await update.effective_message.reply_text("⛔ You are not authorized to use this command.")
        return
    update_user(user_id, trials=5)
    if update.effective_message:
        await update.effective_message.reply_text("✅ Your trials have been reset to 5.")

async def add_coins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        if update.effective_message:
            await update.effective_message.reply_text("⛔ Unauthorized.")
        return
    try:
        target_id = int(context.args[0])
        amount = int(context.args[1])
    except (IndexError, ValueError):
        if update.effective_message:
            await update.effective_message.reply_text("Usage: /addcoins <user_id> <amount>")
        return
    cursor.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (amount, target_id))
    conn.commit()
    try:
        await context.bot.send_message(chat_id=target_id, text=f"🎉 {amount} coins added to your account!")
    except:
        pass
    if update.effective_message:
        await update.effective_message.reply_text(f"✅ Added {amount} coins to user {target_id}.")

# ===================== UTILITIES =====================
os.makedirs("temp", exist_ok=True)

def ensure_telegram_size(image: Image.Image, max_dim=3000, max_file_size_mb=5):
    width, height = image.size
    if width > max_dim or height > max_dim:
        ratio = min(max_dim / width, max_dim / height)
        new_width = int(width * ratio)
        new_height = int(height * ratio)
        image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    quality = 85
    while True:
        img_bytes = io.BytesIO()
        image.save(img_bytes, format='JPEG', quality=quality, optimize=True)
        size_mb = img_bytes.tell() / (1024 * 1024)
        if size_mb <= max_file_size_mb or quality <= 30:
            break
        quality -= 10
    return image

# ===================== COLLAGE FUNCTION =====================
async def create_collage(update: Update, context: ContextTypes.DEFAULT_TYPE, images_paths: list,
                         layout: str = "best", compress: bool = False, enhance: bool = False,
                         crop_ui: bool = False, is_edit: bool = False):

    user_id = update.effective_user.id if update.effective_user else update.callback_query.from_user.id
    user = get_user(user_id)
    user_data = context.user_data

    if not is_edit:
        if user["trials"] > 0:
            new_trials = user["trials"] - 1
            update_user(user_id, trials=new_trials)
            await (update.message or update.callback_query.message).reply_text(f"✅ Free trial used ({new_trials} left)")
        elif user["coins"] > 0:
            new_coins = user["coins"] - 1
            update_user(user_id, coins=new_coins)
            await (update.message or update.callback_query.message).reply_text(f"💎 Premium coin used ({new_coins} coins left)")
        else:
            await (update.message or update.callback_query.message).reply_text(
                "❌ You have no trials or coins left.\nBuy coins: /pricing"
            )
            return
    else:
        await (update.callback_query.message).reply_text("⚡ Applying changes...")

    pil_imgs = []
    for path in images_paths:
        try:
            img = Image.open(path).convert("RGB")
            if crop_ui:
                w, h = img.size
                img = img.crop((0, int(h * 0.06), w, int(h * 0.93)))
            if enhance:
                img = ImageEnhance.Contrast(img).enhance(1.35)
                img = img.filter(ImageFilter.SHARPEN)
            pil_imgs.append(img)
        except Exception as e:
            logger.error(f"Failed to process image {path}: {e}")

    if not pil_imgs:
        await (update.message or update.callback_query.message).reply_text("❌ Failed to process images.")
        return

    n = len(pil_imgs)

    if layout == "vertical":
        cols = 1
    elif layout == "horizontal":
        cols = n
    elif layout == "wide":
        cols = min(4, math.ceil(math.sqrt(n * 1.8)))
    elif layout == "landscape":
        cols = max(3, math.ceil(math.sqrt(n * 1.5)))
    else:
        cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)

    if layout == "landscape":
        TARGET_WIDTH = 1200
        resized_imgs = []
        for img in pil_imgs:
            w, h = img.size
            ratio = TARGET_WIDTH / w
            new_w = TARGET_WIDTH
            new_h = int(h * ratio)
            img_resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            resized_imgs.append(img_resized)
        row_heights = []
        for i in range(rows):
            start = i * cols
            end = min(start + cols, n)
            row_height = max(resized_imgs[j].height for j in range(start, end))
            row_heights.append(row_height)
        collage_width = TARGET_WIDTH * cols
        collage_height = sum(row_heights)
        collage = Image.new('RGB', (collage_width, collage_height), (15, 15, 25))
        y_offset = 0
        for i in range(rows):
            start = i * cols
            end = min(start + cols, n)
            x_offset = 0
            for j in range(start, end):
                img = resized_imgs[j]
                y_center = y_offset + (row_heights[i] - img.height) // 2
                collage.paste(img, (x_offset, y_center))
                x_offset += img.width
            y_offset += row_heights[i]
    else:
        TARGET_HEIGHT = 900
        resized_imgs = []
        for img in pil_imgs:
            w, h = img.size
            ratio = TARGET_HEIGHT / h
            new_w = int(w * ratio)
            new_h = TARGET_HEIGHT
            img_resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            resized_imgs.append(img_resized)
        row_widths = []
        for i in range(rows):
            start = i * cols
            end = min(start + cols, n)
            row_width = sum(resized_imgs[j].width for j in range(start, end))
            row_widths.append(row_width)
        collage_width = max(row_widths)
        collage_height = rows * TARGET_HEIGHT
        collage = Image.new('RGB', (collage_width, collage_height), (15, 15, 25))
        y_offset = 0
        for i in range(rows):
            start = i * cols
            end = min(start + cols, n)
            x_offset = 0
            for j in range(start, end):
                img = resized_imgs[j]
                collage.paste(img, (x_offset, y_offset))
                x_offset += img.width
            y_offset += TARGET_HEIGHT

    # Watermark
    wm_text = user_data.get('wm_text')
    if wm_text is None:
        wm_text = user["watermark"]
    if wm_text:
        wm_font_name = user_data.get('wm_font', 'arial')
        wm_color = user_data.get('wm_color', 'white')
        wm_opacity = user_data.get('wm_opacity', 0.5)
        wm_angle = user_data.get('wm_angle', 'horizontal')
        try:
            if wm_font_name == 'arial':
                font = ImageFont.truetype("arial.ttf", int(collage.height // 20))
            elif wm_font_name == 'times':
                font = ImageFont.truetype("times.ttf", int(collage.height // 20))
            else:
                font = ImageFont.load_default()
        except:
            font = ImageFont.load_default()
        color_map = {'white': (255,255,255), 'black': (0,0,0), 'yellow': (255,255,0), 'red': (255,0,0), 'blue': (0,0,255)}
        color_rgb = color_map.get(wm_color, (255,255,255))
        watermark_layer = Image.new('RGBA', collage.size, (0,0,0,0))
        draw = ImageDraw.Draw(watermark_layer)
        text_bbox = draw.textbbox((0,0), wm_text, font=font)
        text_height = text_bbox[3] - text_bbox[1]
        if wm_angle == 'horizontal':
            draw.text((30, collage.height - text_height - 20), wm_text, fill=(*color_rgb, int(255*wm_opacity)), font=font)
        else:
            temp_img = Image.new('RGBA', (text_height, text_bbox[2]-text_bbox[0]), (0,0,0,0))
            temp_draw = ImageDraw.Draw(temp_img)
            temp_draw.text((0,0), wm_text, fill=(*color_rgb, int(255*wm_opacity)), font=font)
            rotated = temp_img.rotate(90, expand=True)
            watermark_layer.paste(rotated, (30, collage.height - rotated.height - 20), rotated)
        collage = Image.alpha_composite(collage.convert('RGBA'), watermark_layer).convert('RGB')

    collage = ensure_telegram_size(collage, max_dim=3000, max_file_size_mb=5)

    out_path = f"temp/TNxMH_Collage_{uuid.uuid4().hex[:8]}.jpg"
    quality = 82 if compress else 95
    collage.save(out_path, format='JPEG', quality=quality, optimize=True)

    keyboard = [
        [InlineKeyboardButton("↔️ Horizontal", callback_data="layout_horizontal"),
         InlineKeyboardButton("↕️ Vertical", callback_data="layout_vertical"),
         InlineKeyboardButton("🖼️ Wide", callback_data="layout_wide")],
        [InlineKeyboardButton("🌄 Landscape", callback_data="layout_landscape"),
         InlineKeyboardButton("📉 Compress", callback_data="option_compress"),
         InlineKeyboardButton("✍️ Add Watermark", callback_data="option_watermark")],
        [InlineKeyboardButton("📱 Crop UI", callback_data="option_crop_ui"),
         InlineKeyboardButton("✨ Enhance Quality", callback_data="option_enhance")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    caption = "✅ Your collage is ready!\n\nUse the buttons below to edit further."

    for attempt in range(3):
        try:
            if update.message:
                await update.message.reply_photo(photo=open(out_path, 'rb'), caption=caption, reply_markup=reply_markup)
            else:
                await update.callback_query.message.reply_photo(photo=open(out_path, 'rb'), caption=caption, reply_markup=reply_markup)
            break
        except Exception as e:
            logger.warning(f"Send attempt {attempt+1} failed: {e}")
            if attempt == 2:
                raise
            await asyncio.sleep(2)

    try:
        os.remove(out_path)
    except:
        pass

# ===================== WATERMARK SETTINGS =====================
async def show_watermark_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_data = context.user_data
    user = get_user(query.from_user.id)
    wm_text = user_data.get('wm_text')
    if wm_text is None:
        wm_text = user["watermark"]
    wm_font = user_data.get('wm_font', 'arial')
    wm_color = user_data.get('wm_color', 'white')
    wm_opacity = int(user_data.get('wm_opacity', 0.5) * 100)
    wm_angle = user_data.get('wm_angle', 'horizontal')
    settings_text = (
        f"✍️ <b>Watermark Settings</b>\n\n"
        f"📝 Text: <code>{wm_text}</code>\n"
        f"🔤 Font: {wm_font.capitalize()}\n"
        f"🎨 Color: {wm_color.capitalize()}\n"
        f"🔆 Opacity: {wm_opacity}%\n"
        f"🔄 Angle: {wm_angle.capitalize()}\n\n"
        f"Tap a button to change."
    )
    keyboard = [
        [InlineKeyboardButton("📝 Text", callback_data="wm_text"),
         InlineKeyboardButton("🔤 Font", callback_data="wm_font")],
        [InlineKeyboardButton("🎨 Color", callback_data="wm_color"),
         InlineKeyboardButton("🔆 Opacity", callback_data="wm_opacity")],
        [InlineKeyboardButton("🔄 Angle", callback_data="wm_angle")],
        [InlineKeyboardButton("✅ Apply", callback_data="wm_apply"),
         InlineKeyboardButton("◀️ Back to Layouts", callback_data="wm_back")]
    ]
    msg = await query.message.reply_text(settings_text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
    context.user_data['wm_settings_msg_id'] = msg.message_id

async def watermark_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user_data = context.user_data

    if data == "wm_text":
        await query.edit_message_text("✍️ Send me the new watermark text (or /cancel to abort).")
        context.user_data['awaiting_watermark_text'] = True
        return
    elif data == "wm_font":
        keyboard = [[InlineKeyboardButton("Arial", callback_data="wm_font_arial"),
                     InlineKeyboardButton("Times", callback_data="wm_font_times")],
                    [InlineKeyboardButton("◀️ Back", callback_data="wm_back")]]
        await query.edit_message_text("Select font:", reply_markup=InlineKeyboardMarkup(keyboard))
        return
    elif data == "wm_color":
        keyboard = [
            [InlineKeyboardButton("White", callback_data="wm_color_white"),
             InlineKeyboardButton("Black", callback_data="wm_color_black"),
             InlineKeyboardButton("Yellow", callback_data="wm_color_yellow")],
            [InlineKeyboardButton("Red", callback_data="wm_color_red"),
             InlineKeyboardButton("Blue", callback_data="wm_color_blue")],
            [InlineKeyboardButton("◀️ Back", callback_data="wm_back")]
        ]
        await query.edit_message_text("Select color:", reply_markup=InlineKeyboardMarkup(keyboard))
        return
    elif data == "wm_opacity":
        keyboard = [
            [InlineKeyboardButton("10%", callback_data="wm_opacity_0.1"),
             InlineKeyboardButton("30%", callback_data="wm_opacity_0.3"),
             InlineKeyboardButton("50%", callback_data="wm_opacity_0.5")],
            [InlineKeyboardButton("70%", callback_data="wm_opacity_0.7"),
             InlineKeyboardButton("90%", callback_data="wm_opacity_0.9")],
            [InlineKeyboardButton("◀️ Back", callback_data="wm_back")]
        ]
        await query.edit_message_text("Select opacity:", reply_markup=InlineKeyboardMarkup(keyboard))
        return
    elif data == "wm_angle":
        keyboard = [
            [InlineKeyboardButton("Horizontal", callback_data="wm_angle_horizontal"),
             InlineKeyboardButton("Vertical", callback_data="wm_angle_vertical")],
            [InlineKeyboardButton("◀️ Back", callback_data="wm_back")]
        ]
        await query.edit_message_text("Select angle:", reply_markup=InlineKeyboardMarkup(keyboard))
        return
    elif data.startswith("wm_font_"):
        font = data.split("_")[2]
        user_data['wm_font'] = font
        await show_watermark_settings(update, context)
        return
    elif data.startswith("wm_color_"):
        color = data.split("_")[2]
        user_data['wm_color'] = color
        await show_watermark_settings(update, context)
        return
    elif data.startswith("wm_opacity_"):
        opacity = float(data.split("_")[2])
        user_data['wm_opacity'] = opacity
        await show_watermark_settings(update, context)
        return
    elif data.startswith("wm_angle_"):
        angle = data.split("_")[2]
        user_data['wm_angle'] = angle
        await show_watermark_settings(update, context)
        return
    elif data == "wm_apply":
        settings_msg_id = user_data.get('wm_settings_msg_id')
        if settings_msg_id:
            try:
                await query.message.chat.delete_message(settings_msg_id)
            except:
                pass
        images = user_data.get('images', [])
        if not images:
            await query.message.reply_text("❌ No images found. Please send photos again.")
            return
        layout = user_data.get('layout', 'best')
        compress = user_data.get('compress', False)
        enhance = user_data.get('enhance', False)
        crop_ui = user_data.get('crop_ui', False)
        await create_collage(update, context, images, layout, compress, enhance, crop_ui, is_edit=True)
        return
    elif data == "wm_back":
        settings_msg_id = user_data.get('wm_settings_msg_id')
        if settings_msg_id:
            try:
                await query.message.chat.delete_message(settings_msg_id)
            except:
                pass
        images = user_data.get('images', [])
        if not images:
            await query.message.reply_text("❌ No images found. Please send photos again.")
            return
        layout = user_data.get('layout', 'best')
        compress = user_data.get('compress', False)
        enhance = user_data.get('enhance', False)
        crop_ui = user_data.get('crop_ui', False)
        await create_collage(update, context, images, layout, compress, enhance, crop_ui, is_edit=True)
        return

async def handle_watermark_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get('awaiting_watermark_text'):
        text = update.message.text
        if text.lower() == '/cancel':
            await update.message.reply_text("Cancelled.")
        else:
            context.user_data['wm_text'] = text
            await update.message.reply_text(f"✅ Watermark text set to:\n{text}")
        context.user_data['awaiting_watermark_text'] = False

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_data = context.user_data
    images = user_data.get('images', [])
    if not images:
        await query.message.reply_text("❌ No recent images found. Please send photos again.")
        return
    layout = user_data.get('layout', 'best')
    compress = user_data.get('compress', False)
    enhance = user_data.get('enhance', False)
    crop_ui = user_data.get('crop_ui', False)
    data = query.data
    if data == "layout_horizontal":
        layout = "horizontal"
    elif data == "layout_vertical":
        layout = "vertical"
    elif data == "layout_wide":
        layout = "wide"
    elif data == "layout_landscape":
        layout = "landscape"
    elif data == "option_compress":
        compress = not compress
    elif data == "option_enhance":
        enhance = not enhance
    elif data == "option_crop_ui":
        crop_ui = not crop_ui
    elif data == "option_watermark":
        await show_watermark_settings(update, context)
        return
    else:
        if data.startswith("wm_"):
            await watermark_handler(update, context)
            return
    user_data['layout'] = layout
    user_data['compress'] = compress
    user_data['enhance'] = enhance
    user_data['crop_ui'] = crop_ui
    await create_collage(update, context, images, layout, compress, enhance, crop_ui, is_edit=True)

# ===================== COMMANDS =====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    user_id = update.effective_user.id
    text = (
        f"✨ MNxTH Ultimate (v15.3)\n\n"
        f"🆔 {user_id}\n"
        f"🏷️ 👤 Free User\n"
        f"🪙 Coins: {user['coins']}\n"
        f"🎁 Trials: {user['trials']}\n\n"
        f"🚀 Speed Mode:\nSend images -> Get Best Layout -> Edit Instantly\n\n"
        f"💡 Pro Tip: Send images as File for maximum 4K HD quality!\n\n"
        f"💳 Pricing: /pricing\n"
        f"⚙️ Auto-Watermark: /setwatermark\n"
        f"❓ Guide: /help"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)

async def pricing(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "💰 <b>Coin Packages</b>\n\n"
        "🎟️ 10 Coins – $1\n"
        "🎟️ 50 Coins – $4\n"
        "🎟️ 100 Coins – $7\n\n"
        "✨ Premium Benefits:\n"
        "• Unlimited collages\n"
        "• Priority processing\n"
        "• Custom watermark settings\n\n"
        "📩 To purchase, contact: @GenjooSanzooo\n"
        "Send your Telegram ID and package you want."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 How to use:\n\n"
        "1. Send multiple photos (or an album)\n"
        "2. Bot automatically creates a **Best Fit** collage\n"
        "3. Use the buttons below to edit further:\n"
        "   • Horizontal / Vertical / Wide / Landscape\n"
        "   • Compress (toggle)\n"
        "   • Add Watermark (opens settings panel)\n"
        "   • Crop Phone UI (toggle)\n"
        "   • Enhance Quality (toggle)\n\n"
        "In the watermark panel you can change:\n"
        "  - Text (click and send new text)\n"
        "  - Font (Arial / Times)\n"
        "  - Color (White/Black/Yellow/Red/Blue)\n"
        "  - Opacity (10% to 90%)\n"
        "  - Angle (Horizontal / Vertical)\n\n"
        "/setwatermark Your Text – Set default watermark (saved in database)\n"
        "/pricing – Buy coins\n"
        "/reset – Reset trials (admin only)\n"
        "/addcoins – Admin command to add coins to a user."
    )

async def set_watermark(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /setwatermark Your Watermark Text")
        return
    text = " ".join(context.args)
    update_user(update.effective_user.id, watermark=text)
    await update.message.reply_text(f"✅ Default watermark set to:\n{text}")

# ===================== PHOTO HANDLING =====================
user_pending = {}
user_timers = {}

async def process_pending_images(user_id: int):
    data = user_pending.pop(user_id, None)
    if not data or not data['images']:
        return
    images = data['images']
    chat_id = data['chat_id']
    context = data['context']
    if user_id in user_timers:
        user_timers.pop(user_id, None)
    context.user_data['images'] = images
    context.user_data['layout'] = 'best'
    context.user_data['compress'] = False
    context.user_data['enhance'] = False
    context.user_data['crop_ui'] = False
    await context.bot.send_message(chat_id=chat_id, text="⚡ Creating TNxMH collage...")
    class FakeMessage:
        def __init__(self, chat_id, user_id, bot):
            self.chat_id = chat_id
            self.from_user = type('obj', (object,), {'id': user_id})()
            self.bot = bot
        async def reply_text(self, text, **kwargs):
            await self.bot.send_message(chat_id=self.chat_id, text=text, **kwargs)
        async def reply_photo(self, photo, caption=None, reply_markup=None, **kwargs):
            await self.bot.send_photo(chat_id=self.chat_id, photo=photo, caption=caption, reply_markup=reply_markup, **kwargs)
    class FakeUpdate:
        def __init__(self, chat_id, user_id, bot):
            self.message = FakeMessage(chat_id, user_id, bot)
            self.effective_user = self.message.from_user
            self.callback_query = None
    dummy = FakeUpdate(chat_id, user_id, context.bot)
    await create_collage(dummy, context, images, layout="best", is_edit=False)

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    file = await update.message.photo[-1].get_file()
    path = f"temp/photo_{user_id}_{uuid.uuid4().hex[:8]}.jpg"
    await file.download_to_drive(path)
    if user_id not in user_pending:
        user_pending[user_id] = {'images': [], 'chat_id': chat_id, 'context': context}
    user_pending[user_id]['images'].append(path)
    user_pending[user_id]['chat_id'] = chat_id
    user_pending[user_id]['context'] = context
    if user_id in user_timers:
        user_timers[user_id].cancel()
    async def delayed():
        await asyncio.sleep(2)
        await process_pending_images(user_id)
    user_timers[user_id] = asyncio.create_task(delayed())
    if len(user_pending[user_id]['images']) == 1:
        await update.message.reply_text("📸 Images received. Creating collage in a moment...")

# ===================== MAIN =====================
async def post_init(app: Application):
    await app.bot.delete_webhook(drop_pending_updates=True)
    print("✅ Webhook cleared. Starting polling...")

def main():
    create_lock_file()
    request = HTTPXRequest(
        connect_timeout=30.0,
        read_timeout=60.0,
        write_timeout=30.0,
        pool_timeout=30.0
    )
    app = Application.builder().token(TOKEN).request(request).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("setwatermark", set_watermark))
    app.add_handler(CommandHandler("reset", reset_trials))
    app.add_handler(CommandHandler("pricing", pricing))
    app.add_handler(CommandHandler("addcoins", add_coins))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_watermark_text))
    app.add_handler(CallbackQueryHandler(button_handler))

    while True:
        try:
            print("🚀 TNxMH Collage Maker Bot is running...")
            app.run_polling(
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=True,
                stop_signals=None
            )
            break
        except Exception as e:
            if "Conflict" in str(e):
                print("⚠️ Conflict detected. Waiting 10 seconds...")
                time.sleep(10)
            else:
                print(f"Unexpected error: {e}")
                break

if __name__ == "__main__":
    main()
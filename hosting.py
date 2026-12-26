
"""
HOSTING MANAGER BOT
-------------------
A Telegram bot for securely managing user-submitted Python files.

Features:
- 8 inline menu buttons
- Python file uploads
- SQLite database
- Per-user storage and file limits
- Backups
- User accounts and referrals
- Hosting statistics
- Admin monitoring

SECURITY:
Uploaded Python files are stored, NOT executed.
"""
from docker_manager import DockerManager
import os
import re
import uuid
import shutil
import sqlite3
import logging
from pathlib import Path
from datetime import datetime, timezone

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    ConversationHandler,
    filters,
)

# =====================================================
# CONFIGURATION
# =====================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "storage" / "uploads"
BACKUP_DIR = BASE_DIR / "storage" / "backups"
DB_PATH = BASE_DIR / "hosting.db"
docker_manager = DockerManager
MAX_FILE_SIZE = 1024 * 1024       # 1 MB
MAX_BOTS_PER_USER = 3
MAX_TOTAL_STORAGE = 5 * 1024 * 1024  # 5 MB

WAITING_FOR_FILE = 1

# Create directories
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# =====================================================
# DATABASE
# =====================================================

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as db:

        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                joined TEXT,
                referrals INTEGER DEFAULT 0,
                premium INTEGER DEFAULT 0
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS bots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                filename TEXT,
                original_name TEXT,
                file_size INTEGER,
                created TEXT,
                FOREIGN KEY(user_id) REFERENCES users(user_id)
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS backups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                bot_id INTEGER,
                filename TEXT,
                created TEXT
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS user_states (
                user_id INTEGER PRIMARY KEY,
                state TEXT,
                updated TEXT
            )
        """)


def register_user(user):
    with get_db() as db:
        db.execute("""
            INSERT OR IGNORE INTO users
            (user_id, username, joined)
            VALUES (?, ?, ?)
        """, (
            user.id,
            user.username or "",
            datetime.now(timezone.utc).isoformat()
        ))

        db.execute("""
            UPDATE users SET username = ?
            WHERE user_id = ?
        """, (user.username or "", user.id))


def set_user_state(user_id, state):
    with get_db() as db:
        db.execute("""
            INSERT OR REPLACE INTO user_states
            (user_id, state, updated)
            VALUES (?, ?, ?)
        """, (
            user_id,
            state,
            datetime.now(timezone.utc).isoformat()
        ))


def get_user_bots(user_id):
    with get_db() as db:
        return db.execute(
            "SELECT * FROM bots WHERE user_id = ? ORDER BY id DESC",
            (user_id,)
        ).fetchall()


def get_user_backups(user_id):
    with get_db() as db:
        return db.execute(
            "SELECT * FROM backups WHERE user_id = ? ORDER BY id DESC",
            (user_id,)
        ).fetchall()


def get_storage_used(user_id):
    with get_db() as db:
        result = db.execute("""
            SELECT COALESCE(SUM(file_size), 0)
            FROM bots WHERE user_id = ?
        """, (user_id,)).fetchone()

    return result[0]


# =====================================================
# KEYBOARDS
# =====================================================

def main_menu():
    keyboard = [
        [
            InlineKeyboardButton("🚀 Host New Bot", callback_data="host"),
            InlineKeyboardButton("📂 My Hosted Bots", callback_data="mybots"),
        ],
        [
            InlineKeyboardButton("📊 Hosting Statistics", callback_data="stats"),
            InlineKeyboardButton("💾 My Backups", callback_data="backups"),
        ],
        [
            InlineKeyboardButton("👤 My Account", callback_data="account"),
            InlineKeyboardButton("💎 Premium Plan", callback_data="premium"),
        ],
        [
            InlineKeyboardButton("📞 Contact Admin", callback_data="contact"),
            InlineKeyboardButton("🎁 Refer & Earn", callback_data="refer"),
        ],
    ]

    return InlineKeyboardMarkup(keyboard)


def back_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
    ])


# =====================================================
# START COMMAND
# =====================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user
    register_user(user)

    # Referral system: /start REFERRER_ID
    if context.args:
        try:
            referrer_id = int(context.args[0])

            if referrer_id != user.id:
                with get_db() as db:
                    existing = db.execute(
                        "SELECT referrals FROM users WHERE user_id = ?",
                        (referrer_id,)
                    ).fetchone()

                    if existing:
                        # A new user is credited only once.
                        # Registration happens before referral processing.
                        # The referral ledger prevents duplicate rewards.
                        db.execute("""
                            CREATE TABLE IF NOT EXISTS referrals (
                                referred_id INTEGER PRIMARY KEY,
                                referrer_id INTEGER
                            )
                        """)

                        cursor = db.execute("""
                            INSERT OR IGNORE INTO referrals
                            (referred_id, referrer_id)
                            VALUES (?, ?)
                        """, (user.id, referrer_id))

                        if cursor.rowcount:
                            db.execute("""
                                UPDATE users
                                SET referrals = referrals + 1
                                WHERE user_id = ?
                            """, (referrer_id,))

        except (ValueError, TypeError):
            pass

    await update.message.reply_text(
        f"👋 Welcome {user.first_name}!\n\n"
        "🚀 *PYTHON HOSTING MANAGER*\n\n"
        "Manage your uploaded Python files from one place.\n\n"
        "Select an option below:",
        reply_markup=main_menu(),
        parse_mode="Markdown",
    )


# =====================================================
# HOST NEW BOT
# =====================================================

async def host_start(update, context):

    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    bots = get_user_bots(user_id)

    if len(bots) >= MAX_BOTS_PER_USER:
        await query.edit_message_text(
            f"❌ Bot limit reached!\n\n"
            f"Your limit: {MAX_BOTS_PER_USER} files",
            reply_markup=back_menu(),
        )
        return ConversationHandler.END

    used = get_storage_used(user_id)

    if used >= MAX_TOTAL_STORAGE:
        await query.edit_message_text(
            "❌ Your storage limit is full.",
            reply_markup=back_menu(),
        )
        return ConversationHandler.END

    set_user_state(user_id, "waiting_for_file")

    await query.edit_message_text(
        "🚀 *Upload New Python Bot*\n\n"
        "Send your `.py` file as a Telegram document.\n\n"
        "Maximum file size: 1 MB\n"
        f"Maximum files: {MAX_BOTS_PER_USER}\n\n"
        "⚠️ Files are stored, not executed.",
        parse_mode="Markdown",
        reply_markup=back_menu(),
    )

    return WAITING_FOR_FILE


async def receive_file(update, context):

    user = update.effective_user
    document = update.message.document

    if not document:
        await update.message.reply_text("Please send a document.")
        return WAITING_FOR_FILE

    original_name = document.file_name or ""

    if not original_name.lower().endswith(".py"):
        await update.message.reply_text(
            "❌ Only .py files are allowed."
        )
        return WAITING_FOR_FILE

    if document.file_size is None or document.file_size > MAX_FILE_SIZE:
        await update.message.reply_text(
            "❌ File size exceeds the 1 MB limit."
        )
        return WAITING_FOR_FILE

    if not re.fullmatch(r"[\w .()-]+\.py", original_name, re.IGNORECASE):
        await update.message.reply_text(
            "❌ Invalid filename. Use simple letters and numbers."
        )
        return WAITING_FOR_FILE

    bots = get_user_bots(user.id)

    if len(bots) >= MAX_BOTS_PER_USER:
        await update.message.reply_text("❌ Bot limit reached.")
        return ConversationHandler.END

    if get_storage_used(user.id) + document.file_size > MAX_TOTAL_STORAGE:
        await update.message.reply_text("❌ Storage limit exceeded.")
        return ConversationHandler.END

    # Generate a random server-side filename.
    safe_filename = f"{user.id}_{uuid.uuid4().hex}.py"
    destination = UPLOAD_DIR / safe_filename

    try:
        telegram_file = await document.get_file()

        # Download to a temporary file, then atomically rename.
        temp_path = destination.with_suffix(".tmp")
        await telegram_file.download_to_drive(
            custom_path=str(temp_path)
        )

        if temp_path.stat().st_size > MAX_FILE_SIZE:
            temp_path.unlink(missing_ok=True)
            await update.message.reply_text("❌ File too large.")
            return ConversationHandler.END

        temp_path.replace(destination)

        with get_db() as db:
            db.execute("""
                INSERT INTO bots
                (user_id, filename, original_name, file_size, created)
                VALUES (?, ?, ?, ?, ?)
            """, (
                user.id,
                safe_filename,
                original_name,
                destination.stat().st_size,
                datetime.now(timezone.utc).isoformat()
            ))

        set_user_state(user.id, "idle")

        await update.message.reply_text(
            "✅ *File Uploaded Successfully!*\n\n"
            f"📄 Name: `{original_name}`\n"
            f"📦 Size: {destination.stat().st_size} bytes\n\n"
            "Your file is now stored securely.",
            parse_mode="Markdown",
            reply_markup=main_menu(),
        )

        return ConversationHandler.END

    except Exception:
        logger.exception("File upload failed")

        destination.unlink(missing_ok=True)
        destination.with_suffix(".tmp").unlink(missing_ok=True)

        await update.message.reply_text(
            "❌ Upload failed. Please try again."
        )

        return ConversationHandler.END


async def cancel_upload(update, context):

    set_user_state(update.effective_user.id, "idle")

    await update.message.reply_text(
        "Upload cancelled.",
        reply_markup=main_menu(),
    )

    return ConversationHandler.END


# =====================================================
# MENU CALLBACKS
# =====================================================

async def menu_handler(update, context):

    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    action = query.data

    if action == "home":

        await query.edit_message_text(
            "🏠 *MAIN MENU*\nChoose an option:",
            reply_markup=main_menu(),
            parse_mode="Markdown",
        )

    elif action == "mybots":

        bots = get_user_bots(user_id)

        if not bots:
            text = "📂 You haven't uploaded any bots yet."
        else:
            text = "📂 *YOUR HOSTED FILES*\n\n"

            for bot in bots:
                text += (
                    f"🆔 ID: `{bot['id']}`\n"
                    f"📄 {bot['original_name']}\n"
                    f"📦 {bot['file_size']} bytes\n\n"
                )

        await query.edit_message_text(
            text,
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )

    elif action == "stats":

        bots = get_user_bots(user_id)
        backups = get_user_backups(user_id)
        storage = get_storage_used(user_id)

        await query.edit_message_text(
            "📊 *YOUR STATISTICS*\n\n"
            f"📁 Uploaded files: {len(bots)}\n"
            f"💾 Backups: {len(backups)}\n"
            f"📦 Storage used: {storage} bytes\n"
            f"📌 Storage limit: {MAX_TOTAL_STORAGE} bytes",
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )

    elif action == "backups":

        backups = get_user_backups(user_id)

        if not backups:
            text = "💾 No backups available."
        else:
            text = "💾 *YOUR BACKUPS*\n\n"

            for backup in backups:
                text += (
                    f"🆔 Backup ID: {backup['id']}\n"
                    f"📄 {backup['filename']}\n"
                    f"📅 {backup['created']}\n\n"
                )

        await query.edit_message_text(
            text,
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )

    elif action == "account":

        with get_db() as db:
            account = db.execute(
                "SELECT * FROM users WHERE user_id = ?",
                (user_id,)
            ).fetchone()

        await query.edit_message_text(
            "👤 *MY ACCOUNT*\n\n"
            f"🆔 User ID: `{user_id}`\n"
            f"👤 Username: @{account['username'] or 'Not set'}\n"
            f"💎 Premium: {'Active' if account['premium'] else 'Free'}\n"
            f"🎁 Referrals: {account['referrals']}\n"
            f"📦 Storage: {get_storage_used(user_id)} bytes",
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )

    elif action == "premium":

        await query.edit_message_text(
            "💎 *PREMIUM PLAN*\n\n"
            "Premium features can be enabled by the admin.\n\n"
            "Contact admin for plan details.\n\n"
            "⚠️ No automatic payment system is configured.",
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )

    elif action == "contact":

        await query.edit_message_text(
            "📞 *CONTACT ADMIN*\n\n"
            f"Admin Telegram ID: `{ADMIN_ID}`\n\n"
            "Send your query to the administrator.",
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )

    elif action == "refer":

        bot_info = await context.bot.get_me()

        referral_link = (
            f"https://t.me/{bot_info.username}?start={user_id}"
        )

        await query.edit_message_text(
            "🎁 *REFER & EARN*\n\n"
            "Share your referral link with friends!\n\n"
            f"`{referral_link}`\n\n"
            "Referral count is tracked automatically.",
            parse_mode="Markdown",
            reply_markup=back_menu(),
        )


# =====================================================
# BACKUP SYSTEM
# =====================================================

async def backup_command(update, context):

    user_id = update.effective_user.id

    if not context.args:
        await update.message.reply_text(
            "Usage: /backup FILE_ID"
        )
        return

    try:
        bot_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid file ID.")
        return

    with get_db() as db:
        bot = db.execute("""
            SELECT * FROM bots
            WHERE id = ? AND user_id = ?
        """, (bot_id, user_id)).fetchone()

    if not bot:
        await update.message.reply_text("File not found.")
        return

    source = UPLOAD_DIR / bot["filename"]

    if not source.is_file():
        await update.message.reply_text("Original file is missing.")
        return

    backup_name = f"{user_id}_{uuid.uuid4().hex}.py"
    backup_path = BACKUP_DIR / backup_name

    try:
        shutil.copy2(source, backup_path)

        with get_db() as db:
            db.execute("""
                INSERT INTO backups
                (user_id, bot_id, filename, created)
                VALUES (?, ?, ?, ?)
            """, (
                user_id,
                bot_id,
                backup_name,
                datetime.now(timezone.utc).isoformat()
            ))

        await update.message.reply_text(
            "✅ Backup created successfully!"
        )

    except Exception:
        logger.exception("Backup failed")
        await update.message.reply_text("Backup failed.")


# =====================================================
# ADMIN PANEL
# =====================================================

def is_admin(user_id):
    return user_id == ADMIN_ID and ADMIN_ID != 0


async def admin_command(update, context):

    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied.")
        return

    keyboard = [
        [InlineKeyboardButton("📊 Global Statistics", callback_data="admin_stats")],
        [InlineKeyboardButton("👥 Total Users", callback_data="admin_users")],
        [InlineKeyboardButton("📂 Total Files", callback_data="admin_files")],
    ]

    await update.message.reply_text(
        "🛡️ *ADMIN PANEL*\n\nSelect an option:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def admin_callback(update, context):

    query = update.callback_query

    if not is_admin(query.from_user.id):
        await query.answer("Access denied!", show_alert=True)
        return

    await query.answer()

    with get_db() as db:

        users = db.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        bots = db.execute(
            "SELECT COUNT(*) FROM bots"
        ).fetchone()[0]

        backups = db.execute(
            "SELECT COUNT(*) FROM backups"
        ).fetchone()[0]

        storage = db.execute(
            "SELECT COALESCE(SUM(file_size), 0) FROM bots"
        ).fetchone()[0]

    if query.data == "admin_stats":
        text = (
            "📊 GLOBAL STATISTICS\n\n"
            f"👥 Users: {users}\n"
            f"📂 Files: {bots}\n"
            f"💾 Backups: {backups}\n"
            f"📦 Storage: {storage} bytes"
        )

    elif query.data == "admin_users":
        text = f"👥 Total registered users: {users}"

    elif query.data == "admin_files":
        text = f"📂 Total uploaded files: {bots}"

    else:
        return

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 Admin Panel", callback_data="admin_home")]
        ]),
    )


async def admin_home_callback(update, context):

    query = update.callback_query

    if not is_admin(query.from_user.id):
        await query.answer("Access denied!", show_alert=True)
        return

    await query.answer()

    keyboard = []

    if __name__ == '__main__':

    application = (

    Application.builder()

    .token(BOT_TOKEN)

    .build()

    )

    application.add_handler(

    CommandHandler("start", start)

    )

    application.run_polling()

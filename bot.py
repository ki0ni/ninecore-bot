import os
import time
import telebot
from telebot import types

# ================= НАСТРОЙКИ (ВПИШИ СВОИ ДАННЫЕ) =================
# Токен подтянется автоматически из поля "Bot Token" на Bothost.ru!
TOKEN = os.environ.get("8964567257:AAEe6zvuqYf-lCQ6m4eNa2-kK4EleywpWdQ") or os.environ.get("TOKEN") or "8964567257:AAEe6zvuqYf-lCQ6m4eNa2-kK4EleywpWdQ"

# Твой личный ID (только ты сможешь делать рассылку командой /send)
OWNER_ID = -1005970240034

# Список получателей тейков на модерацию (твой личный ID и ID админ-чата с минусом)
MOD_CHATS = [-1005970240034, -1005970240034]

# Куда публиковать после нажатия "✅ Опубликовать" (ID твоего закрытого канала)
PUBLIC_CHATS = [-1005952664360]

# Кулдаун на отправку тейков (в секундах)
COOLDOWN_SECONDS = 19
# ==================================================================

bot = telebot.TeleBot(TOKEN)
user_modes = {}
last_take_time = {}
waiting_broadcast = set()

# Файл для хранения базы пользователей для рассылки
USERS_FILE = "users.txt"

def save_user(user_id):
    users = get_all_users()
    if user_id not in users:
        with open(USERS_FILE, "a") as f:
            f.write(f"{user_id}\n")

def get_all_users():
    if not os.path.exists(USERS_FILE):
        return set()
    with open(USERS_FILE, "r") as f:
        return {int(line.strip()) for line in f if line.strip().isdigit()}

@bot.message_handler(commands=['id'])
def get_chat_id(message):
    bot.reply_to(
        message,
        f"ID этого чата: <code>{message.chat.id}</code>\nТвой личный ID: <code>{message.from_user.id}</code>",
        parse_mode="HTML"
    )

def get_main_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🎭 Тейк анонимно", "✍️ Тейк с подписью")
    return kb

def get_admin_kb(sender_id):
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("✅ Опубликовать", callback_data=f"app_{sender_id}"),
        types.InlineKeyboardButton("❌ Отклонить", callback_data=f"rej_{sender_id}")
    )
    return kb

@bot.message_handler(commands=['start'])
def cmd_start(message):
    if message.chat.type == 'private':
        save_user(message.from_user.id)
    user_modes.pop(message.from_user.id, None)
    waiting_broadcast.discard(message.from_user.id)

    text = (
        "<b>Привет! Это предложка канала NineCore 📡</b>\n\n"
        "Здесь ты можешь поделиться мнением, задать вопрос по технике "
        "или скинуть мемчик про железо.\n\n"
        "<b>Выбери формат отправки ниже:</b>\n"
        "🎭 <b>Тейк анонимно</b> — никто не узнает, кто автор\n"
        "✍️ <b>Тейк с подписью</b> — опубликуем с твоим ником"
    )
    bot.send_message(message.chat.id, text, reply_markup=get_main_kb(), parse_mode="HTML")

# ================= РАССЫЛКА ДЛЯ ВЛАДЕЛЬЦА (/send) =================
@bot.message_handler(commands=['send'])
def start_broadcast(message):
    if message.chat.type != 'private' or message.from_user.id != OWNER_ID:
        return

    users = get_all_users()
    waiting_broadcast.add(OWNER_ID)
    bot.send_message(
        message.chat.id,
        f"📢 <b>Режим рассылки включён!</b> (В базе сейчас: <b>{len(users)}</b> чел.)\n\n"
        "Отправь следующим сообщением рекламный пост (текст, фото или видео с подписью), "
        "и я разошлю его всем пользователям бота.\n\n"
        "<i>Для отмены напиши /cancel</i>",
        parse_mode="HTML"
    )

@bot.message_handler(commands=['cancel'])
def cancel_broadcast(message):
    if message.from_user.id in waiting_broadcast:
        waiting_broadcast.discard(message.from_user.id)
        bot.send_message(message.chat.id, "❌ Рассылка отменена.", reply_markup=get_main_kb())

@bot.message_handler(func=lambda m: m.from_user.id in waiting_broadcast and m.chat.type == 'private', content_types=['text', 'photo', 'video', 'animation', 'document'])
def process_broadcast(message):
    waiting_broadcast.discard(message.from_user.id)
    users = get_all_users()
    sent_count = 0
    failed_count = 0

    bot.send_message(message.chat.id, "⏳ Начинаю рассылку...")

    for uid in users:
        try:
            bot.copy_message(chat_id=uid, from_chat_id=message.chat.id, message_id=message.message_id)
            sent_count += 1
            time.sleep(0.05)  # Небольшая пауза, чтобы Telegram не заблокировал за спам
        except Exception:
            failed_count += 1

    bot.send_message(
        message.chat.id,
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"📨 Успешно доставлено: <b>{sent_count}</b>\n"
        f"🚫 Не доставлено (заблокировали бота): <b>{failed_count}</b>",
        reply_markup=get_main_kb(),
        parse_mode="HTML"
    )
# ==================================================================

@bot.message_handler(func=lambda m: m.text in ["🎭 Тейк анонимно", "✍️ Тейк с подписью"])
def choose_mode(message):
    user_id = message.from_user.id
    save_user(user_id)
    now = time.time()

    if user_id in last_take_time:
        elapsed = now - last_take_time[user_id]
        if elapsed < COOLDOWN_SECONDS:
            wait_sec = int(COOLDOWN_SECONDS - elapsed) + 1
            bot.send_message(
                message.chat.id,
                f"⏳ Подожди ещё <b>{wait_sec} сек.</b> перед отправкой следующего тейка.",
                parse_mode="HTML"
            )
            return

    is_anon = (message.text == "🎭 Тейк анонимно")
    user_modes[user_id] = is_anon
    mode_text = "анонимно 🎭" if is_anon else "с подписью ✍️"
    bot.send_message(
        message.chat.id,
        f"Отлично, отправляем <b>{mode_text}</b>.\n"
        "Напиши текст тейка или прикрепи фото/видео с подписью 👇",
        parse_mode="HTML"
    )

@bot.message_handler(content_types=['text', 'photo', 'video'])
def receive_take(message):
    if message.chat.type != 'private':
        return

    user_id = message.from_user.id
    save_user(user_id)

    if user_id not in user_modes:
        bot.send_message(message.chat.id, "Сначала выбери способ отправки в меню ниже 👇", reply_markup=get_main_kb())
        return

    last_take_time[user_id] = time.time()
    is_anon = user_modes.pop(user_id)
    user = message.from_user

    if is_anon:
        footer = "\n\n#тейк @nineecore_bot | NineCore"
    else:
        author = f"@{user.username}" if user.username else user.first_name
        footer = f"\n\n✍️ От: {author}\n#тейк @nineecore_bot | NineCore"

    for chat_id in set(MOD_CHATS):
        try:
            if message.content_type == 'text':
                bot.send_message(chat_id, f"{message.text}{footer}", reply_markup=get_admin_kb(user_id), parse_mode="HTML")
            elif message.content_type in ['photo', 'video']:
                caption = message.caption if message.caption else ""
                bot.copy_message(
                    chat_id=chat_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=f"{caption}{footer}",
                    reply_markup=get_admin_kb(user_id),
                    parse_mode="HTML"
                )
        except Exception as e:
            print(f"Ошибка отправки в {chat_id}: {e}")

    bot.send_message(
        message.chat.id,
        "📡 <b>Тейк принят!</b>\n"
        "Ожидайте публикации в течение 5 часов — если тейк не выложат, продублируйте его сюда ещё раз.",
        reply_markup=get_main_kb(),
        parse_mode="HTML"
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith(("app_", "rej_")))
def admin_decision(call):
    admin = call.from_user
    admin_name = f"@{admin.username}" if admin.username else admin.first_name
    msg = call.message
    action, sender_id_str = call.data.split("_")
    sender_id = int(sender_id_str)

    if action == "app":
        for target in set(PUBLIC_CHATS):
            try:
                bot.copy_message(chat_id=target, from_chat_id=msg.chat.id, message_id=msg.message_id)
            except Exception as e:
                print(f"Ошибка публикации в {target}: {e}")

        try:
            bot.send_message(sender_id, "✅ <b>Твой тейк одобрен и опубликован в канал NineCore!</b> 🎉", parse_mode="HTML")
        except Exception:
            pass

        if msg.content_type == 'text':
            bot.edit_message_text(f"{msg.text}\n\n✅ <b>Опубликовано</b> ({admin_name})", msg.chat.id, msg.message_id, parse_mode="HTML")
        else:
            bot.edit_message_caption(f"{msg.caption}\n\n✅ <b>Опубликовано</b> ({admin_name})", msg.chat.id, msg.message_id, parse_mode="HTML")
        bot.answer_callback_query(call.id, "Опубликовано!")

    elif action == "rej":
        try:
            bot.send_message(
                sender_id,
                "❌ <b>Твой тейк был отклонён.</b>\n"
                "📋 Причина: <i>Тейк не соответствует правилам.</i>",
                parse_mode="HTML"
            )
        except Exception as e:
            print(f"Ошибка уведомления {sender_id}: {e}")

        status_line = f"\n\n❌ <b>Отклонено</b> ({admin_name}) — <i>Тейк не соответствует правилам</i>"
        if msg.content_type == 'text':
            bot.edit_message_text(f"{msg.text}{status_line}", msg.chat.id, msg.message_id, parse_mode="HTML")
        else:
            bot.edit_message_caption(f"{msg.caption}{status_line}", msg.chat.id, msg.message_id, parse_mode="HTML")

        bot.answer_callback_query(call.id, "Отклонено! Уведомление отправлено автору.")

print("Бот NineCore запущен!")
bot.infinity_polling(skip_pending=True)

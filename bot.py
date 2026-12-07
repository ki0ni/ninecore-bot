import os
import time
import html
import threading
import telebot
from telebot import types
from telebot.apihelper import ApiTelegramException

# ================= НАСТРОЙКИ =================
# Токен берётся из переменной BOT_TOKEN (поле "Bot Token" на Bothost.ru).
# Запасной вариант вписан ниже, но после того как ты показал токен в чате,
# лучше перевыпустить его в @BotFather (/revoke) и задать новый через переменную.
TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TOKEN")
    or "8964567257:AAEe6zvuqYf-lCQ6m4eNa2-kK4EleywpWdQ"
)

# Необязательно. Команда /send (рассылка) работает для админов админ-группы,
# так что личный ID вписывать не нужно. Если хочешь получать тейки ещё и в личку,
# впиши сюда свой личный ID (положительное число, узнать через /id в личке с ботом).
OWNER_ID = 0

# Админ-группа, куда приходят тейки на модерацию
ADMIN_GROUP_ID = -1005970240034

# Куда приходят тейки на модерацию (+ личка владельца, если OWNER_ID задан)
MOD_CHATS = [ADMIN_GROUP_ID] + ([OWNER_ID] if OWNER_ID > 0 else [])

# Куда публиковать после "✅ Опубликовать"
PUBLIC_CHATS = [-1005952664360]

# Кулдаун на отправку тейков (в секундах)
COOLDOWN_SECONDS = 19

# Лимиты Telegram
TEXT_LIMIT = 3500      # запас под ответ админа и статус
CAPTION_LIMIT = 1024
# =============================================

bot = telebot.TeleBot(TOKEN)
BOT_ID = bot.get_me().id

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_FILE = os.path.join(BASE_DIR, "users.txt")

user_modes = {}          # user_id -> True (анонимно) / False (с подписью)
last_take_time = {}      # user_id -> время последнего тейка
seen_albums = {}         # user_id -> media_group_id (чтобы не дублить альбомы)
waiting_broadcast = set()
processed_takes = set()  # ключи уже обработанных тейков
processed_lock = threading.Lock()

users_lock = threading.Lock()


# ================= ПОЛЬЗОВАТЕЛИ =================
def load_users():
    if not os.path.exists(USERS_FILE):
        return set()
    with open(USERS_FILE, "r") as f:
        return {int(line.strip()) for line in f if line.strip().lstrip("-").isdigit()}


USERS = load_users()


def save_user(user_id):
    with users_lock:
        if user_id in USERS:
            return
        USERS.add(user_id)
        try:
            with open(USERS_FILE, "a") as f:
                f.write(f"{user_id}\n")
        except Exception as e:
            print(f"Не удалось записать users.txt: {e}")


# ================= ВСПОМОГАТЕЛЬНОЕ =================
def get_main_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🎭 Тейк анонимно", "✍️ Тейк с подписью")
    return kb


def get_admin_kb(key):
    """key = '<sender_id>_<id исходного сообщения>'"""
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("✅ Опубликовать", callback_data=f"app_{key}"),
        types.InlineKeyboardButton("❌ Отклонить", callback_data=f"rej_{key}"),
    )
    return kb


def find_take_key(replied):
    """Достаёт key из кнопки модерации у сообщения, либо None."""
    markup = getattr(replied, "reply_markup", None)
    if not markup or not getattr(markup, "keyboard", None):
        return None
    for row in markup.keyboard:
        for btn in row:
            if btn.callback_data and btn.callback_data.startswith("app_"):
                return btn.callback_data[4:]
    return None


def is_admin_in(chat, user_id):
    """Админ ли пользователь в чате модерации."""
    if chat.type == "private":
        return OWNER_ID > 0 and user_id == OWNER_ID
    try:
        member = bot.get_chat_member(chat.id, user_id)
        return member.status in ("administrator", "creator")
    except Exception as e:
        print(f"Не удалось проверить админа {user_id}: {e}")
        return False


def is_owner(user_id):
    """Владелец: OWNER_ID или админ/создатель админ-группы."""
    if OWNER_ID > 0 and user_id == OWNER_ID:
        return True
    try:
        member = bot.get_chat_member(ADMIN_GROUP_ID, user_id)
        return member.status in ("administrator", "creator")
    except Exception:
        return False


def user_name(user):
    return f"@{user.username}" if user.username else (user.first_name or "аноним")


# ================= /id =================
@bot.message_handler(commands=["id"])
def get_chat_id(message):
    bot.reply_to(
        message,
        f"ID этого чата: <code>{message.chat.id}</code>\n"
        f"Твой личный ID: <code>{message.from_user.id}</code>",
        parse_mode="HTML",
    )


# ================= /start =================
@bot.message_handler(commands=["start"])
def cmd_start(message):
    if message.chat.type == "private":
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


# ================= РАССЫЛКА (/send) =================
@bot.message_handler(commands=["send"])
def start_broadcast(message):
    if message.chat.type != "private":
        return

    if not is_owner(message.from_user.id):
        return

    waiting_broadcast.add(message.from_user.id)
    bot.send_message(
        message.chat.id,
        f"📢 <b>Режим рассылки включён!</b> (В базе сейчас: <b>{len(USERS)}</b> чел.)\n\n"
        "Отправь следующим сообщением рекламный пост (текст, фото или видео с подписью), "
        "и я разошлю его всем пользователям бота.\n\n"
        "<i>Для отмены напиши /cancel</i>",
        parse_mode="HTML",
    )


@bot.message_handler(commands=["cancel"])
def cancel_broadcast(message):
    if message.from_user.id in waiting_broadcast:
        waiting_broadcast.discard(message.from_user.id)
        bot.send_message(message.chat.id, "❌ Рассылка отменена.", reply_markup=get_main_kb())


@bot.message_handler(
    func=lambda m: m.from_user.id in waiting_broadcast and m.chat.type == "private",
    content_types=["text", "photo", "video", "animation", "document"],
)
def process_broadcast(message):
    waiting_broadcast.discard(message.from_user.id)
    with users_lock:
        users = list(USERS)
    sent_count = 0
    failed_count = 0

    bot.send_message(message.chat.id, "⏳ Начинаю рассылку...")

    for uid in users:
        for attempt in range(3):
            try:
                bot.copy_message(chat_id=uid, from_chat_id=message.chat.id, message_id=message.message_id)
                sent_count += 1
                break
            except ApiTelegramException as e:
                if e.error_code == 429:
                    retry = 5
                    try:
                        retry = int(e.result_json.get("parameters", {}).get("retry_after", 5))
                    except Exception:
                        pass
                    time.sleep(retry + 1)
                    continue
                failed_count += 1
                break
            except Exception:
                failed_count += 1
                break
        else:
            failed_count += 1
        time.sleep(0.05)

    bot.send_message(
        message.chat.id,
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"📨 Успешно доставлено: <b>{sent_count}</b>\n"
        f"🚫 Не доставлено (заблокировали бота и т.п.): <b>{failed_count}</b>",
        reply_markup=get_main_kb(),
        parse_mode="HTML",
    )


# ================= ОТВЕТ АДМИНА НА ТЕЙК ПЕРЕД ПУБЛИКАЦИЕЙ =================
def _is_admin_reply(m):
    if not (m.reply_to_message and m.chat.id in MOD_CHATS and m.content_type == "text"):
        return False
    if m.text.startswith("/"):
        return False
    r = m.reply_to_message
    if not r.from_user or r.from_user.id != BOT_ID:
        return False
    return find_take_key(r) is not None


@bot.message_handler(func=_is_admin_reply, content_types=["text"])
def attach_admin_reply(message):
    if not is_admin_in(message.chat, message.from_user.id):
        return

    replied = message.reply_to_message
    key = find_take_key(replied)
    if key is None:
        return

    admin_comment = f"\n\n💬 <b>Ответ админа:</b>\n<blockquote>{html.escape(message.text)}</blockquote>"
    kb = get_admin_kb(key)

    try:
        if replied.content_type == "text":
            bot.edit_message_text(
                f"{replied.html_text}{admin_comment}",
                replied.chat.id,
                replied.message_id,
                reply_markup=kb,
                parse_mode="HTML",
            )
        elif replied.content_type in ("photo", "video"):
            bot.edit_message_caption(
                f"{replied.html_caption or ''}{admin_comment}",
                replied.chat.id,
                replied.message_id,
                reply_markup=kb,
                parse_mode="HTML",
            )
        else:
            return
        bot.reply_to(message, "✅ Ответ прикреплён к тейку! Теперь можно нажимать «✅ Опубликовать».")
    except Exception as e:
        bot.reply_to(message, f"⚠️ Не удалось прикрепить ответ (возможно, слишком длинный текст): {e}")


# ================= ВЫБОР РЕЖИМА =================
@bot.message_handler(
    func=lambda m: m.chat.type == "private" and m.text in ["🎭 Тейк анонимно", "✍️ Тейк с подписью"]
)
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
                parse_mode="HTML",
            )
            return

    is_anon = message.text == "🎭 Тейк анонимно"
    user_modes[user_id] = is_anon
    mode_text = "анонимно 🎭" if is_anon else "с подписью ✍️"
    bot.send_message(
        message.chat.id,
        f"Отлично, отправляем <b>{mode_text}</b>.\n"
        "Напиши текст тейка или прикрепи фото/видео с подписью 👇",
        parse_mode="HTML",
    )


# ================= ПРИЁМ ТЕЙКА =================
@bot.message_handler(
    func=lambda m: m.chat.type == "private",
    content_types=["text", "photo", "video"],
)
def receive_take(message):
    user = message.from_user
    user_id = user.id
    save_user(user_id)

    # Альбом: принимаем только первое сообщение, остальные молча пропускаем
    gid = message.media_group_id
    if gid:
        if seen_albums.get(user_id) == gid:
            return
        seen_albums[user_id] = gid

    if user_id not in user_modes:
        bot.send_message(message.chat.id, "Сначала выбери способ отправки в меню ниже 👇", reply_markup=get_main_kb())
        return

    is_anon = user_modes[user_id]

    if is_anon:
        footer_plain = "\n\n#тейк @nineecore_bot | NineCore"
        footer_html = footer_plain
    else:
        author = user_name(user)
        footer_plain = f"\n\n✍️ От: {author}\n#тейк @nineecore_bot | NineCore"
        footer_html = f"\n\n✍️ От: {html.escape(author)}\n#тейк @nineecore_bot | NineCore"

    is_text = message.content_type == "text"
    raw = (message.text if is_text else message.caption) or ""
    limit = TEXT_LIMIT if is_text else CAPTION_LIMIT
    if len(raw) + len(footer_plain) > limit:
        bot.send_message(
            message.chat.id,
            f"⚠️ Слишком длинно. Максимум — примерно <b>{limit - len(footer_plain)}</b> символов "
            f"(у тебя {len(raw)}). Сократи и отправь снова 👇",
            parse_mode="HTML",
        )
        return

    body_html = (message.html_text if is_text else message.html_caption) or ""
    full_html = f"{body_html}{footer_html}"
    key = f"{user_id}_{message.message_id}"

    delivered = 0
    for chat_id in set(MOD_CHATS):
        try:
            if is_text:
                bot.send_message(chat_id, full_html, reply_markup=get_admin_kb(key), parse_mode="HTML")
            else:
                bot.copy_message(
                    chat_id=chat_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=full_html,
                    parse_mode="HTML",
                    reply_markup=get_admin_kb(key),
                )
            delivered += 1
        except Exception as e:
            print(f"Ошибка отправки в {chat_id}: {e}")

    if delivered == 0:
        bot.send_message(
            message.chat.id,
            "⚠️ Не получилось отправить тейк модераторам. Попробуй ещё раз чуть позже.",
            reply_markup=get_main_kb(),
        )
        return

    user_modes.pop(user_id, None)
    last_take_time[user_id] = time.time()

    bot.send_message(
        message.chat.id,
        "📡 <b>Тейк принят!</b>\n"
        "Ожидайте публикации в течение 5 часов — если тейк не выложат, продублируйте его сюда ещё раз.",
        reply_markup=get_main_kb(),
        parse_mode="HTML",
    )


# ================= НЕПОДДЕРЖИВАЕМЫЕ ТИПЫ =================
@bot.message_handler(
    func=lambda m: m.chat.type == "private",
    content_types=["voice", "audio", "document", "sticker", "video_note", "animation",
                   "location", "contact", "poll"],
)
def unsupported(message):
    bot.send_message(
        message.chat.id,
        "Поддерживаются только текст, фото и видео 🙂",
        reply_markup=get_main_kb(),
    )


# ================= РЕШЕНИЕ АДМИНА =================
@bot.callback_query_handler(func=lambda call: call.data and call.data.startswith(("app_", "rej_")))
def admin_decision(call):
    msg = call.message

    if not is_admin_in(msg.chat, call.from_user.id):
        bot.answer_callback_query(call.id, "Только для админов.", show_alert=True)
        return

    try:
        action, key = call.data.split("_", 1)
        sender_id = int(key.split("_")[0])
    except Exception:
        bot.answer_callback_query(call.id, "Некорректные данные кнопки.")
        return

    # Защита от двойной обработки (в т.ч. из разных чатов модерации)
    with processed_lock:
        if key in processed_takes:
            already = True
        else:
            already = False
            processed_takes.add(key)

    if already:
        bot.answer_callback_query(call.id, "Этот тейк уже обработан.", show_alert=True)
        try:
            bot.edit_message_reply_markup(msg.chat.id, msg.message_id, reply_markup=None)
        except Exception:
            pass
        return

    admin_name = html.escape(user_name(call.from_user))

    if action == "app":
        ok = 0
        for target in set(PUBLIC_CHATS):
            try:
                bot.copy_message(chat_id=target, from_chat_id=msg.chat.id, message_id=msg.message_id)
                ok += 1
            except Exception as e:
                print(f"Ошибка публикации в {target}: {e}")

        if ok == 0:
            with processed_lock:
                processed_takes.discard(key)
            bot.answer_callback_query(
                call.id,
                "Не удалось опубликовать. Проверь, что бот админ канала и может писать.",
                show_alert=True,
            )
            return

        try:
            bot.send_message(
                sender_id,
                "✅ <b>Твой тейк одобрен и опубликован в канал NineCore!</b> 🎉",
                parse_mode="HTML",
            )
        except Exception:
            pass

        status_line = f"\n\n✅ Опубликовано ({admin_name})"
        answer_text = "Опубликовано!"
    else:
        try:
            bot.send_message(
                sender_id,
                "❌ Твой тейк был отклонён.\n📋 Причина: Тейк не соответствует правилам.",
            )
        except Exception as e:
            print(f"Ошибка уведомления {sender_id}: {e}")

        status_line = f"\n\n❌ Отклонено ({admin_name}) — Тейк не соответствует правилам"
        answer_text = "Отклонено! Уведомление отправлено автору."

    try:
        if msg.content_type == "text":
            bot.edit_message_text(
                f"{msg.html_text or ''}{status_line}",
                msg.chat.id,
                msg.message_id,
                parse_mode="HTML",
            )
        else:
            bot.edit_message_caption(
                f"{msg.html_caption or ''}{status_line}",
                msg.chat.id,
                msg.message_id,
                parse_mode="HTML",
            )
    except Exception as e:
        print(f"Не удалось обновить сообщение модерации: {e}")
        try:
            bot.edit_message_reply_markup(msg.chat.id, msg.message_id, reply_markup=None)
        except Exception:
            pass

    bot.answer_callback_query(call.id, answer_text)


print("Бот NineCore запущен!")
bot.infinity_polling(skip_pending=False, timeout=20, long_polling_timeout=20)

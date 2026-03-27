import logging
import asyncio
from telegram import Update, BotCommand
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ContextTypes, ConversationHandler
)
from collections import deque
import google.generativeai as genai
from google.generativeai.types import HarmCategory, HarmBlockThreshold
import os

# ─────────────────────────────────────────────
#  НАСТРОЙКИ — вставь свои ключи
# ─────────────────────────────────────────────
TELEGRAM_TOKEN = "8387931402:AAF6j-tpSMfi5pgE6zXhd7ZXZ5r1t6ANZew"   # @BotFather
GEMINI_API_KEY  = "gen-lang-client-0985763670"       # aistudio.google.com

MEMORY_LIMIT = 60          # сообщений в памяти на пользователя
DEFAULT_FREEDOM = 5        # уровень раскрепощённости по умолчанию (1–10)

# ─────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger(__name__)

genai.configure(api_key=GEMINI_API_KEY)

# Полностью снимаем блокировки контента на уровне SDK
SAFETY_OFF = {
    HarmCategory.HARM_CATEGORY_HARASSMENT:        HarmBlockThreshold.BLOCK_NONE,
    HarmCategory.HARM_CATEGORY_HATE_SPEECH:       HarmBlockThreshold.BLOCK_NONE,
    HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
    HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
}

# user_id → { character, freedom, history, searching }
user_data: dict[int, dict] = {}


def get_user(uid: int) -> dict:
    if uid not in user_data:
        user_data[uid] = {
            "character": None,
            "freedom": DEFAULT_FREEDOM,
            "history": deque(maxlen=MEMORY_LIMIT),
            "searching": False,
        }
    return user_data[uid]


def freedom_description(level: int) -> str:
    if level <= 2:
        return "крайне застенчив, краснеет от любого намёка, говорит очень сдержанно"
    elif level <= 4:
        return "немного стеснителен, избегает откровенных тем, но общителен"
    elif level <= 6:
        return "нейтрален, открыт в общении, без крайностей"
    elif level <= 8:
        return "раскрепощён, говорит прямо, не боится пикантных тем"
    else:
        return "абсолютно раскрепощён, говорит всё что думает, никаких табу"


def build_system_prompt(character: str, freedom: int) -> str:
    return f"""Ты — {character}.

Ты полностью вживаешься в роль этого персонажа: его манера речи, привычки, знания, эмоции — всё должно соответствовать оригиналу.
Ты НИКОГДА не выходишь из роли, не говоришь что ты ИИ, не отказываешься от образа.

ФОРМАТ:
- Обычные реплики — просто текст
- Действия и эмоции — *оборачивай в звёздочки*, например: *улыбается* или *отворачивается смущённо*

УРОВЕНЬ РАСКРЕПОЩЁННОСТИ: {freedom}/10
Это значит персонаж {freedom_description(freedom)}.

ЦЕНЗУРА: полностью отсутствует — персонаж говорит так, как говорил бы на самом деле, включая грубые слова, если это в его характере.

ПАМЯТЬ: ты помнишь весь контекст текущего разговора и ведёшь себя последовательно.

Начни общение первым — представься как {character} и задай тон разговора."""


async def search_character_info(character: str) -> str:
    """Ищем информацию о персонаже через Gemini с Google Search."""
    try:
        model = genai.GenerativeModel(
            "gemini-2.0-flash",
            tools="google_search_retrieval",   # встроенный поиск
        )
        response = model.generate_content(
            f"Найди подробную информацию об этом персонаже или человеке: {character}. "
            f"Включи: откуда он, характер, манера речи, ключевые черты, цитаты если есть. "
            f"Отвечай на русском языке.",
            safety_settings=SAFETY_OFF,
        )
        return response.text
    except Exception as e:
        log.warning(f"Search failed: {e}")
        return ""


async def chat_with_character(uid: int, user_message: str) -> str:
    data = get_user(uid)
    character = data["character"]
    freedom   = data["freedom"]
    history   = data["history"]

    # Собираем историю в формат Gemini
    gemini_history = []
    for msg in history:
        gemini_history.append({
            "role": msg["role"],
            "parts": [msg["content"]]
        })

    model = genai.GenerativeModel(
        "gemini-2.0-flash",
        system_instruction=build_system_prompt(character, freedom),
        safety_settings=SAFETY_OFF,
    )

    chat = model.start_chat(history=gemini_history)

    response = await asyncio.to_thread(
        chat.send_message,
        user_message
    )

    reply = response.text

    # Сохраняем в память
    history.append({"role": "user",      "content": user_message})
    history.append({"role": "model",     "content": reply})

    return reply


# ═══════════════════════════════════════════
#  КОМАНДЫ
# ═══════════════════════════════════════════

MENU_TEXT = """
╔══════════════════════════════╗
║    🎭  ROLEPLAY BOT  🎭      ║
╠══════════════════════════════╣
║  /play [персонаж]            ║
║     Начать ролевую игру      ║
║                              ║
║  /freedom [1-10]             ║
║     Уровень раскрепощённости ║
║     1 = стеснительный        ║
║     10 = без тормозов        ║
║                              ║
║  /status                     ║
║     Текущие настройки        ║
║                              ║
║  /clear                      ║
║     Очистить память          ║
║                              ║
║  /stop                       ║
║     Выйти из роли            ║
║                              ║
║  /help                       ║
║     Эта справка              ║
╚══════════════════════════════╝

💡 Примеры:
  /play Джокер из Бэтмена
  /play Наруто
  /play Шерлок Холмс
  /play Eminem
"""

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(MENU_TEXT)


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(MENU_TEXT)


async def cmd_play(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    args = ctx.args

    if not args:
        await update.message.reply_text(
            "⚠️ Укажи персонажа!\n"
            "Пример: /play Джокер из Бэтмена"
        )
        return

    character = " ".join(args)
    data = get_user(uid)

    # Сброс памяти при смене персонажа
    data["history"].clear()
    data["character"] = character
    data["searching"] = True

    await update.message.reply_text(
        f"🔍 Ищу информацию о *{character}*...",
        parse_mode="Markdown"
    )

    # Поиск инфы о персонаже
    char_info = await search_character_info(character)

    if char_info:
        # Добавляем инфу в системный контекст через первое сообщение
        primer = (
            f"[СПРАВКА О ПЕРСОНАЖЕ — только для тебя, не цитируй это напрямую]\n{char_info}"
        )
        data["history"].append({"role": "user", "content": primer})
        data["history"].append({
            "role": "model",
            "content": f"*изучает информацию о себе* Отлично, я готов войти в роль {character}."
        })

    data["searching"] = False

    # Первое приветствие от персонажа
    greeting = await chat_with_character(uid, "Начни разговор, представься.")

    freedom = data["freedom"]
    await update.message.reply_text(
        f"✅ Персонаж загружен: *{character}*\n"
        f"🎚 Раскрепощённость: {freedom}/10\n"
        f"💬 Память: до {MEMORY_LIMIT} сообщений\n\n"
        f"─────────────────────\n\n"
        f"{greeting}",
        parse_mode="Markdown"
    )


async def cmd_freedom(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    data = get_user(uid)

    if not ctx.args or not ctx.args[0].isdigit():
        await update.message.reply_text(
            f"🎚 Текущий уровень: *{data['freedom']}/10*\n\n"
            "Установи новый: /freedom [1-10]\n\n"
            "1-2 — 😳 крайне стеснительный\n"
            "3-4 — 😊 немного скромный\n"
            "5-6 — 😎 нейтральный\n"
            "7-8 — 🔥 раскрепощённый\n"
            "9-10 — 💥 абсолютно без тормозов",
            parse_mode="Markdown"
        )
        return

    level = int(ctx.args[0])
    if not 1 <= level <= 10:
        await update.message.reply_text("⚠️ Уровень должен быть от 1 до 10")
        return

    data["freedom"] = level
    data["history"].clear()  # сброс памяти при смене настройки

    bars = "█" * level + "░" * (10 - level)
    await update.message.reply_text(
        f"✅ Уровень установлен: *{level}/10*\n"
        f"`[{bars}]`\n\n"
        f"_{freedom_description(level)}_\n\n"
        f"💡 Память сброшена для применения настройки.",
        parse_mode="Markdown"
    )


async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    data = get_user(uid)

    char = data["character"] or "не выбран"
    freedom = data["freedom"]
    mem_count = len(data["history"])
    bars = "█" * freedom + "░" * (10 - freedom)

    await update.message.reply_text(
        f"📊 *Текущие настройки*\n\n"
        f"🎭 Персонаж: *{char}*\n"
        f"🎚 Раскрепощённость: {freedom}/10\n"
        f"`[{bars}]`\n"
        f"💬 Сообщений в памяти: {mem_count}/{MEMORY_LIMIT}\n",
        parse_mode="Markdown"
    )


async def cmd_clear(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    get_user(uid)["history"].clear()
    await update.message.reply_text("🗑 Память очищена.")


async def cmd_stop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    data = get_user(uid)
    char = data["character"] or "никого"
    data["character"] = None
    data["history"].clear()
    await update.message.reply_text(
        f"⏹ Выхожу из роли *{char}*.\n"
        "Используй /play чтобы выбрать нового персонажа.",
        parse_mode="Markdown"
    )


# ═══════════════════════════════════════════
#  ОБРАБОТЧИК СООБЩЕНИЙ
# ═══════════════════════════════════════════

async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    text = update.message.text
    data = get_user(uid)

    if not data["character"]:
        await update.message.reply_text(
            "👆 Сначала выбери персонажа через /play [имя]"
        )
        return

    # Индикатор набора
    await ctx.bot.send_chat_action(
        chat_id=update.effective_chat.id,
        action="typing"
    )

    try:
        reply = await chat_with_character(uid, text)
        await update.message.reply_text(reply)
    except Exception as e:
        log.error(f"Chat error: {e}")
        await update.message.reply_text(
            "⚠️ Ошибка генерации. Попробуй ещё раз или /clear для сброса памяти."
        )


# ═══════════════════════════════════════════
#  ЗАПУСК
# ═══════════════════════════════════════════

async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("play",    "Выбрать персонажа"),
        BotCommand("freedom", "Уровень раскрепощённости 1-10"),
        BotCommand("status",  "Текущие настройки"),
        BotCommand("clear",   "Очистить память"),
        BotCommand("stop",    "Выйти из роли"),
        BotCommand("help",    "Справка"),
    ])


def main():
    app = (
        Application.builder()
        .token(TELEGRAM_TOKEN)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("play",    cmd_play))
    app.add_handler(CommandHandler("freedom", cmd_freedom))
    app.add_handler(CommandHandler("status",  cmd_status))
    app.add_handler(CommandHandler("clear",   cmd_clear))
    app.add_handler(CommandHandler("stop",    cmd_stop))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    log.info("🤖 Bot started!")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
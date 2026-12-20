# -*- coding: utf-8 -*-
"""
main.py — Telegram-бот «Приём заявок» на aiogram 3.x

Что умеет бот:
  1. Показывает главное меню с кнопками (заявка, услуги и цены, контакты).
  2. Шаг за шагом собирает заявку: услуга -> имя -> телефон -> комментарий.
  3. Показывает клиенту итог на проверку и после подтверждения
     мгновенно отправляет готовую заявку администратору.
  4. Сохраняет каждую заявку в базу SQLite (файл leads.db) и по команде /leads
     показывает администратору последние заявки, а по /stats — статистику.
  5. Под каждой заявкой у админа есть кнопки статуса («Принял в работу», «Выполнено»);
     при смене статуса клиент получает уведомление.

Запуск:  python main.py
"""

# =============================================================================
#  ИМПОРТЫ — подключаем всё, что понадобится боту
# =============================================================================

import asyncio                      # асинхронный запуск бота
import os                           # чтение значений из окружения (.env)
import logging                      # вывод логов в терминал (удобно для отладки)
import re                           # регулярные выражения — проверим номер телефона
from datetime import datetime, timedelta   # время заявки и расчёт периодов для статистики
from html import escape             # защита от «ломающего» HTML в тексте пользователей
from pathlib import Path            # путь к файлу .env рядом с main.py

import aiosqlite                    # асинхронная работа с базой данных SQLite
from dotenv import load_dotenv      # читает секреты из файла .env

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties   # настройки бота по умолчанию
from aiogram.enums import ParseMode                       # режим форматирования текста (HTML)
from aiogram.exceptions import TelegramAPIError           # ошибки Telegram API
from aiogram.filters import Command, CommandStart         # фильтры для команд
from aiogram.fsm.context import FSMContext                # «память» бота о шаге пользователя
from aiogram.fsm.state import State, StatesGroup          # описание шагов (состояний)
from aiogram.fsm.storage.memory import MemoryStorage      # хранение состояний в оперативной памяти
from aiogram.types import (
    CallbackQuery,                  # нажатие на inline-кнопку
    InlineKeyboardMarkup,           # тип: клавиатура под сообщением
    KeyboardButton,                 # кнопка обычной клавиатуры (внизу экрана)
    Message,                        # обычное сообщение
    ReplyKeyboardMarkup,            # тип: обычная клавиатура внизу экрана
    ReplyKeyboardRemove,            # убрать обычную клавиатуру
)
from aiogram.utils.keyboard import InlineKeyboardBuilder  # удобный конструктор inline-кнопок


# =============================================================================
#  ЧАСТЬ 1. НАСТРОЙКИ — ЗДЕСЬ ВЫ МЕНЯЕТЕ ТОЛЬКО ЭТИ СТРОКИ
# =============================================================================

# Секреты (токен и ID админа) лежат НЕ в коде, а в файле .env рядом с main.py.
# Его содержимое должно быть таким (без кавычек и пробелов вокруг "="):
#     BOT_TOKEN=123456:ABC-ваш-токен
#     ADMIN_ID=123456789
# Токен получить: Telegram -> @BotFather -> /newbot
# Свой ID узнать: Telegram -> @userinfobot -> /start
# Можно указать и ID группового чата (он начинается с минуса, например -1001234567890).
load_dotenv(Path(__file__).parent / ".env")   # читаем .env, лежащий рядом с main.py

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

try:
    ADMIN_ID = int(os.getenv("ADMIN_ID", "0").strip())
except ValueError:
    ADMIN_ID = 0   # в .env указано не число — ниже бот сообщит об этом при запуске

# Файл базы данных. Создастся сам рядом с main.py при первом запуске.
DB_PATH = Path(__file__).parent / "leads.db"

# Название вашего бизнеса — подставится в приветствие.
BUSINESS_NAME = "Студия «Тишина»"

# Список услуг: "ключ": ("название на кнопке", "цена").
# Ключ — короткое латинское слово (оно прячется внутри кнопки), его не меняйте на русский.
# Замените названия и цены на свои — бот подстроится автоматически.
SERVICES = {
    "consult": ("💬 Консультация", "от 1 500 ₽"),
    "basic": ("🛠 Базовый пакет", "от 10 000 ₽"),
    "premium": ("⭐ Премиум-пакет", "от 30 000 ₽"),
    "custom": ("🧩 Индивидуальный проект", "по договорённости"),
}

# Текст раздела «Контакты».
CONTACTS_TEXT = (
    "📞 <b>Контакты</b>\n\n"
    "Телефон: +7 (900) 000-00-00\n"
    "Адрес: г. Москва, ул. Примерная, 1\n"
    "Время работы: ежедневно с 10:00 до 20:00"
)


# =============================================================================
#  ЧАСТЬ 2. РОУТЕР И СОСТОЯНИЯ (FSM)
# =============================================================================

# Роутер — «папка», в которую мы складываем все обработчики (хендлеры).
router = Router()


class OrderForm(StatesGroup):
    """
    Шаги заполнения заявки. Бот «помнит», на каком шаге сейчас пользователь,
    и в зависимости от этого понимает, как обработать его следующее сообщение.
    """
    service = State()   # шаг 1: выбор услуги
    name = State()      # шаг 2: ввод имени
    phone = State()     # шаг 3: ввод телефона
    comment = State()   # шаг 4: комментарий (можно пропустить)
    confirm = State()   # шаг 5: проверка и подтверждение


# =============================================================================
#  ЧАСТЬ 3. КЛАВИАТУРЫ (КНОПКИ)
# =============================================================================

def main_menu_kb() -> InlineKeyboardMarkup:
    """Главное меню: три кнопки под сообщением."""
    builder = InlineKeyboardBuilder()
    # callback_data — «секретное слово», которое придёт боту при нажатии кнопки
    builder.button(text="📝 Оставить заявку", callback_data="new_order")
    builder.button(text="💼 Услуги и цены", callback_data="services")
    builder.button(text="📞 Контакты", callback_data="contacts")
    builder.adjust(1)  # по одной кнопке в строке
    return builder.as_markup()


def services_kb() -> InlineKeyboardMarkup:
    """Кнопки выбора услуги (создаются автоматически из словаря SERVICES)."""
    builder = InlineKeyboardBuilder()
    for key, (title, price) in SERVICES.items():
        # Формат callback_data: "svc:ключ_услуги", например "svc:basic"
        builder.button(text=f"{title} — {price}", callback_data=f"svc:{key}")
    builder.button(text="❌ Отмена", callback_data="cancel")
    builder.adjust(1)
    return builder.as_markup()


def info_kb() -> InlineKeyboardMarkup:
    """Кнопки под разделами «Услуги» и «Контакты»."""
    builder = InlineKeyboardBuilder()
    builder.button(text="📝 Оставить заявку", callback_data="new_order")
    builder.button(text="⬅️ В меню", callback_data="menu")
    builder.adjust(1)
    return builder.as_markup()


def phone_kb() -> ReplyKeyboardMarkup:
    """Обычная клавиатура с кнопкой «Отправить мой номер» (Telegram сам подставит номер)."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Отправить мой номер", request_contact=True)]],
        resize_keyboard=True,          # сделать кнопку компактной
        one_time_keyboard=True,        # спрятать клавиатуру после нажатия
        input_field_placeholder="Или напишите номер вручную",
    )


def skip_comment_kb() -> InlineKeyboardMarkup:
    """Кнопки шага «Комментарий»: пропустить или отменить."""
    builder = InlineKeyboardBuilder()
    builder.button(text="⏭ Пропустить", callback_data="skip_comment")
    builder.button(text="❌ Отмена", callback_data="cancel")
    builder.adjust(1)
    return builder.as_markup()


def confirm_kb() -> InlineKeyboardMarkup:
    """Кнопки финального шага: отправить, заполнить заново или отменить."""
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Отправить заявку", callback_data="confirm_send")
    builder.button(text="✏️ Заполнить заново", callback_data="restart")
    builder.button(text="❌ Отмена", callback_data="cancel")
    builder.adjust(1)
    return builder.as_markup()


# =============================================================================
#  ЧАСТЬ 3.5. БАЗА ДАННЫХ (SQLite)
#  SQLite — это обычный файл (leads.db). Сервер ставить не нужно.
# =============================================================================

# Как показывать статус заявки админу (пока используется только "new",
# остальные пригодятся, когда добавим кнопки «Принял в работу»).
STATUS_LABELS = {
    "new": "🆕 новая",
    "in_work": "🔧 в работе",
    "done": "✅ выполнена",
}


async def init_db() -> None:
    """Создаёт файл базы и таблицу заявок, если их ещё нет (запускается при старте бота)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,  -- номер заявки (растёт сам)
                created_at  TEXT    NOT NULL,                   -- дата и время
                user_id     INTEGER NOT NULL,                   -- Telegram ID клиента
                username    TEXT,                               -- @username (может не быть)
                service     TEXT    NOT NULL,                   -- выбранная услуга
                name        TEXT    NOT NULL,                   -- имя клиента
                phone       TEXT    NOT NULL,                   -- телефон
                comment     TEXT,                               -- комментарий
                status      TEXT    NOT NULL DEFAULT 'new'      -- статус заявки
            )
            """
        )
        await db.commit()   # commit — «зафиксировать» изменения в файле


async def save_lead(user, data: dict) -> int:
    """Сохраняет заявку в базу и возвращает её номер."""
    async with aiosqlite.connect(DB_PATH) as db:
        # Знаки вопроса (?) — безопасная подстановка значений. Никогда не вставляйте
        # данные пользователя в SQL-запрос через f-строку: это дыра в безопасности.
        cursor = await db.execute(
            "INSERT INTO leads (created_at, user_id, username, service, name, phone, comment) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                user.id,
                user.username,
                data["service"],
                data["name"],
                data["phone"],
                data["comment"],
            ),
        )
        await db.commit()
        return cursor.lastrowid   # номер только что созданной заявки


async def get_last_leads(limit: int = 10) -> list:
    """Возвращает последние заявки (новые — сверху)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row   # позволяет обращаться к полям по имени: row["name"]
        cursor = await db.execute("SELECT * FROM leads ORDER BY id DESC LIMIT ?", (limit,))
        return await cursor.fetchall()


def format_leads(rows: list) -> str:
    """Превращает список заявок из базы в текст для сообщения админу."""
    if not rows:
        return "Пока заявок нет."

    lines = [f"📋 <b>Последние заявки ({len(rows)}):</b>\n"]
    for row in rows:
        created = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S").strftime("%d.%m.%Y %H:%M")
        status = STATUS_LABELS.get(row["status"], row["status"])
        comment = row["comment"] or "—"
        if len(comment) > 100:                 # обрезаем, чтобы сообщение не превысило лимит Telegram
            comment = comment[:100] + "…"
        lines.append(
            f"<b>№{row['id']}</b> · {created} · {status}\n"
            f"🛎 {escape(row['service'])}\n"
            f"👤 {escape(row['name'])} · {escape(row['phone'])}\n"
            f"💬 {escape(comment)}\n"
        )
    return "\n".join(lines)


# Порядок статусов: заявка может двигаться только вперёд (new -> in_work -> done).
STATUS_ORDER = {"new": 0, "in_work": 1, "done": 2}


async def get_lead(lead_id: int):
    """Возвращает одну заявку по номеру (или None, если такой нет)."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM leads WHERE id = ?", (lead_id,))
        return await cursor.fetchone()


async def set_status(lead_id: int, status: str) -> None:
    """Меняет статус заявки."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE leads SET status = ? WHERE id = ?", (status, lead_id))
        await db.commit()


async def get_stats() -> dict:
    """Считает статистику по заявкам: всего, за сегодня, за 7 дней, по статусам, топ услуг."""
    now = datetime.now()
    today = now.strftime("%Y-%m-%d 00:00:00")
    week_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")

    async with aiosqlite.connect(DB_PATH) as db:
        async def count(sql: str, params: tuple = ()) -> int:
            cursor = await db.execute(sql, params)
            row = await cursor.fetchone()
            return row[0]

        stats = {
            "total": await count("SELECT COUNT(*) FROM leads"),
            "today": await count("SELECT COUNT(*) FROM leads WHERE created_at >= ?", (today,)),
            "week": await count("SELECT COUNT(*) FROM leads WHERE created_at >= ?", (week_ago,)),
        }
        cursor = await db.execute("SELECT status, COUNT(*) FROM leads GROUP BY status")
        stats["by_status"] = dict(await cursor.fetchall())    # например {"new": 3, "done": 1}

        cursor = await db.execute(
            "SELECT service, COUNT(*) AS c FROM leads GROUP BY service ORDER BY c DESC LIMIT 3"
        )
        stats["top_services"] = await cursor.fetchall()
    return stats


def format_stats(stats: dict) -> str:
    """Превращает статистику в текст для администратора."""
    by_status = stats["by_status"]
    lines = [
        "📊 <b>Статистика заявок</b>\n",
        f"Всего: <b>{stats['total']}</b>",
        f"Сегодня: <b>{stats['today']}</b>",
        f"За 7 дней: <b>{stats['week']}</b>\n",
        "<b>По статусам:</b>",
    ]
    for key, label in STATUS_LABELS.items():
        lines.append(f"{label}: {by_status.get(key, 0)}")
    if stats["top_services"]:
        lines.append("\n<b>Популярные услуги:</b>")
        for service, count in stats["top_services"]:
            lines.append(f"{escape(service)} — {count}")
    return "\n".join(lines)


# =============================================================================
#  ЧАСТЬ 4. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# =============================================================================

def is_valid_phone(text: str) -> bool:
    """
    Простая проверка телефона: разрешены цифры, пробелы, +, -, скобки,
    а цифр должно быть от 10 до 15.
    """
    text = text.strip()
    if not re.fullmatch(r"[\d\s\-\+\(\)]+", text):
        return False
    digits = re.sub(r"\D", "", text)   # оставляем только цифры
    return 10 <= len(digits) <= 15


def build_summary(data: dict) -> str:
    """Собирает текст «проверьте вашу заявку» для клиента."""
    # escape() превращает символы < > & в безопасный вид, чтобы текст пользователя
    # не сломал HTML-разметку сообщения.
    return (
        "📋 <b>Проверьте вашу заявку:</b>\n\n"
        f"🛎 Услуга: {escape(data['service'])}\n"
        f"👤 Имя: {escape(data['name'])}\n"
        f"📱 Телефон: {escape(data['phone'])}\n"
        f"💬 Комментарий: {escape(data['comment'])}\n\n"
        "Всё верно?"
    )


def build_lead_card(row) -> str:
    """
    Карточка заявки для администратора. Собирается из строки базы,
    поэтому после смены статуса её можно пересобрать и обновить в чате.
    """
    created = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S").strftime("%d.%m.%Y %H:%M")
    status = STATUS_LABELS.get(row["status"], row["status"])
    username = f"@{row['username']}" if row["username"] else "нет"
    # Ссылка на профиль клиента: по ней админ откроет диалог, даже если нет @username
    user_link = f'<a href="tg://user?id={row["user_id"]}">открыть профиль</a>'

    return (
        f"🔔 <b>Заявка №{row['id']}</b>\n"
        f"Статус: <b>{status}</b>\n\n"
        f"🕒 Время: {created}\n"
        f"🛎 Услуга: {escape(row['service'])}\n"
        f"👤 Имя: {escape(row['name'])}\n"
        f"📱 Телефон: {escape(row['phone'])}\n"
        f"💬 Комментарий: {escape(row['comment'] or '—')}\n\n"
        f"Telegram: {user_link}\n"
        f"Username: {username}\n"
        f"ID: <code>{row['user_id']}</code>"
    )


def lead_kb(row) -> InlineKeyboardMarkup | None:
    """Кнопки под заявкой у администратора. Набор зависит от текущего статуса."""
    builder = InlineKeyboardBuilder()
    sizes = []   # сколько кнопок в каждой строке

    if row["status"] == "new":
        builder.button(text="🔧 Принял в работу", callback_data=f"st:in_work:{row['id']}")
        builder.button(text="✅ Выполнено", callback_data=f"st:done:{row['id']}")
        sizes.append(2)
    elif row["status"] == "in_work":
        builder.button(text="✅ Выполнено", callback_data=f"st:done:{row['id']}")
        sizes.append(1)

    # Кнопка-ссылка на чат с клиентом. Только если у клиента есть @username:
    # ссылка https://t.me/username работает всегда, в отличие от tg://user.
    if row["username"]:
        builder.button(text="💬 Написать клиенту", url=f"https://t.me/{row['username']}")
        sizes.append(1)

    if not sizes:
        return None   # заявка выполнена и написать нельзя — кнопок нет
    builder.adjust(*sizes)
    return builder.as_markup()


# Что отправляем клиенту, когда админ меняет статус заявки
CLIENT_NOTICES = {
    "in_work": "🔧 Ваша заявка №{id} принята в работу. Скоро с вами свяжутся.",
    "done": "✅ Ваша заявка №{id} выполнена. Спасибо, что выбрали нас!",
}


async def show_main_menu(message: Message) -> None:
    """Отправляет главное меню."""
    await message.answer(
        f"👋 Здравствуйте! Это бот компании <b>{escape(BUSINESS_NAME)}</b>.\n\n"
        "Здесь можно узнать об услугах и оставить заявку — "
        "мы свяжемся с вами в ближайшее время.\n\n"
        "Выберите действие:",
        reply_markup=main_menu_kb(),
    )


async def ask_service(message: Message, state: FSMContext) -> None:
    """Запускает заполнение заявки: переводит бота на шаг «выбор услуги»."""
    await state.set_state(OrderForm.service)
    await message.answer(
        "📝 <b>Оформляем заявку.</b>\n\nВыберите услугу:",
        reply_markup=services_kb(),
    )


async def show_confirm(message: Message, state: FSMContext, comment: str) -> None:
    """Сохраняет комментарий и показывает итог заявки на проверку."""
    await state.update_data(comment=comment)
    await state.set_state(OrderForm.confirm)
    data = await state.get_data()    # достаём всё, что пользователь успел ввести
    await message.answer(build_summary(data), reply_markup=confirm_kb())


async def save_phone(message: Message, state: FSMContext, phone: str) -> None:
    """Сохраняет телефон и переводит пользователя на шаг «комментарий»."""
    await state.update_data(phone=phone)
    await state.set_state(OrderForm.comment)
    # Обычную клавиатуру («Отправить мой номер») нужно убрать отдельным сообщением
    await message.answer("👌 Номер получен.", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        "Хотите добавить комментарий или пожелание? Напишите его сообщением "
        "или нажмите «Пропустить».",
        reply_markup=skip_comment_kb(),
    )


# =============================================================================
#  ЧАСТЬ 5. ОБРАБОТЧИКИ: КОМАНДЫ И ГЛАВНОЕ МЕНЮ
#  Важно: порядок обработчиков имеет значение — aiogram проверяет их сверху вниз.
# =============================================================================

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Команда /start: сбрасываем любые незаконченные шаги и показываем меню."""
    await state.clear()
    await show_main_menu(message)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    """Команда /cancel: отмена заполнения заявки на любом шаге."""
    if await state.get_state() is None:
        await message.answer("Сейчас нечего отменять 🙂", reply_markup=ReplyKeyboardRemove())
    else:
        await state.clear()
        await message.answer("Заявка отменена.", reply_markup=ReplyKeyboardRemove())
    await show_main_menu(message)


@router.message(Command("leads"))
async def cmd_leads(message: Message) -> None:
    """Команда /leads: последние 10 заявок из базы. Работает только для администратора."""
    # Проверяем и личный ID, и ID чата (на случай, если ADMIN_ID — это группа)
    if ADMIN_ID not in (message.from_user.id, message.chat.id):
        return   # посторонним бот не отвечает вообще
    rows = await get_last_leads(10)
    await message.answer(format_leads(rows))


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    """Команда /stats: статистика по заявкам. Только для администратора."""
    if ADMIN_ID not in (message.from_user.id, message.chat.id):
        return
    await message.answer(format_stats(await get_stats()))


@router.callback_query(F.data.startswith("st:"))
async def cb_change_status(callback: CallbackQuery, bot: Bot) -> None:
    """Админ нажал кнопку статуса под заявкой («Принял в работу» / «Выполнено»)."""
    # 1) Менять статусы может только администратор
    if ADMIN_ID not in (callback.from_user.id, callback.message.chat.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    # 2) Разбираем callback_data вида "st:in_work:15"
    try:
        _, new_status, lead_id_text = callback.data.split(":")
        lead_id = int(lead_id_text)
    except ValueError:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    if new_status not in CLIENT_NOTICES:
        await callback.answer("Неизвестный статус", show_alert=True)
        return

    # 3) Достаём заявку и проверяем, что статус движется только вперёд
    lead = await get_lead(lead_id)
    if lead is None:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    if STATUS_ORDER[new_status] <= STATUS_ORDER[lead["status"]]:
        await callback.answer("Статус уже обновлён")
        return

    # 4) Меняем статус в базе и обновляем карточку прямо в чате админа
    await set_status(lead_id, new_status)
    lead = await get_lead(lead_id)
    await callback.message.edit_text(build_lead_card(lead), reply_markup=lead_kb(lead))

    # 5) Сообщаем клиенту (если он не заблокировал бота)
    try:
        await bot.send_message(lead["user_id"], CLIENT_NOTICES[new_status].format(id=lead_id))
        await callback.answer("Статус обновлён, клиент уведомлён ✅")
    except TelegramAPIError as error:
        logging.warning("Не удалось уведомить клиента по заявке №%s: %s", lead_id, error)
        await callback.answer("Статус обновлён, но клиенту написать не удалось")


@router.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    """Кнопка «Отмена» (работает на любом шаге)."""
    await state.clear()
    await callback.message.edit_text("❌ Заявка отменена.")   # заодно убираем кнопки
    await show_main_menu(callback.message)
    await callback.answer()   # обязательно: убирает «часики» на кнопке


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, state: FSMContext) -> None:
    """Кнопка «В меню»."""
    await state.clear()
    await show_main_menu(callback.message)
    await callback.answer()


@router.callback_query(F.data == "services")
async def cb_services(callback: CallbackQuery) -> None:
    """Кнопка «Услуги и цены»: выводит прайс."""
    lines = ["💼 <b>Наши услуги и цены</b>\n"]
    for title, price in SERVICES.values():
        lines.append(f"{title} — <b>{price}</b>")
    await callback.message.answer("\n".join(lines), reply_markup=info_kb())
    await callback.answer()


@router.callback_query(F.data == "contacts")
async def cb_contacts(callback: CallbackQuery) -> None:
    """Кнопка «Контакты»."""
    await callback.message.answer(CONTACTS_TEXT, reply_markup=info_kb())
    await callback.answer()


@router.callback_query(F.data == "new_order")
async def cb_new_order(callback: CallbackQuery, state: FSMContext) -> None:
    """Кнопка «Оставить заявку»: запускаем сбор данных с первого шага."""
    await state.clear()
    await ask_service(callback.message, state)
    await callback.answer()


# =============================================================================
#  ЧАСТЬ 6. ОБРАБОТЧИКИ: ПОШАГОВЫЙ СБОР ЗАЯВКИ (FSM)
# =============================================================================

# ---------- Шаг 1. Выбор услуги ----------

@router.callback_query(OrderForm.service, F.data.startswith("svc:"))
async def step_service(callback: CallbackQuery, state: FSMContext) -> None:
    """Пользователь нажал на кнопку услуги."""
    key = callback.data.split(":", 1)[1]          # "svc:basic" -> "basic"
    if key not in SERVICES:
        await callback.answer("Такой услуги нет, попробуйте ещё раз.", show_alert=True)
        return

    title, _price = SERVICES[key]
    await state.update_data(service=title)         # запоминаем выбор
    await state.set_state(OrderForm.name)          # переходим на шаг «имя»

    # Превращаем сообщение с кнопками в короткую запись о выборе (кнопки исчезают)
    await callback.message.edit_text(f"✅ Услуга: <b>{title}</b>")
    await callback.message.answer(
        "Как к вам обращаться? Напишите ваше имя.\n\n(Отменить заявку: /cancel)"
    )
    await callback.answer()


@router.message(OrderForm.service)
async def step_service_wrong(message: Message) -> None:
    """Пользователь вместо нажатия на кнопку что-то написал."""
    await message.answer("Пожалуйста, выберите услугу кнопкой выше 👆")


# ---------- Шаг 2. Имя ----------

@router.message(OrderForm.name, F.text)
async def step_name(message: Message, state: FSMContext) -> None:
    """Пользователь прислал текст с именем."""
    name = message.text.strip()

    # Проверка: не команда и длина от 2 до 50 символов
    if name.startswith("/") or not (2 <= len(name) <= 50):
        await message.answer("Имя должно быть от 2 до 50 символов. Попробуйте ещё раз:")
        return

    await state.update_data(name=name)
    await state.set_state(OrderForm.phone)
    await message.answer(
        f"Приятно познакомиться, {escape(name)}! 🙂\n\n"
        "Оставьте номер телефона для связи: нажмите кнопку ниже "
        "или напишите номер вручную.",
        reply_markup=phone_kb(),
    )


@router.message(OrderForm.name)
async def step_name_wrong(message: Message) -> None:
    """Прислали не текст (стикер, фото и т.д.)."""
    await message.answer("Пожалуйста, напишите имя текстом.")


# ---------- Шаг 3. Телефон ----------

@router.message(OrderForm.phone, F.contact)
async def step_phone_contact(message: Message, state: FSMContext) -> None:
    """Пользователь нажал кнопку «Отправить мой номер» — Telegram прислал контакт."""
    await save_phone(message, state, message.contact.phone_number)


@router.message(OrderForm.phone, F.text)
async def step_phone_text(message: Message, state: FSMContext) -> None:
    """Пользователь написал номер вручную."""
    phone = message.text.strip()
    if not is_valid_phone(phone):
        await message.answer(
            "Не похоже на номер телефона 🤔\n"
            "Напишите в формате +7 900 123-45-67 или нажмите кнопку «Отправить мой номер»."
        )
        return
    await save_phone(message, state, phone)


@router.message(OrderForm.phone)
async def step_phone_wrong(message: Message) -> None:
    """Прислали что-то другое (фото, стикер...)."""
    await message.answer("Отправьте номер текстом или нажмите кнопку «Отправить мой номер».")


# ---------- Шаг 4. Комментарий ----------

@router.message(OrderForm.comment, F.text)
async def step_comment(message: Message, state: FSMContext) -> None:
    """Пользователь написал комментарий."""
    comment = message.text.strip()
    if len(comment) > 500:
        await message.answer("Комментарий слишком длинный (максимум 500 символов). Сократите, пожалуйста:")
        return
    await show_confirm(message, state, comment)


@router.callback_query(OrderForm.comment, F.data == "skip_comment")
async def step_comment_skip(callback: CallbackQuery, state: FSMContext) -> None:
    """Пользователь нажал «Пропустить»."""
    await callback.message.edit_reply_markup(reply_markup=None)   # убираем кнопки
    await show_confirm(callback.message, state, "—")
    await callback.answer()


@router.message(OrderForm.comment)
async def step_comment_wrong(message: Message) -> None:
    """Прислали не текст."""
    await message.answer("Напишите комментарий текстом или нажмите «Пропустить» 👆")


# ---------- Шаг 5. Подтверждение и отправка админу ----------

@router.callback_query(OrderForm.confirm, F.data == "confirm_send")
async def step_confirm(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """Пользователь подтвердил заявку — отправляем её администратору."""
    data = await state.get_data()

    # 1) СНАЧАЛА сохраняем заявку в базу — теперь она не потеряется, что бы ни случилось дальше
    try:
        lead_id = await save_lead(callback.from_user, data)
        lead = await get_lead(lead_id)   # читаем заявку обратно — карточка собирается из базы
    except Exception:
        logging.exception("Не удалось сохранить заявку в базу")
        await callback.answer(
            "Не удалось сохранить заявку. Попробуйте ещё раз чуть позже.",
            show_alert=True,
        )
        return   # клиент остаётся на этом шаге и может нажать кнопку ещё раз

    # 2) ЗАТЕМ мгновенно уведомляем администратора
    try:
        await bot.send_message(ADMIN_ID, build_lead_card(lead), reply_markup=lead_kb(lead))
    except TelegramAPIError as error:
        # Заявка уже в базе, поэтому клиенту ничего не мешает считать её принятой.
        # Админ увидит её по команде /leads. Повторно клиент не отправит — дублей не будет.
        logging.error("Заявка №%s сохранена, но уведомить админа не удалось: %s", lead_id, error)

    await state.clear()   # заявка принята — очищаем данные
    await callback.message.edit_text(
        f"✅ <b>Заявка №{lead_id} принята!</b>\n\n"
        "Спасибо! Мы свяжемся с вами в ближайшее время."
    )
    await show_main_menu(callback.message)
    await callback.answer()


@router.callback_query(OrderForm.confirm, F.data == "restart")
async def step_restart(callback: CallbackQuery, state: FSMContext) -> None:
    """Пользователь хочет заполнить заявку заново."""
    await state.clear()
    await callback.message.edit_text("🔄 Заполняем заново.")
    await ask_service(callback.message, state)
    await callback.answer()


@router.message(OrderForm.confirm)
async def step_confirm_wrong(message: Message) -> None:
    """На финальном шаге пользователь пишет текст вместо нажатия кнопки."""
    await message.answer("Пожалуйста, воспользуйтесь кнопками под заявкой 👆")


# =============================================================================
#  ЧАСТЬ 7. «ЗАПАСНЫЕ» ОБРАБОТЧИКИ — всегда в самом конце!
# =============================================================================

@router.callback_query()
async def cb_unknown(callback: CallbackQuery) -> None:
    """Нажали старую или неизвестную кнопку (например, из давнего сообщения)."""
    await callback.answer("Эта кнопка устарела. Нажмите /start", show_alert=True)


@router.message()
async def msg_unknown(message: Message) -> None:
    """Любое сообщение вне сценария заявки: возвращаем пользователя в меню."""
    await message.answer("Я вас не понял 🤔 Воспользуйтесь меню:", reply_markup=main_menu_kb())


# =============================================================================
#  ЧАСТЬ 8. ЗАПУСК БОТА
# =============================================================================

async def main() -> None:
    # Настраиваем вывод логов: время | уровень | сообщение
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

    # Защита от забытых настроек — бот подскажет, что нужно исправить
    if ":" not in BOT_TOKEN:
        raise SystemExit("❌ В файле .env нет BOT_TOKEN. Добавьте строку BOT_TOKEN=ваш_токен (получить: @BotFather).")
    if ADMIN_ID == 0:
        raise SystemExit("❌ В файле .env нет ADMIN_ID. Добавьте строку ADMIN_ID=ваш_числовой_id (узнать: @userinfobot).")

    # Создаём файл базы и таблицу заявок (если уже есть — ничего не меняется)
    await init_db()

    # Создаём бота. parse_mode=HTML — позволяет использовать <b>жирный</b> и другие теги.
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    # Диспетчер — «мозг», раздающий входящие события обработчикам.
    # MemoryStorage хранит состояния в памяти: при перезапуске бота незаконченные заявки сбросятся.
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    # Удаляем старый webhook и пропускаем сообщения, накопившиеся, пока бот был выключен
    await bot.delete_webhook(drop_pending_updates=True)

    # Сообщаем админу о запуске — заодно сразу проверяем, что ADMIN_ID указан верно
    try:
        await bot.send_message(ADMIN_ID, "✅ Бот запущен. Сюда будут приходить новые заявки.\nПоследние заявки: /leads\nСтатистика: /stats")
    except TelegramAPIError as error:
        logging.warning(
            "Не удалось написать админу (%s). Проверьте ADMIN_ID и "
            "убедитесь, что админ нажал /start у этого бота.", error
        )

    logging.info("Бот запущен и ждёт сообщений. Остановка: Ctrl+C")
    await dp.start_polling(bot)   # бесконечный цикл получения сообщений от Telegram


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот остановлен.")

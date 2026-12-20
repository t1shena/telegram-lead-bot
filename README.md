# Telegram-бот приёма заявок (aiogram 3)

Бот для малого бизнеса: клиент оставляет заявку в чате, администратор мгновенно получает её в Telegram,
а статусом заявки можно управлять прямо кнопками под сообщением.

## Что умеет

- Главное меню с кнопками: заявка, услуги и цены, контакты
- Пошаговый сбор заявки (FSM): услуга → имя → телефон → комментарий → подтверждение
- Проверка ввода: телефон, длина имени и комментария, нетекстовые сообщения
- Мгновенное уведомление администратору с карточкой заявки и ссылкой на клиента
- Хранение заявок в SQLite с нумерацией
- Кнопки статусов под заявкой («Принял в работу», «Выполнено»); клиент получает уведомление об изменении статуса
- Команды администратора: `/leads` — последние заявки, `/stats` — статистика (всего, сегодня, за 7 дней, по статусам, топ услуг)
- Доступ к командам и кнопкам статусов только у администратора
## Как это выглядит

### Сторона клиента

| 1. Главное меню | 2. Выбор услуги | 3. Имя и телефон |
|---|---|---|
| <img width="300" src="https://github.com/user-attachments/assets/4f4f0388-eb43-412d-8aad-46a7608c7c1b"> | <img width="300" src="https://github.com/user-attachments/assets/92b0e30f-596a-4811-857e-ca0a9e2a2585"> | <img width="300" src="https://github.com/user-attachments/assets/e60b8cd2-166e-47c5-a71f-bac451b528d4"> |

| 4. Проверка заявки | 5. Заявка принята | 6. Уведомление о статусе |
|---|---|---|
| <img width="300" src="https://github.com/user-attachments/assets/b739869a-91d5-488d-afaf-c06e4699e0f2"> | <img width="300" src="https://github.com/user-attachments/assets/af60f9ce-2099-4fde-9f93-9eb43adebf4a"> | <img width="300" src="https://github.com/user-attachments/assets/0c094da3-cfa4-4d2a-8ee6-a1ed1278a7ba"> |

### Сторона администратора

| 7. Новая заявка с кнопками | 8. Статус «в работе» |
|---|---|
| <img width="300" src="https://github.com/user-attachments/assets/33f81415-2646-4f69-8ac4-c25d9dd48d94"> | <img width="300" src="https://github.com/user-attachments/assets/d69f97e7-11e4-4e6f-a87c-e66864d75892"> |
## Стек

Python 3.10+, aiogram 3.x, aiosqlite, python-dotenv

## Запуск

1. Создайте бота у [@BotFather](https://t.me/BotFather) и получите токен. Свой ID можно узнать у [@userinfobot](https://t.me/userinfobot).
2. Установите зависимости:

   ```
   python -m venv .venv
   .venv\Scripts\activate        # Windows (на Linux/macOS: source .venv/bin/activate)
   pip install -r requirements.txt
   ```

3. Скопируйте `.env.example` в `.env` и впишите `BOT_TOKEN` и `ADMIN_ID`.
4. Запустите: `python main.py`

Администратор должен один раз нажать `/start` у бота, иначе Telegram не позволит боту писать ему первым.

## Настройка под бизнес

В начале `main.py` меняются название компании (`BUSINESS_NAME`), список услуг и цен (`SERVICES`) и текст контактов (`CONTACTS_TEXT`).

## Что можно доработать

Выгрузка заявок в Google Таблицы или CRM, рассылка клиентам, согласие на обработку персональных данных,
запись на время со слотами, ИИ-консультант, запуск на сервере 24/7.

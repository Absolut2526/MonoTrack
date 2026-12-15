# MonoTrack — Monobank + Telegram + Web Dashboard

Персональний трекер витрат Monobank із миттєвими сповіщеннями в Telegram та веб-дашбордом. Готовий до деплою на **Render**.

## 1. Отримай токени
1. **Monobank (`MONO_TOKEN`)**: перейди на [api.monobank.ua](https://api.monobank.ua/), відскануй QR-код у додатку Monobank і скопіюй персональний токен (доступ лише на читання).
2. **Telegram Bot (`TELEGRAM_BOT_TOKEN`)**: створи бота через `@BotFather` (`/newbot`) і скопіюй токен.
3. **Твій Chat ID (`TELEGRAM_CHAT_ID`)**: дізнайся свій числовий ID через `@userinfobot` (або напиши `/id` боту після запуску).
4. **Google Gemini (`GEMINI_API_KEY`)**: безкоштовний ключ для ШІ-аналітика на [aistudio.google.com](https://aistudio.google.com/apikey).

## 2. Деплой на Render
1. Завантаж папку `MonoTrack` у новий репозиторій на **GitHub**.
2. На [render.com](https://render.com) натисни **New + -> Blueprint** (або **Web Service**) і підключи цей репозиторій (`render.yaml` підтягнеться автоматично).
3. У розділі **Environment** додай змінні:
   - `MONO_TOKEN` — токен Monobank
   - `TELEGRAM_BOT_TOKEN` — токен Telegram-бота
   - `TELEGRAM_CHAT_ID` — твій числовий Chat ID
   - `DASHBOARD_KEY` — придумай пароль для входу на сайт (якщо використовував Blueprint, він згенерується сам — просто подивись його в Environment).
4. Після успішного деплою відкрий свій сайт `https://<твій-сервіс>.onrender.com`, введи `DASHBOARD_KEY` і натисни кнопку **⚡ Webhooks** у верхньому правому куті — це автоматично підпише і Monobank, і Telegram на твій Render URL.

## 3. Команди Telegram-бота
- `/balance` — баланс карток та банок
- `/today` — витрати за сьогодні
- `/week` — витрати за 7 днів
- `/month` — витрати за 30 днів
- `/top` — топ категорій за місяць

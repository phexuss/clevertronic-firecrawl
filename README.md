# Clevertronic Telegram-бот

Бот проверяет варианты iPhone 16 Pro Max в состоянии **Wie neu** через Firecrawl и отправляет подходящие предложения в Telegram фото-каруселью. По умолчанию он показывает варианты до **900 €** включительно. Автопроверка запускается раз в 6 часов.

## Запуск на VPS через Docker Compose

На VPS нужны Docker Engine и команда `docker compose`. Python на сервер устанавливать не требуется.

1. Скопируй проект на VPS. В папке проекта должны быть `Dockerfile`, `compose.yaml`, `requirements.txt` и оба файла `.py`.
2. Создай рядом файл `.env` на VPS. Перенеси туда значение `FIRECRAWL_API_KEY` и добавь токен Telegram-бота:

   ```env
   FIRECRAWL_API_KEY=твой_ключ_firecrawl
   TELEGRAM_BOT_TOKEN=твой_токен_от_BotFather
   TELEGRAM_CHAT_ID=
   CHECK_INTERVAL_MINUTES=360
   MAX_PRICE_EUR=900
   ```

   Если `.env` уже есть, сохрани существующий ключ Firecrawl и добавь остальные строки. Не загружай `.env` в Git: Compose передаёт его контейнеру при запуске, а `.dockerignore` не включает его в Docker-образ.

3. В каталоге проекта выполни:

   ```sh
   docker compose up -d --build
   ```

4. Открой личный чат с ботом и отправь `/start`. Если `TELEGRAM_CHAT_ID` пустой, этот чат станет владельцем бота.

Бот использует Telegram long polling, поэтому входящие порты на VPS открывать не нужно. Для получения обновлений серверу нужен исходящий доступ к Telegram и Firecrawl.

## Управление контейнером

```sh
# Смотреть работу и ошибки
docker compose logs -f bot

# Перезапустить после изменения настроек .env
docker compose up -d --force-recreate bot

# Остановить бот
docker compose down
```

Собранные данные и состояние бота хранятся в Docker volume `bot_data`. Перезапуск и `docker compose down` их не удаляют.

## Команды в Telegram

- `/check` — собрать предложения сейчас.
- `/offers` — показать последнюю подборку.
- `/status` — показать время проверки и настройки.
- `/interval 360` — изменить интервал, от 30 до 1440 минут.
- `/stop` и `/resume` — поставить уведомления на паузу или возобновить.

Чтобы изменить ценовой предел, поменяй `MAX_PRICE_EUR` в `.env` и пересоздай контейнер. Например, `MAX_PRICE_EUR=800`; значение `off` отключает предел. После изменения `compose.yaml`, Dockerfile или Python-кода используй `docker compose up -d --build`.

## Локальный запуск без Docker

```powershell
py -m pip install -r requirements.txt
py .\clevertronic_iphone16pm_bot.py
```

JSON-only парсер можно запустить отдельно:

```powershell
py .\clevertronic_iphone16pm.py --out .\data\iphone16pm.json
```

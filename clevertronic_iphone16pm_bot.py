#!/usr/bin/env python3
"""Private Telegram offer bot for Clevertronic iPhone 16 Pro Max listings."""

from __future__ import annotations

import concurrent.futures
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from firecrawl import Firecrawl

from clevertronic_iphone16pm import MODEL_URL, TARGET_GRADE, collect, load_local_env


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
SCRAPE_DATA_PATH = DATA_DIR / "iphone16pm_bot.json"
BOT_STATE_PATH = DATA_DIR / "telegram_bot_state.json"
DEFAULT_INTERVAL_MINUTES = 360
MAX_INTERVAL_MINUTES = 1440
MIN_INTERVAL_MINUTES = 30


class TelegramApiError(RuntimeError):
    pass


class TelegramApi:
    def __init__(self, token: str):
        self.base_url = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, payload: dict[str, Any] | None = None, timeout: int = 45) -> Any:
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                body_text = exc.read().decode("utf-8", errors="replace")
                details = json.loads(body_text).get("description", "request rejected")
            except Exception:
                details = f"HTTP {exc.code}"
            raise TelegramApiError(f"Telegram {method} failed: {details}") from None
        except urllib.error.URLError as exc:
            raise TelegramApiError(f"Cannot reach Telegram: {exc.reason}") from None

        if not result.get("ok"):
            raise TelegramApiError(f"Telegram {method} failed: {result.get('description', 'unknown error')}")
        return result.get("result")


def read_state() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    default = {
        "owner_chat_id": None,
        "enabled": True,
        "interval_minutes": DEFAULT_INTERVAL_MINUTES,
        "fingerprint": None,
        "last_offers": [],
        "last_check_at": None,
    }
    if not BOT_STATE_PATH.is_file():
        return default
    try:
        saved = json.loads(BOT_STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            default.update(saved)
    except (OSError, json.JSONDecodeError):
        print("[bot] Could not read the saved bot state; starting with defaults.", file=sys.stderr, flush=True)
    return default


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def exact_unit(record: dict[str, Any]) -> dict[str, Any] | None:
    details = record.get("interactive_details")
    if isinstance(details, dict):
        units = details.get("units")
        if isinstance(units, list) and units:
            return units[0]

    current_grade = str(record.get("current_grade_on_page") or "").casefold()
    if current_grade == TARGET_GRADE.casefold():
        for unit in record.get("unit_cards_before_wie_neu_selection") or []:
            if str(unit.get("condition") or "").casefold() == TARGET_GRADE.casefold():
                return unit
    return None


def offers_from_records(
    records: list[dict[str, Any]], max_price_eur: float | None
) -> list[dict[str, Any]]:
    offers_by_key: dict[str, dict[str, Any]] = {}
    for record in records:
        if record.get("error") or not record.get("available") or record.get("price_eur") is None:
            continue
        if max_price_eur is not None and float(record["price_eur"]) > max_price_eur:
            continue
        color = record.get("color") or "Цвет не указан"
        storage = record.get("storage") or "Память не указана"
        key = f"{color}|{storage}"
        unit = exact_unit(record) or {}
        battery = unit.get("battery_percent")
        if battery is not None:
            battery_text = f"{battery}% (конкретный экземпляр)"
        else:
            details = record.get("interactive_details")
            if isinstance(details, dict) and details.get("battery_option"):
                battery_text = str(details["battery_option"])
            else:
                active = next(
                    (item for item in record.get("battery_options_on_page", []) if item.get("active")),
                    None,
                )
                battery_text = active.get("label") if active else "не указано"

        offer = {
            "key": key,
            "product": "Apple iPhone 16 Pro Max",
            "color": color,
            "storage": storage,
            "condition": TARGET_GRADE,
            "price_eur": record["price_eur"],
            "battery": battery_text,
            "display_condition": unit.get("display_condition") or "не указано в карточке",
            "housing_condition": unit.get("housing_condition") or "не указано в карточке",
            "condition_description": record.get("condition_description"),
            "image_url": record.get("image_url"),
            "url": record.get("url") or MODEL_URL,
        }
        previous = offers_by_key.get(key)
        if previous is None or offer["price_eur"] < previous["price_eur"]:
            offers_by_key[key] = offer

    return sorted(offers_by_key.values(), key=lambda item: (item["price_eur"], item["color"], item["storage"]))


def price_text(value: Any) -> str:
    try:
        return f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"
    except (TypeError, ValueError):
        return "цена не указана"


def caption_for(offer: dict[str, Any], index: int, count: int, event: str | None) -> str:
    heading = f"<b>📱 {html.escape(offer['product'])}</b>"
    if event:
        heading += f"\n<i>{html.escape(event)}</i>"
    lines = [
        heading,
        "",
        f"🎨 Цвет: <b>{html.escape(str(offer['color']))}</b>",
        f"💾 Память: <b>{html.escape(str(offer['storage']))}</b>",
        f"🏷 Состояние: <b>{html.escape(str(offer['condition']))}</b>",
        f"💶 Цена: <b>{price_text(offer['price_eur'])}</b>",
        f"🔋 Аккумулятор: {html.escape(str(offer['battery']))}",
        f"🖥 Дисплей: {html.escape(str(offer['display_condition']))}",
        f"🛡 Корпус: {html.escape(str(offer['housing_condition']))}",
        "",
        f"{index + 1} / {count}",
    ]
    return "\n".join(lines)[:1024]


class OfferBot:
    def __init__(
        self,
        telegram: TelegramApi,
        firecrawl: Firecrawl,
        state: dict[str, Any],
        max_price_eur: float | None,
    ):
        self.telegram = telegram
        self.firecrawl = firecrawl
        self.state = state
        self.max_price_eur = max_price_eur
        self.owner_chat_id = state.get("owner_chat_id")
        self.sessions: dict[str, dict[str, Any]] = {}
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.future: concurrent.futures.Future[list[dict[str, Any]]] | None = None
        self.future_force_all = False
        interval = int(state.get("interval_minutes") or DEFAULT_INTERVAL_MINUTES)
        self.next_auto_check = time.monotonic() if self.owner_chat_id and state.get("enabled", True) else None

    def save_state(self) -> None:
        self.state["owner_chat_id"] = self.owner_chat_id
        write_json(BOT_STATE_PATH, self.state)

    def send_text(self, chat_id: int, text: str) -> None:
        self.telegram.call("sendMessage", {"chat_id": chat_id, "text": text})

    def keyboard(self, session_id: str, index: int, count: int, url: str) -> dict[str, Any]:
        rows = []
        if count > 1:
            rows.append(
                [
                    {"text": "◀️", "callback_data": f"c:{session_id}:p"},
                    {"text": f"{index + 1}/{count}", "callback_data": f"c:{session_id}:i"},
                    {"text": "▶️", "callback_data": f"c:{session_id}:n"},
                ]
            )
        rows.append([{"text": "🔗 Открыть на Clevertronic", "url": url}])
        return {"inline_keyboard": rows}

    def send_carousel(self, chat_id: int, offers: list[dict[str, Any]], event_by_key: dict[str, str] | None = None) -> None:
        if not offers:
            self.send_text(chat_id, "Пока нет доступных вариантов iPhone 16 Pro Max в состоянии «Wie neu».")
            return
        session_id = uuid.uuid4().hex[:8]
        session = {"offers": offers, "index": 0, "chat_id": chat_id, "event_by_key": event_by_key or {}}
        self.sessions[session_id] = session
        while len(self.sessions) > 20:
            self.sessions.pop(next(iter(self.sessions)))

        offer = offers[0]
        caption = caption_for(offer, 0, len(offers), session["event_by_key"].get(offer["key"]))
        payload = {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": "HTML",
            "reply_markup": self.keyboard(session_id, 0, len(offers), offer["url"]),
        }
        if offer.get("image_url"):
            try:
                self.telegram.call("sendPhoto", {**payload, "photo": offer["image_url"]})
                return
            except TelegramApiError as exc:
                print(f"[bot] Photo send failed; falling back to text: {exc}", file=sys.stderr, flush=True)
        self.telegram.call("sendMessage", {"chat_id": chat_id, "text": caption, "parse_mode": "HTML", "reply_markup": payload["reply_markup"]})

    def edit_carousel(self, callback: dict[str, Any]) -> None:
        callback_id = callback.get("id")
        data = str(callback.get("data") or "")
        parts = data.split(":", 2)
        if len(parts) != 3 or parts[0] != "c":
            if callback_id:
                self.telegram.call("answerCallbackQuery", {"callback_query_id": callback_id})
            return
        session = self.sessions.get(parts[1])
        message = callback.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        if not session or chat_id != session.get("chat_id"):
            if callback_id:
                self.telegram.call(
                    "answerCallbackQuery",
                    {"callback_query_id": callback_id, "text": "Запроси актуальную подборку командой /offers."},
                )
            return

        offers = session["offers"]
        index = session["index"]
        if parts[2] == "p":
            index = (index - 1) % len(offers)
        elif parts[2] == "n":
            index = (index + 1) % len(offers)
        session["index"] = index
        offer = offers[index]
        if callback_id:
            self.telegram.call("answerCallbackQuery", {"callback_query_id": callback_id})

        if message.get("photo") and offer.get("image_url"):
            media = {
                "type": "photo",
                "media": offer["image_url"],
                "caption": caption_for(
                    offer,
                    index,
                    len(offers),
                    session["event_by_key"].get(offer["key"]),
                ),
                "parse_mode": "HTML",
            }
            try:
                self.telegram.call(
                    "editMessageMedia",
                    {
                        "chat_id": chat_id,
                        "message_id": message.get("message_id"),
                        "media": media,
                        "reply_markup": self.keyboard(session_id=parts[1], index=index, count=len(offers), url=offer["url"]),
                    },
                )
                return
            except TelegramApiError as exc:
                print(f"[bot] Carousel edit failed: {exc}", file=sys.stderr, flush=True)

        caption = caption_for(offer, index, len(offers), session["event_by_key"].get(offer["key"]))
        if message.get("photo"):
            self.telegram.call(
                "editMessageCaption",
                {
                    "chat_id": chat_id,
                    "message_id": message.get("message_id"),
                    "caption": caption,
                    "parse_mode": "HTML",
                    "reply_markup": self.keyboard(parts[1], index, len(offers), offer["url"]),
                },
            )
        else:
            self.telegram.call(
                "editMessageText",
                {
                    "chat_id": chat_id,
                    "message_id": message.get("message_id"),
                    "text": caption,
                    "parse_mode": "HTML",
                    "reply_markup": self.keyboard(parts[1], index, len(offers), offer["url"]),
                },
            )

    def scrape_offers(self) -> list[dict[str, Any]]:
        records = collect(self.firecrawl, max_pages=20, delay=1.0, with_details=True)
        payload = {
            "source": MODEL_URL,
            "condition_filter": TARGET_GRADE,
            "scraped_at_utc": datetime.now(timezone.utc).isoformat(),
            "variant_count": len(records),
            "variants": records,
        }
        write_json(SCRAPE_DATA_PATH, payload)
        return offers_from_records(records, self.max_price_eur)

    def begin_check(self, chat_id: int, force_all: bool) -> None:
        if self.future and not self.future.done():
            self.send_text(chat_id, "Проверка уже идёт — пришлю карточки, когда закончит.")
            return
        self.future_force_all = force_all
        self.future = self.executor.submit(self.scrape_offers)
        self.send_text(chat_id, "🔎 Проверяю Clevertronic через Firecrawl. Пришлю фото-карусель, когда сбор закончится.")

    def finish_check_if_ready(self) -> None:
        if not self.future or not self.future.done():
            return
        future = self.future
        self.future = None
        try:
            offers = future.result()
        except Exception as exc:
            print(f"[bot] Scrape failed: {exc}", file=sys.stderr, flush=True)
            if self.owner_chat_id:
                try:
                    self.send_text(self.owner_chat_id, f"Проверка не удалась: {html.escape(str(exc))}")
                except Exception as send_exc:
                    print(f"[bot] Could not send failure notice: {send_exc}", file=sys.stderr, flush=True)
            return

        old = self.state.get("fingerprint")
        current = {offer["key"]: offer["price_eur"] for offer in offers}
        event_by_key: dict[str, str] = {}
        if self.future_force_all or old is None:
            changed = offers
            for offer in changed:
                event_by_key[offer["key"]] = "Актуальные предложения"
        else:
            changed = []
            for offer in offers:
                previous_price = old.get(offer["key"])
                if previous_price is None:
                    changed.append(offer)
                    event_by_key[offer["key"]] = "🆕 Новый вариант"
                elif float(offer["price_eur"]) < float(previous_price):
                    changed.append(offer)
                    event_by_key[offer["key"]] = "📉 Цена снизилась"

        self.state["fingerprint"] = current
        self.state["last_offers"] = offers
        self.state["last_check_at"] = datetime.now(timezone.utc).isoformat()
        self.save_state()
        print(f"[bot] Scrape complete: {len(offers)} Wie neu offers.", flush=True)

        try:
            if self.owner_chat_id and changed:
                self.send_carousel(self.owner_chat_id, changed, event_by_key)
            elif self.owner_chat_id and self.future_force_all:
                self.send_text(self.owner_chat_id, "Не нашёл доступных вариантов в состоянии «Wie neu».")
            elif changed:
                print(f"[bot] {len(changed)} changed offers; waiting for /start owner chat.", flush=True)
        except Exception as exc:
            print(f"[bot] Could not deliver the carousel: {exc}", file=sys.stderr, flush=True)

    def handle_message(self, message: dict[str, Any]) -> None:
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if not chat_id:
            return
        text = str(message.get("text") or "").strip()
        command = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""
        if command not in {"/start", "/help", "/check", "/offers", "/status", "/stop", "/resume", "/interval"}:
            return

        if chat.get("type") != "private":
            self.send_text(chat_id, "Напиши мне в личные сообщения, чтобы пользоваться ботом.")
            return

        if command == "/start" and self.owner_chat_id is None:
            self.owner_chat_id = chat_id
            self.state["enabled"] = True
            self.save_state()
            self.send_text(
                chat_id,
                "Привет! Это твой Clevertronic-скраппер. Буду присылать iPhone 16 Pro Max в состоянии «Wie neu» фото-каруселью.\n\n"
                "Команды: /check — проверить сейчас, /offers — показать последнюю подборку, "
                "/status — статус, /stop и /resume — уведомления.",
            )
            self.next_auto_check = time.monotonic() + 2
            return

        if self.owner_chat_id is not None and int(chat_id) != int(self.owner_chat_id):
            self.send_text(chat_id, "Этот бот настроен для личного использования.")
            return

        if command == "/start" or command == "/help":
            self.send_text(
                chat_id,
                "📱 Clevertronic iPhone 16 Pro Max\n\n"
                "/check — собрать свежие предложения\n"
                "/offers — открыть последнюю фото-карусель\n"
                "/status — время проверки и интервал\n"
                "/interval 360 — интервал автопроверки в минутах\n"
                "/stop — пауза уведомлений\n"
                "/resume — возобновить уведомления",
            )
        elif command == "/check":
            self.begin_check(chat_id, force_all=True)
        elif command == "/offers":
            offers = self.state.get("last_offers") or []
            if offers:
                self.send_carousel(chat_id, offers)
            else:
                self.send_text(chat_id, "Подборки пока нет. Запускаю первую проверку.")
                self.begin_check(chat_id, force_all=True)
        elif command == "/status":
            last = self.state.get("last_check_at") or "ещё не проверял"
            enabled = "включены" if self.state.get("enabled", True) else "на паузе"
            count = len(self.state.get("last_offers") or [])
            self.send_text(
                chat_id,
                f"Автопроверка: {enabled}\nИнтервал: {self.state.get('interval_minutes', DEFAULT_INTERVAL_MINUTES)} мин.\n"
                f"Потолок цены: {price_text(self.max_price_eur) if self.max_price_eur is not None else 'без ограничения'}\n"
                f"Последняя проверка (UTC): {last}\nВариантов в подборке: {count}",
            )
        elif command == "/stop":
            self.state["enabled"] = False
            self.next_auto_check = None
            self.save_state()
            self.send_text(chat_id, "Автоуведомления на паузе. Ручная команда /check продолжит работать.")
        elif command == "/resume":
            self.state["enabled"] = True
            self.next_auto_check = time.monotonic() + 2
            self.save_state()
            self.send_text(chat_id, "Автоуведомления включены. Скоро проверю сайт.")
        elif command == "/interval":
            parts = text.split()
            if len(parts) < 2 or not parts[1].isdigit():
                self.send_text(chat_id, f"Используй /interval 360 (от {MIN_INTERVAL_MINUTES} до {MAX_INTERVAL_MINUTES} минут).")
                return
            interval = int(parts[1])
            if not MIN_INTERVAL_MINUTES <= interval <= MAX_INTERVAL_MINUTES:
                self.send_text(chat_id, f"Интервал должен быть от {MIN_INTERVAL_MINUTES} до {MAX_INTERVAL_MINUTES} минут.")
                return
            self.state["interval_minutes"] = interval
            self.next_auto_check = time.monotonic() + interval * 60
            self.save_state()
            self.send_text(chat_id, f"Ок, проверка каждые {interval} минут.")

    def handle_callback(self, callback: dict[str, Any]) -> None:
        message = callback.get("message") or {}
        user_id = (callback.get("from") or {}).get("id")
        if self.owner_chat_id is not None and int(user_id or -1) != int(self.owner_chat_id):
            query_id = callback.get("id")
            if query_id:
                self.telegram.call("answerCallbackQuery", {"callback_query_id": query_id, "text": "Это личная подборка."})
            return
        self.edit_carousel(callback)

    def run(self) -> None:
        offset: int | None = None
        print("[bot] Running. Send /start to the bot in Telegram.", flush=True)
        while True:
            try:
                self.finish_check_if_ready()
                if self.owner_chat_id and self.state.get("enabled", True):
                    if self.next_auto_check is None:
                        self.next_auto_check = time.monotonic() + 2
                    if time.monotonic() >= self.next_auto_check and not (self.future and not self.future.done()):
                        self.begin_check(int(self.owner_chat_id), force_all=self.state.get("fingerprint") is None)
                        minutes = int(self.state.get("interval_minutes") or DEFAULT_INTERVAL_MINUTES)
                        self.next_auto_check = time.monotonic() + minutes * 60
                payload: dict[str, Any] = {"timeout": 25, "allowed_updates": ["message", "callback_query"]}
                if offset is not None:
                    payload["offset"] = offset
                updates = self.telegram.call("getUpdates", payload, timeout=35) or []
                for update in updates:
                    offset = int(update["update_id"]) + 1
                    if update.get("message"):
                        self.handle_message(update["message"])
                    elif update.get("callback_query"):
                        self.handle_callback(update["callback_query"])
            except KeyboardInterrupt:
                print("\n[bot] Stopped.", flush=True)
                self.executor.shutdown(wait=False, cancel_futures=True)
                return
            except Exception as exc:
                print(f"[bot] Telegram polling error: {exc}", file=sys.stderr, flush=True)
                time.sleep(5)


def main() -> int:
    load_local_env()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("TELEGRAM_BOT_TOKEN is missing. Add it to .env; do not paste it into chat.", file=sys.stderr)
        return 2

    api_key = os.getenv("FIRECRAWL_API_KEY", "").strip()
    if api_key:
        print("[config] Firecrawl API key loaded from environment/.env.", flush=True)
    else:
        print("[config] FIRECRAWL_API_KEY not found; Firecrawl keyless limits may apply.", flush=True)

    state = read_state()
    configured_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if configured_chat:
        try:
            state["owner_chat_id"] = int(configured_chat)
        except ValueError:
            print("TELEGRAM_CHAT_ID must be a numeric private chat id.", file=sys.stderr)
            return 2
    interval = os.getenv("CHECK_INTERVAL_MINUTES", "").strip()
    if interval.isdigit():
        state["interval_minutes"] = min(MAX_INTERVAL_MINUTES, max(MIN_INTERVAL_MINUTES, int(interval)))

    raw_price_limit = os.getenv("MAX_PRICE_EUR", "900").strip()
    if raw_price_limit.casefold() in {"off", "none", "unlimited"}:
        max_price_eur = None
    else:
        try:
            max_price_eur = float(raw_price_limit)
            if max_price_eur <= 0:
                raise ValueError
        except ValueError:
            print("MAX_PRICE_EUR must be a positive number (for example 900) or 'off'.", file=sys.stderr)
            return 2

    client = Firecrawl(api_key=api_key) if api_key else Firecrawl()
    bot = OfferBot(TelegramApi(token), client, state, max_price_eur)
    try:
        bot.run()
    except KeyboardInterrupt:
        print("\n[bot] Stopped.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

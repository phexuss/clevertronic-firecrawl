# Clevertronic Telegram scraper bot

Private Telegram bot that checks the Clevertronic iPhone 16 Pro Max page, collects the available color/storage options in **Wie neu**, and sends matching offers as a photo carousel with previous/next buttons and a link to each listing.

The carousel shows price, color, storage, battery information exposed on the page, and display/housing condition when an exact matching unit publishes it. If the site does not provide a field, the bot says so instead of guessing. The Firecrawl parser also saves its latest collected data to `data/iphone16pm_bot.json`; Telegram's owner and price snapshot are saved separately under `data/`.

## 1. Configure keys

Create a bot with Telegram's **@BotFather** and copy its token into the existing `.env` file. Do not send the token in chat or commit `.env`.

Keep your existing `FIRECRAWL_API_KEY` line, and add:

```env
TELEGRAM_BOT_TOKEN=your-token-from-BotFather
# Optional. Leave blank to make the first private chat that sends /start the owner.
TELEGRAM_CHAT_ID=
CHECK_INTERVAL_MINUTES=360
MAX_PRICE_EUR=900
```

The scripts now load `.env` themselves. Variables already set in Windows take precedence. They print whether the Firecrawl key was found, never its value.

## 2. Install and run

```powershell
py -m pip install -r requirements.txt
py .\clevertronic_iphone16pm_bot.py
```

Open a private chat with your bot and send `/start`. Telegram requires the user to start a bot before it can send that chat messages. The bot claims that first private chat as its owner when `TELEGRAM_CHAT_ID` is blank.

## Commands

- `/check` — scrape now and show all current offers in a photo carousel.
- `/offers` — show the latest saved selection.
- `/status` — show the last check and current interval.
- `/interval 360` — set automatic checks, from 30 to 1440 minutes.
- `/stop` and `/resume` — pause or resume automatic notifications.

Automatic checks run every 6 hours by default. The bot sends the initial selection once, then notifies about new variants or price drops. Each Firecrawl check fetches product pages, so the interval affects Firecrawl usage. Keep the bot process open in PowerShell; press `Ctrl+C` to stop it.

The default price ceiling is **900 €**, inclusive. Offers above it are still read during a scrape but are not sent in Telegram. Change `MAX_PRICE_EUR` in `.env`; use `MAX_PRICE_EUR=off` to remove the ceiling.

## JSON-only parser

To run the scraper without Telegram:

```powershell
py .\clevertronic_iphone16pm.py --out .\data\iphone16pm.json
```

It prints progress for each Firecrawl page and writes the JSON to the path passed with `--out`.

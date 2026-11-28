#!/usr/bin/env python3
"""Collect Clevertronic iPhone 16 Pro Max listings for the "Wie neu" grade."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from firecrawl import Firecrawl


MODEL_URL = "https://www.clevertronic.de/kaufen/handy-kaufen/apple/iphone-16-pro-max"
BASE_URL = "https://www.clevertronic.de"
TARGET_GRADE = "Wie neu"


def load_local_env(path: Path | None = None) -> None:
    """Load simple KEY=value entries without printing their values."""
    env_path = path or Path(__file__).with_name(".env")
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        name, separator, value = line.partition("=")
        if not separator:
            continue
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name and value and not os.environ.get(name):
            os.environ[name] = value


def get_value(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from either an SDK model or a plain dictionary."""
    if isinstance(obj, dict):
        if name in obj:
            return obj[name]
        camel = re.sub(r"_([a-z])", lambda m: m.group(1).upper(), name)
        return obj.get(camel, default)
    if hasattr(obj, name):
        return getattr(obj, name)
    camel = re.sub(r"_([a-z])", lambda m: m.group(1).upper(), name)
    return getattr(obj, camel, default)


def text_of(node: Any) -> str | None:
    if node is None:
        return None
    value = node.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", value) or None


def parse_eur(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = re.sub(r"[^0-9,.]", "", value.replace("\xa0", " "))
    if not cleaned:
        return None
    if "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def scrape_html(client: Firecrawl, url: str) -> tuple[str, str | None]:
    result = client.scrape(url, formats=["html"], only_main_content=True, max_age=0)
    html = get_value(result, "html")
    if not html:
        data = get_value(result, "data", {})
        html = get_value(data, "html")
    if not isinstance(html, str) or not html:
        raise RuntimeError(f"Firecrawl returned no HTML for {url}")
    metadata = get_value(result, "metadata", {})
    scrape_id = get_value(metadata, "scrape_id")
    return html, scrape_id


def sku_urls(soup: BeautifulSoup) -> list[str]:
    found: list[str] = []
    for button in soup.select(".configurator__option[data-url]"):
        href = button.get("data-url", "")
        if "/auswahl/" not in href or "iphone-16-pro-max" not in href.lower():
            continue
        full_url = urljoin(BASE_URL, href)
        if full_url not in found:
            found.append(full_url)
    return found


def active_label(soup: BeautifulSoup, selector: str) -> str | None:
    grid = soup.select_one(selector)
    if grid is None:
        return None
    active = grid.select_one(".configurator__option.active")
    label = active.select_one(".configurator__option_label") if active else None
    return text_of(label)


def button_options(soup: BeautifulSoup, selector: str) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    for button in soup.select(selector):
        label = text_of(button.select_one(".configurator__option_label"))
        if not label:
            continue
        aux = text_of(button.select_one(".configurator__option_aux"))
        options.append(
            {
                "label": label,
                "price_eur": parse_eur(aux),
                "available": button.get("data-available") != "0" and button.has_attr("disabled") is False,
                "active": "active" in (button.get("class") or []),
            }
        )
    return options


def parse_unit_cards(soup: BeautifulSoup) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    for card in soup.select("article.unit_card[data-cy='unit-card']"):
        specs: dict[str, str] = {}
        for row in card.select(".unit_card__spec"):
            key = text_of(row.select_one(".unit_card__spec_key"))
            value = text_of(row.select_one(".unit_card__spec_value"))
            if key and value:
                specs[key] = value
        units.append(
            {
                "unit_id": card.get("data-display-id") or card.get("data-article-id"),
                "article_id": card.get("data-article-id"),
                "condition": card.get("data-condition"),
                "price_eur": parse_eur(card.get("data-price")) or parse_eur(text_of(card.select_one(".unit_card__price"))),
                "battery_percent": int(card["data-battery"]) if card.get("data-battery", "").isdigit() else None,
                "display_condition": specs.get("Display"),
                "housing_condition": specs.get("Gehäuse") or specs.get("Rahmen"),
                "specifications": specs,
                "details_button_present": card.select_one("button.unit_card__details") is not None,
            }
        )
    return units


def parse_variant_page(url: str, html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    color = active_label(soup, ".configurator__grid--color")

    # Read storage from the section heading so SIM/property selectors cannot match.
    storage = None
    for section in soup.select(".configurator__section"):
        title = text_of(section.select_one(".configurator__title"))
        if title and "Speicherplatz" in title:
            storage = text_of(section.select_one(".configurator__option.active .configurator__option_label"))
            break

    title = text_of(soup.select_one("h1"))
    condition_options = button_options(
        soup,
        ".configurator__grid--condition .configurator__option",
    )
    current_grade = next((row["label"] for row in condition_options if row["active"]), None)
    grade = next((row for row in condition_options if row["label"].casefold() == TARGET_GRADE.casefold()), None)

    battery_options = button_options(
        soup,
        ".configurator__grid--battery .configurator__option",
    )
    active_battery = next((row for row in battery_options if row["active"]), None)
    hero_image = soup.select_one(".picture_slider_image[src]")
    if hero_image:
        image_url = hero_image.get("src")
    else:
        image_meta = soup.select_one('meta[property="og:image"]')
        image_url = image_meta.get("content") if image_meta else None
    condition_description = None
    for item in soup.select("li"):
        item_text = text_of(item)
        if item_text and item_text.casefold().startswith("wie neu:"):
            condition_description = item_text.partition(":")[2].strip()
            break

    return {
        "product": title or "Apple iPhone 16 Pro Max",
        "color": color,
        "storage": storage,
        "url": url,
        "image_url": image_url,
        "condition": TARGET_GRADE,
        "condition_description": condition_description,
        "available": grade["available"] if grade else False,
        "price_eur": grade["price_eur"] if grade else None,
        "current_grade_on_page": current_grade,
        "active_battery_option_on_page": active_battery["label"] if active_battery else None,
        "battery_options_on_page": battery_options,
        "unit_cards_before_wie_neu_selection": parse_unit_cards(soup),
        "condition_options": condition_options,
        "interactive_details": None,
        "interactive_details_error": None,
    }


def json_from_text(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", stripped, re.DOTALL | re.IGNORECASE)
    if fenced:
        stripped = fenced.group(1)
    decoder = json.JSONDecoder()
    for index, char in enumerate(stripped):
        if char not in "[{":
            continue
        try:
            parsed, _ = decoder.raw_decode(stripped[index:])
            return parsed
        except json.JSONDecodeError:
            continue
    return value


def inspect_wie_neu_units(client: Firecrawl, scrape_id: str | None, record: dict[str, Any]) -> None:
    if not scrape_id or not record["available"]:
        return

    prompt = (
        'On this Clevertronic iPhone 16 Pro Max product page, select the condition '
        '"Wie neu". Wait for the page to update. For every individual unit shown, '
        'open its "Details ansehen" dialog and collect the exact display condition, '
        'housing/frame condition, unit price, battery percentage, and unit ID. '
        'Also include the "Wie neu" price and the available battery option. '
        'Return only JSON in this shape: {"condition":"Wie neu",'
        '"price_eur":number|null,"battery_option":string|null,"units":'
        '[{"unit_id":string|null,"price_eur":number|null,'
        '"battery_percent":number|null,"display_condition":string|null,'
        '"housing_condition":string|null}]}. If a field is not shown, use null. '
        'Do not add anything to the basket or submit a form.'
    )
    try:
        response = client.interact(scrape_id, prompt=prompt)
        output = get_value(response, "output")
        if output is None:
            output = get_value(response, "result")
        record["interactive_details"] = json_from_text(output)
    except Exception as exc:  # Keep the scrape results even if browser interaction is unavailable.
        record["interactive_details_error"] = str(exc)
    finally:
        try:
            client.stop_interaction(scrape_id)
        except Exception:
            pass


def collect(client: Firecrawl, max_pages: int, delay: float, with_details: bool) -> list[dict[str, Any]]:
    print(f"[Firecrawl] Fetching model page: {MODEL_URL}", flush=True)
    root_html, _ = scrape_html(client, MODEL_URL)
    queue = sku_urls(BeautifulSoup(root_html, "html.parser"))
    print(f"[Firecrawl] Found {len(queue)} variant links on the model page.", flush=True)
    seen: set[str] = set()
    records: list[dict[str, Any]] = []

    while queue and len(seen) < max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        print(f"[Firecrawl] Page {len(seen)}/{max_pages}: {url}", flush=True)
        try:
            html, scrape_id = scrape_html(client, url)
            soup = BeautifulSoup(html, "html.parser")
            record = parse_variant_page(url, html)
            if with_details:
                print("[Firecrawl] Opening Wie neu unit details...", flush=True)
                inspect_wie_neu_units(client, scrape_id, record)
            records.append(record)
            print(
                f"[Firecrawl] Read {record.get('color') or 'unknown color'} / "
                f"{record.get('storage') or 'unknown storage'}; "
                f"Wie neu={record.get('price_eur') if record.get('price_eur') is not None else 'unavailable'}",
                flush=True,
            )

            for discovered in sku_urls(soup):
                if discovered not in seen and discovered not in queue:
                    queue.append(discovered)
        except Exception as exc:
            print(f"[Firecrawl] ERROR on {url}: {exc}", file=sys.stderr, flush=True)
            records.append(
                {
                    "product": "Apple iPhone 16 Pro Max",
                    "condition": TARGET_GRADE,
                    "url": url,
                    "error": str(exc),
                }
            )
        if delay:
            time.sleep(delay)

    return records


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape Clevertronic iPhone 16 Pro Max variants with Firecrawl."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("iphone_16_pro_max_wie_neu.json"),
        help="Output JSON path (default: iphone_16_pro_max_wie_neu.json)",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=20,
        help="Maximum number of color/storage product pages to scrape (default: 20)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Seconds to wait between product-page requests (default: 1)",
    )
    parser.add_argument(
        "--no-details",
        action="store_true",
        help="Skip opening the Wie neu unit details dialog through Firecrawl Interact",
    )
    args = parser.parse_args()

    load_local_env()
    api_key = os.getenv("FIRECRAWL_API_KEY")
    client = Firecrawl(api_key=api_key) if api_key else Firecrawl()

    try:
        records = collect(
            client,
            max_pages=max(1, args.max_pages),
            delay=max(0.0, args.delay),
            with_details=not args.no_details,
        )
    except Exception as exc:
        print(f"Firecrawl error: {exc}", file=sys.stderr)
        return 1

    payload = {
        "source": MODEL_URL,
        "condition_filter": TARGET_GRADE,
        "scraped_at_utc": datetime.now(timezone.utc).isoformat(),
        "variant_count": len(records),
        "variants": records,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Saved {len(records)} variant records to {args.out.resolve()}")
    print("Fields that Clevertronic does not expose stay null; see interactive_details_error if present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

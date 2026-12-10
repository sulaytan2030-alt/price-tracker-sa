import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/").strip()
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()

if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
    raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_KEY in .env file.")

HEADERS = {
    "apikey": SUPABASE_SERVICE_KEY,
    "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation,resolution=merge-duplicates",
}


def upsert_offer(item: dict) -> dict | None:
    payload = {
        "store_domain": item.get("store_domain"),
        "platform": item.get("platform", "Unknown"),
        "product_url": item.get("url"),
        "raw_title": item.get("title"),
        "latest_price": item.get("price"),
        "currency": item.get("currency", "SAR"),
        "last_status": item.get("status", "ok"),
        "last_error": item.get("error"),
        "last_scraped_at": item.get("scraped_at"),
    }

    endpoint = f"{SUPABASE_URL}/rest/v1/store_offers?on_conflict=product_url"
    resp = requests.post(endpoint, headers=HEADERS, json=payload, timeout=15)
    if not resp.ok:
        print("Supabase error response:", resp.status_code, resp.text)
    resp.raise_for_status()
    rows = resp.json()
    return rows[0] if rows else None


def insert_price_history(offer_id: str, item: dict) -> None:
    if item.get("status") != "ok" or item.get("price") is None:
        return

    payload = {
        "offer_id": offer_id,
        "price": item["price"],
        "currency": item.get("currency", "SAR"),
        "scraped_at": item.get("scraped_at"),
    }

    endpoint = f"{SUPABASE_URL}/rest/v1/price_history"
    resp = requests.post(endpoint, headers=HEADERS, json=payload, timeout=15)
    if not resp.ok:
        print("Supabase history error:", resp.status_code, resp.text)
    resp.raise_for_status()


MIN_VALID_PRICE = 1500.0


def upload_results(json_path: str = "results.json") -> None:
    with open(json_path, "r", encoding="utf-8") as f:
        items = json.load(f)

    if not isinstance(items, list) or not items:
        print("No records found in results.json.")
        return

    uploaded = 0
    history_added = 0
    skipped_low_price = 0

    for item in items:
        price = item.get("price")
        if price is not None and float(price) < MIN_VALID_PRICE:
            skipped_low_price += 1
            print(f"Skipped low-price item ({price} SAR): {item.get('url')}")
            continue

        offer_row = upsert_offer(item)
        if offer_row:
            uploaded += 1
            if item.get("status") == "ok" and price is not None:
                insert_price_history(offer_row["id"], item)
                history_added += 1

    print(
        f"Done! Upserted {uploaded}/{len(items)} offers | "
        f"Added {history_added} price_history rows | "
        f"Skipped {skipped_low_price} low-price items."
    )


if __name__ == "__main__":
    upload_results()

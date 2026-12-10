import os
import requests

from batch_scraper import URLS as FALLBACK_URLS, run_batch
from upload_to_supabase import upload_results


def get_tracked_urls() -> list[str]:
    supabase_url = (
        os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    )
    service_key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        or os.getenv("SUPABASE_SERVICE_KEY", "").strip()
    )

    collected_urls: list[str] = []
    seen: set[str] = set()

    def add_url(raw_url: str | None) -> None:
        clean = (raw_url or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            collected_urls.append(clean)

    if supabase_url and service_key:
        headers = {
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
        }

        # 1) الروابط النشطة من tracked_urls
        try:
            resp = requests.get(
                f"{supabase_url}/rest/v1/tracked_urls",
                params={
                    "select": "url",
                    "is_active": "eq.true",
                    "order": "created_at.asc",
                },
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            rows = resp.json()
            before_count = len(collected_urls)
            for row in rows:
                add_url(row.get("url"))
            print(f"Loaded {len(collected_urls) - before_count} URLs from tracked_urls.")
        except Exception as e:
            print(f"Warning: Could not load URLs from tracked_urls ({e}).")

        # 2) الروابط المكتشفة من store_offers (خصوصاً التي لم يُسحب لها سعر بعد)
        try:
            resp_offers = requests.get(
                f"{supabase_url}/rest/v1/store_offers",
                params={
                    "select": "product_url,latest_price",
                    "order": "id.desc",
                    "limit": "40",
                },
                headers=headers,
                timeout=15,
            )
            resp_offers.raise_for_status()
            offer_rows = resp_offers.json()
            before_offers = len(collected_urls)
            for row in offer_rows:
                add_url(row.get("product_url"))
            print(f"Added {len(collected_urls) - before_offers} URLs from store_offers.")
        except Exception as e:
            print(f"Warning: Could not load URLs from store_offers ({e}).")

    if collected_urls:
        print(f"Total URLs queued for scraping: {len(collected_urls)}")
        return collected_urls

    print("No URLs from Supabase; falling back to local URLS.")
    return FALLBACK_URLS


def main() -> None:
    print("=== Starting Price Tracker Pipeline ===")
    urls = get_tracked_urls()
    run_batch(urls, output_file="results.json")
    print("\n=== Uploading Results to Supabase ===")
    upload_results(json_path="results.json")
    print("\n=== Pipeline Completed Successfully ===")


if __name__ == "__main__":
    main()

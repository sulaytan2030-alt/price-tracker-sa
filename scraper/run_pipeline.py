import os
import requests

from batch_scraper import URLS as FALLBACK_URLS, run_batch
from upload_to_supabase import upload_results


def get_tracked_urls() -> list[str]:
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    collected_urls: list[str] = []
    seen = set()

    def add_url(u: str) -> None:
        clean = (u or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            collected_urls.append(clean)

    if supabase_url and service_key:
        headers = {
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
        }
        try:
            resp = requests.get(
                f"{supabase_url}/rest/v1/tracked_urls",
                params={"select": "url", "is_active": "eq.true", "order": "created_at.asc"},
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            for row in resp.json():
                add_url(row.get("url", ""))
        except Exception as e:
            print(f"Warning: tracked_urls load error ({e})")

        try:
            resp_offers = requests.get(
                f"{supabase_url}/rest/v1/store_offers",
                params={"select": "product_url", "order": "id.desc", "limit": "60"},
                headers=headers,
                timeout=15,
            )
            resp_offers.raise_for_status()
            for row in resp_offers.json():
                add_url(row.get("product_url", ""))
        except Exception as e:
            print(f"Warning: store_offers load error ({e})")

    if collected_urls:
        print(f"Loaded {len(collected_urls)} total URLs for scraping.")
        return collected_urls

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

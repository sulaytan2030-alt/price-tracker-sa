import os
import requests

from batch_scraper import URLS as FALLBACK_URLS, run_batch
from upload_to_supabase import upload_results


def get_tracked_urls() -> list[str]:
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    if supabase_url and service_key:
        try:
            endpoint = f"{supabase_url}/rest/v1/tracked_urls"
            params = {
                "select": "url",
                "is_active": "eq.true",
                "order": "created_at.asc",
            }
            headers = {
                "apikey": service_key,
                "Authorization": f"Bearer {service_key}",
            }
            resp = requests.get(endpoint, params=params, headers=headers, timeout=15)
            resp.raise_for_status()
            rows = resp.json()
            urls = [row.get("url", "").strip() for row in rows if row.get("url")]
            if urls:
                print(f"Loaded {len(urls)} active URLs from Supabase tracked_urls.")
                return urls
            print("No active URLs found in tracked_urls; falling back to local URLS.")
        except Exception as e:
            print(f"Warning: Could not load URLs from Supabase ({e}); falling back to local URLS.")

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

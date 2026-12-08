import json
import random
import time
from scraper_core import scrape_product

URLS = [
    "https://iblackstores.com/ngjxvxb",
    "https://www.almanea.sa/product/apple-iphone-18-pro-max-256gb-12gb-ram-5g-burgundy-international-version-p-170111802030092",
    "https://www.jarir.com/apple-iphone-18-pro-max-smartphones-689710.html",
    "https://www.blackbox.com.sa/product/apple-iphone-18-pro-max-6.9-inches-256-gb-5-g-burgundy-mjx-74-ah-p-1711112621000002",
]


def run_batch(urls: list[str], output_file: str = "results.json") -> list[dict]:
  results = []
  total = len(urls)

  for idx, url in enumerate(urls, start=1):
    print(f"[{idx}/{total}] Scraping: {url}")
    data = scrape_product(url)
    results.append(data)

    price_display = (
        f"{data['price']} {data['currency']}"
        if data["price"] is not None
        else "N/A"
    )
    print(
        f"   -> status={data['status']} | price={price_display} |"
        f" error={data['error']}"
    )

    if idx < total:
      time.sleep(random.uniform(1.0, 2.0))

  with open(output_file, "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)

  ok_items = [
      r for r in results if r["status"] == "ok" and r["price"] is not None
  ]
  print(f"\nSaved {len(results)} records to {output_file}.")
  print(f"Valid prices found: {len(ok_items)}/{total}")
  if ok_items:
    cheapest = min(ok_items, key=lambda x: x["price"])
    print(
        f"Lowest price: {cheapest['price']} {cheapest['currency']} from"
        f" {cheapest['store_domain']}"
    )

  return results


if __name__ == "__main__":
  run_batch(URLS)

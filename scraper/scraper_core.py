from datetime import datetime, timezone
import re
from urllib.parse import urlparse
from bs4 import BeautifulSoup
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar-SA,ar;q=0.9,en;q=0.8",
}


def detect_platform(html: str) -> str:
  html_lower = html.lower()
  if "salla.sa" in html_lower or "cdn.salla.sa" in html_lower:
    return "Salla"
  if "zid.sa" in html_lower or "media.zid.store" in html_lower:
    return "Zid"
  return "Unknown"


def parse_price_value(raw_val: str | None) -> float | None:
  if not raw_val:
    return None
  cleaned = raw_val.replace(",", "").strip()
  match = re.search(r"\d+(?:\.\d+)?", cleaned)
  if not match:
    return None
  val = float(match.group(0))
  return val if val > 0 else None


def scrape_product(url: str, timeout: int = 15) -> dict:
  domain = urlparse(url).netloc.replace("www.", "")
  result = {
      "store_domain": domain,
      "platform": "Unknown",
      "title": None,
      "price": None,
      "currency": "SAR",
      "url": url,
      "scraped_at": datetime.now(timezone.utc).isoformat(),
      "status": "ok",
      "error": None,
  }

  try:
    response = requests.get(url, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    result["url"] = response.url

    html = response.text
    soup = BeautifulSoup(html, "html.parser")
    result["platform"] = detect_platform(html)

    # 1. استخراج العنوان
    og_title = soup.find("meta", property="og:title")
    page_title = soup.find("title")
    if og_title and og_title.get("content"):
      result["title"] = og_title["content"].strip()
    elif page_title and page_title.text:
      result["title"] = page_title.text.strip()

    # 2. استخراج السعر من Meta أولاً
    price_meta = soup.find("meta", property="product:price:amount") or soup.find(
        "meta", attrs={"name": "twitter:data1"}
    )
    price = (
        parse_price_value(price_meta["content"])
        if price_meta and price_meta.get("content")
        else None
    )

    # 3. بديل احتياطي من النص الظاهر إذا لم يوجد في Meta
    if price is None:
      visible_text = soup.get_text(" ", strip=True)
      matches = re.findall(r"(\d[\d,\.]*)\s*(?:ر\.س|SAR|ريال)", visible_text)
      for m in matches:
        candidate = parse_price_value(m)
        if candidate is not None:
          price = candidate
          break

    result["price"] = price

  except Exception as exc:
    result["status"] = "error"
    result["error"] = str(exc)

  return result


if __name__ == "__main__":
  test_url = input("أدخل رابط صفحة منتج: ").strip()
  data = scrape_product(test_url)
  for k, v in data.items():
    print(f"{k}: {v}")

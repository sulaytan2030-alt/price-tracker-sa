from datetime import datetime, timezone
import json
import os
import re
import time
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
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


def fetch_html(url: str, timeout: int = 20, retries: int = 2) -> str:
    api_key = os.getenv("SCRAPER_API_KEY", "").strip()
    last_err = None

    for attempt in range(1, retries + 1):
        try:
            if ("noon.com" in url or "jarir.com" in url) and api_key:
                zenrows_url = (
                    f"https://api.zenrows.com/v1/?apikey={api_key}"
                    f"&url={requests.utils.quote(url, safe='')}"
                )
                resp = requests.get(
                    zenrows_url,
                    timeout=max(timeout, 30),
                )
            else:
                req_headers = {
                    **HEADERS,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                    "Referer": "https://www.google.com.sa/",
                }
                resp = cffi_requests.get(
                    url,
                    headers=req_headers,
                    impersonate="chrome124",
                    timeout=timeout,
                    allow_redirects=True,
                )

            resp.raise_for_status()
            return resp.text
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(2)
    raise last_err


def extract_noon_price(soup: BeautifulSoup) -> float | None:
    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        try:
            data = json.loads(next_script.string)
            text_dump = json.dumps(data)
            for pattern in (
                r'"sale_price"\s*:\s*([0-9]+(?:\.[0-9]+)?)',
                r'"price"\s*:\s*([0-9]+(?:\.[0-9]+)?)',
            ):
                match = re.search(pattern, text_dump)
                if match:
                    val = float(match.group(1))
                    if val > 50:
                        return val
        except Exception:
            pass

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else [data]
            for item in items:
                offers = item.get("offers")
                if isinstance(offers, dict) and offers.get("price") is not None:
                    val = parse_price_value(str(offers["price"]))
                    if val:
                        return val
                if isinstance(offers, list) and offers and offers[0].get("price") is not None:
                    val = parse_price_value(str(offers[0]["price"]))
                    if val:
                        return val
        except Exception:
            pass

    return None

def extract_blackbox_price(soup: BeautifulSoup) -> float | None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else [data]
            for item in items:
                offers = item.get("offers")
                if isinstance(offers, dict) and offers.get("price") is not None:
                    val = parse_price_value(str(offers["price"]))
                    if val:
                        return val
                if isinstance(offers, list) and offers and offers[0].get("price") is not None:
                    val = parse_price_value(str(offers[0]["price"]))
                    if val:
                        return val
        except Exception:
            pass

    visible_text = soup.get_text(" ", strip=True)
    promo_match = re.search(
        r"(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*(?:\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*خصم",
        visible_text,
    )
    if promo_match:
        val = parse_price_value(promo_match.group(1))
        if val:
            return val

    candidates = re.findall(r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b", visible_text)
    for c in candidates:
        val = parse_price_value(c)
        if val and 500 <= val <= 50000:
            return val

    return None
    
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
        html = fetch_html(url, timeout=timeout, retries=2)
        soup = BeautifulSoup(html, "html.parser")
        result["platform"] = detect_platform(html)

        # 1. استخراج العنوان
        og_title = soup.find("meta", property="og:title")
        page_title = soup.find("title")
        if og_title and og_title.get("content"):
            result["title"] = og_title["content"].strip()
        elif page_title and page_title.text:
            result["title"] = page_title.text.strip()

        # 2. استخراج السعر
        price = None
        if "noon.com" in domain:
            price = extract_noon_price(soup)
        if price is None and "blackbox.com.sa" in domain:
            price = extract_blackbox_price(soup)
        if price is None:
            price_meta = soup.find("meta", property="product:price:amount") or soup.find(
                "meta", attrs={"name": "twitter:data1"}
            )
            price = (
                parse_price_value(price_meta["content"])
                if price_meta and price_meta.get("content")
                else None
            )

        if price is None:
            visible_text = soup.get_text(" ", strip=True)
            matches = re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?\s*(?:ر\.س|SAR|ريال)", visible_text)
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
    test_url = input("أدخل رابط منتج: ").strip()
    data = scrape_product(test_url)
    for k, v in data.items():
        print(f"{k}: {v}")

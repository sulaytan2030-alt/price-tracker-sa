from datetime import datetime, timezone
import json
import os
import re
import time
from urllib.parse import quote, urlparse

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
    cleaned = str(raw_val).replace(",", "").strip()
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    val = float(match.group(0))
    return val if val > 0 else None


def clean_product_title(raw_title: str | None) -> str | None:
    if not raw_title:
        return None
    title = re.sub(r"\s+", " ", raw_title).strip()
    # قص زوائد أمازون وعناوين الصفحات الطويلة
    title = re.split(r"\s*\|\s*|\s*:\s*Buy Online\b|\s*-\s*Souq is now Amazon\.sa\b", title, maxsplit=1)[0]
    return title.strip(" :-|") or None


def _fetch_via_zenrows(url: str, timeout: int = 45) -> str | None:
    zen_key = os.getenv("ZENROWS_API_KEY", "").strip() or os.getenv("SCRAPER_API_KEY", "").strip()
    if not zen_key:
        return None
    zenrows_url = (
        f"https://api.zenrows.com/v1/?apikey={zen_key}"
        f"&url={quote(url, safe='')}&js_render=true"
    )
    resp = requests.get(zenrows_url, timeout=max(timeout, 45))
    resp.raise_for_status()
    return resp.text


def fetch_html(url: str, timeout: int = 20, retries: int = 2) -> str:
    domain = urlparse(url).netloc.lower()
    use_zenrows_first = any(k in domain for k in ("noon.com", "jarir.com", "extra.com", "amazon.sa"))
    last_err = None

    for attempt in range(1, retries + 1):
        try:
            if use_zenrows_first:
                zen_html = _fetch_via_zenrows(url, timeout=max(timeout, 45))
                if zen_html:
                    return zen_html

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
            if not use_zenrows_first and attempt == retries:
                try:
                    zen_html = _fetch_via_zenrows(url, timeout=max(timeout, 45))
                    if zen_html:
                        return zen_html
                except Exception as zen_err:
                    last_err = zen_err
            if attempt < retries:
                time.sleep(2)
    raise last_err


def extract_json_ld_price(soup: BeautifulSoup) -> float | None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            raw = (script.string or script.get_text() or "").strip()
            if not raw:
                continue
            data = json.loads(raw)
            items = data if isinstance(data, list) else [data]
            for item in items:
                if not isinstance(item, dict):
                    continue
                offers = item.get("offers")
                offer_list = offers if isinstance(offers, list) else ([offers] if isinstance(offers, dict) else [])
                for off in offer_list:
                    if isinstance(off, dict):
                        for key in ("price", "lowPrice", "highPrice"):
                            if off.get(key) is not None:
                                val = parse_price_value(str(off[key]))
                                if val and 10 <= val <= 100000:
                                    return val
        except Exception:
            continue
    return None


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
    return extract_json_ld_price(soup)


def extract_blackbox_price(soup: BeautifulSoup) -> float | None:
    ld_price = extract_json_ld_price(soup)
    if ld_price:
        return ld_price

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

        # 1. استخراج العنوان وتنظيفه
        og_title = soup.find("meta", property="og:title")
        page_title = soup.find("title")
        raw_title = None
        if og_title and og_title.get("content"):
            raw_title = og_title["content"].strip()
        elif page_title and page_title.text:
            raw_title = page_title.text.strip()
        result["title"] = clean_product_title(raw_title)

        # 2. استخراج السعر
        price = None
        if "noon.com" in domain:
            price = extract_noon_price(soup)
        if price is None and "blackbox.com.sa" in domain:
            price = extract_blackbox_price(soup)
        if price is None:
            price = extract_json_ld_price(soup)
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
            # يدعم السعر قبل أو بعد العملة (مثل 5,899 SAR أو SAR 5,899 أو 5899 ر.س)
            patterns = [
                r"\d{1,3}(?:,\d{3})*(?:\.\d+)?\s*(?:ر\.س|SAR|ريال)",
                r"(?:SAR|ر\.س|ريال)\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?",
            ]
            for pat in patterns:
                matches = re.findall(pat, visible_text, flags=re.IGNORECASE)
                for m in matches:
                    candidate = parse_price_value(m)
                    if candidate is not None and 50 <= candidate <= 100000:
                        price = candidate
                        break
                if price is not None:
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

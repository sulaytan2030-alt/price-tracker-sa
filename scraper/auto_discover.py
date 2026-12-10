import os
import re
import json
import hashlib
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import httpx
from supabase import Client, create_client

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ["SUPABASE_KEY"]
ZENROWS_API_KEY = os.environ.get("ZENROWS_API_KEY", "")

db: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

ALLOWED_STORES = {
    "jarir.com",
    "extra.com",
    "almanea.com",
    "blackbox.com.sa",
    "noon.com",
    "amazon.sa",
    "danube.sa",
    "tamimimarkets.com",
    "carrefourksa.com",
    "panda.com.sa",
}


def normalize_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def clean_price(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    text = str(value).replace(",", "")
    match = re.search(r"(\d+(?:\.\d{1,2})?)", text)
    if not match:
        return None
    price = float(match.group(1))
    return price if price > 0 else None


def parse_product_specs(title: str, default_brand: Optional[str] = None) -> Dict[str, Optional[str]]:
    raw = title.strip()
    lower = raw.lower()

    # 1. تحديد الماركة
    brands_map = [
        ("Apple", [r"\bapple\b", r"\biphone\b", r"\bipad\b", r"\bmacbook\b", r"أبل", r"آيفون", r"ايفون", r"آيباد"]),
        ("Samsung", [r"\bsamsung\b", r"\bgalaxy\b", r"سامسونج", r"جالكسي"]),
        ("Huawei", [r"\bhuawei\b", r"هواوي"]),
        ("Xiaomi", [r"\bxiaomi\b", r"\bredmi\b", r"\bpoco\b", r"شاومي", r"ريدمي"]),
        ("Sony", [r"\bsony\b", r"\bplaystation\b", r"\bps5\b", r"سوني"]),
        ("LG", [r"\blg\b", r"إل جي", r"ال جي"]),
        ("Dyson", [r"\bdyson\b", r"دايسون"]),
        ("Nadec", [r"\bnadec\b", r"نادك"]),
        ("Almarai", [r"\balmarai\b", r"المراعي"]),
    ]

    detected_brand = default_brand.strip() if default_brand else None
    for brand_label, patterns in brands_map:
        if any(re.search(pat, lower) for pat in patterns):
            detected_brand = brand_label
            break
    if not detected_brand:
        detected_brand = "General"

    # 2. استخراج السعة التخزينية أو الحجم (مثل 128GB, 256GB, 1TB)
    storage_match = re.search(
        r"\b(32|64|128|256|512)\s*(gb|جيجا)\b|\b(1|2|4)\s*(tb|تيرا)\b",
        lower,
    )
    storage = None
    if storage_match:
        val = (storage_match.group(1) or storage_match.group(3) or "").strip()
        unit = (storage_match.group(2) or storage_match.group(4) or "").lower()
        unit_norm = "TB" if unit in ("tb", "تيرا") else "GB"
        storage = f"{val}{unit_norm}"

    # 3. استخراج اللون إن وُجد
    colors_map = {
        "Black": [r"\bblack\b", r"أسود", r"اسود", r"ميدنايت", r"midnight"],
        "White": [r"\bwhite\b", r"أبيض", r"ابيض", r"ستارلايت", r"starlight"],
        "Blue": [r"\bblue\b", r"أزرق", r"ازرق"],
        "Titanium": [r"\btitanium\b", r"تيتانيوم"],
        "Burgundy": [r"\bburgundy\b", r"\bred\b", r"عنابي", r"أحمر", r"احمر"],
        "Silver": [r"\bsilver\b", r"فضي"],
        "Gold": [r"\bgold\b", r"ذهبي"],
    }
    color = None
    for color_label, patterns in colors_map.items():
        if any(re.search(pat, lower) for pat in patterns):
            color = color_label
            break

    # 4. استخراج السلسلة والموديل (مثال: iPhone 18 Pro Max / iPhone 17 / Galaxy S25 Ultra)
    series = None
    model_name = raw

    iphone_match = re.search(
        r"(?:iphone|آيفون|ايفون)\s*(\d+(?:\s*(?:pro\s*max|pro|plus|mini|air))?)",
        lower,
    )
    if iphone_match:
        num_part = re.sub(r"\s+", " ", iphone_match.group(1)).strip().title()
        series = f"iPhone {re.match(r'\d+', num_part).group(0)}" if re.match(r"\d+", num_part) else "iPhone"
        model_name = f"iPhone {num_part}".strip()
    else:
        galaxy_match = re.search(
            r"(?:galaxy\s*[sa]\d+|جالكسي\s*[sa]\d+)(?:\s*(?:ultra|plus|\+|fe))?",
            lower,
        )
        if galaxy_match:
            clean_m = re.sub(r"جالكسي", "Galaxy", galaxy_match.group(0), flags=re.IGNORECASE)
            clean_m = re.sub(r"\s+", " ", clean_m).strip().title()
            series = clean_m
            model_name = clean_m

    # 5. بناء مفتاح مواصفات صارم يمنع دمج المواصفات المختلفة
    key_payload = json.dumps(
        {
            "brand": detected_brand.lower(),
            "model": model_name.lower(),
            "storage": (storage or "").lower(),
            "color": (color or "").lower(),
        },
        sort_keys=True,
    )
    specs_key = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()[:20]

    return {
        "brand": detected_brand,
        "series": series,
        "model_name": model_name,
        "storage": storage,
        "color": color,
        "specs_key": specs_key,
    }


def get_or_create_product(
    category: str,
    parsed_specs: Dict[str, Optional[str]],
    image_url: Optional[str] = None,
) -> str:
    title_val = (
        parsed_specs.get("model_name")
        or parsed_specs.get("brand")
        or "iPhone"
    )
    payload = {
        "title": title_val,
        "category": category or "mobiles",
        "brand": parsed_specs["brand"],
        "series": parsed_specs["series"],
        "model_name": parsed_specs["model_name"],
        "storage": parsed_specs["storage"],
        "color": parsed_specs["color"],
        "specs_key": parsed_specs["specs_key"],
    }
    if image_url:
        payload["image_url"] = image_url

    try:
        if parsed_specs.get("specs_key"):
            existing = (
                db.table("products")
                .select("id")
                .eq("specs_key", parsed_specs["specs_key"])
                .limit(1)
                .execute()
            )
            if existing.data:
                return existing.data[0]["id"]
    except Exception:
        pass

    try:
        inserted = db.table("products").insert(payload).execute()
        return inserted.data[0]["id"]
    except Exception:
        minimal_payload = {
            "title": title_val,
            "brand": parsed_specs["brand"],
            "model_name": parsed_specs["model_name"],
        }
        inserted = db.table("products").insert(minimal_payload).execute()
        return inserted.data[0]["id"]

def upsert_offer(
    product_id: str,
    category: str,
    offer: Dict[str, Any],
) -> None:
    domain = normalize_domain(offer["product_url"])
    if not domain:
        return

    new_price = clean_price(offer.get("price"))
    existing = (
        db.table("store_offers")
        .select("id, latest_price")
        .eq("product_url", offer["product_url"])
        .limit(1)
        .execute()
    )

    if existing.data:
        row = existing.data[0]
        old_price = clean_price(row.get("latest_price"))
        payload: Dict[str, Any] = {
            "product_id": product_id,
            "category": category or "mobiles",
            "store_domain": domain,
            "platform": offer.get("platform") or domain,
            "raw_title": offer["raw_title"],
        }
        if new_price is not None:
            payload["latest_price"] = new_price
            if old_price is not None and old_price != new_price:
                payload["previous_price"] = old_price
        db.table("store_offers").update(payload).eq("id", row["id"]).execute()
    else:
        db.table("store_offers").insert(
            {
                "product_id": product_id,
                "category": category or "mobiles",
                "product_url": offer["product_url"],
                "store_domain": domain,
                "platform": offer.get("platform") or domain,
                "raw_title": offer["raw_title"],
                "latest_price": new_price,
            }
        ).execute()


from urllib.parse import urlparse, urljoin, quote_plus


def fetch_candidates_via_zenrows(query_text: str) -> List[Dict[str, Any]]:
    api_key = os.environ.get("ZENROWS_API_KEY", "").strip()
    if not api_key:
        print("ZENROWS_API_KEY غير مضبوط.", flush=True)
        return []

    encoded_q = quote_plus(query_text.strip())
    store_search_targets = [
        ("jarir.com", f"https://www.jarir.com/sa-en/catalogsearch/result/?q={encoded_q}"),
        ("blackbox.com.sa", f"https://www.blackbox.com.sa/ar/catalogsearch/result/?q={encoded_q}"),
        ("noon.com", f"https://www.noon.com/saudi-en/search/?q={encoded_q}"),
    ]

    results: List[Dict[str, Any]] = []
    seen_urls = set()

    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        for store_domain, target_url in store_search_targets:
            try:
                resp = client.get(
                    "https://api.zenrows.com/v1/",
                    params={
                        "apikey": api_key,
                        "url": target_url,
                        "js_render": "true",
                    },
                )
                print(
                    f"[{store_domain}] status={resp.status_code} | html_len={len(resp.text)}",
                    flush=True,
                )
                if resp.status_code != 200:
                    print(f"[{store_domain}] رد غير ناجح: {resp.text[:200]}", flush=True)
                    continue
                html = resp.text
            except httpx.TimeoutException:
                print(f"[{store_domain}] انتهت المهلة (120s).", flush=True)
                continue
            except Exception as e:
                print(f"[{store_domain}] خطأ اتصال: {e}", flush=True)
                continue

            raw_links = re.findall(r'href=["\']([^"\']+)["\']', html)
            found_for_store = 0

            for href in raw_links:
                full_url = urljoin(f"https://www.{store_domain}", href)
                clean_url = full_url.split("?")[0].split("#")[0]
                domain = normalize_domain(clean_url)
                if domain != store_domain or clean_url in seen_urls:
                    continue

                lower_url = clean_url.lower()
                if any(lower_url.endswith(ext) for ext in (".css", ".js", ".png", ".jpg", ".svg", ".webp")):
                    continue

                is_product = (
                    ("/p/" in lower_url)
                    or ("/product/" in lower_url)
                    or (domain == "jarir.com" and lower_url.endswith(".html") and "/catalogsearch/" not in lower_url)
                )
                if not is_product:
                    continue

                seen_urls.add(clean_url)
                found_for_store += 1
                results.append(
                    {
                        "raw_title": f"{query_text} - {store_domain}",
                        "product_url": clean_url,
                        "platform": store_domain,
                        "price": None,
                        "image_url": None,
                    }
                )
                if found_for_store >= 10:
                    break

            print(f"[{store_domain}] روابط منتجات مستخرجة: {found_for_store}", flush=True)

    return results

from urllib.parse import urlparse, parse_qs, unquote


def unwrap_google_url(url: str) -> str:
    try:
        parsed = urlparse(url)
        if "google." in parsed.netloc and parsed.path == "/url":
            qs = parse_qs(parsed.query)
            if "q" in qs and qs["q"]:
                return unquote(qs["q"][0])
    except Exception:
        pass
    return url

#def fetch_candidates_via_zenrows this

def get_supabase_client() -> Client:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("SUPABASE_URL أو SUPABASE_SERVICE_ROLE_KEY غير مضبوط.")
    return create_client(url, key)
def get_active_queries(db: Client) -> List[Dict[str, Any]]:
    resp = (
        db.table("search_queries")
        .select("*")
        .eq("is_active", True)
        .execute()
    )
    rows = resp.data or []
    print(f"عدد عبارات البحث النشطة في search_queries: {len(rows)}", flush=True)
    return rows
def upsert_candidates_to_store_offers(
    db: Client, candidates: List[Dict[str, Any]], query_row: Dict[str, Any]
) -> int:
    if not candidates:
        return 0

    category = query_row.get("category") or "mobiles"
    brand = query_row.get("brand") or "Apple"
    query_text = query_row.get("query_text") or ""

    payloads = []
    for item in candidates:
        specs = parse_product_specs(item["raw_title"], default_brand=brand)
        product_id = get_or_create_product(
            category=category,
            parsed_specs=specs,
            image_url=item.get("image_url"),
        )
        payloads.append(
            {
                "product_id": product_id,
                "raw_title": item["raw_title"],
                "product_url": item["product_url"],
                "store_domain": item["platform"],
                "platform": item["platform"],
                "category": category,
                "brand": specs["brand"] or brand,
                "search_query": query_text,
            }
        )

    try:
        db.table("store_offers").upsert(payloads, on_conflict="product_url").execute()
        return len(payloads)
    except Exception as e:
        print(f"تعذر رفع المرشحين إلى store_offers: {e}", flush=True)
        return 0

def run_discovery() -> None:
    print("=== START AUTO DISCOVERY ===", flush=True)
    db = get_supabase_client()
    active_queries = get_active_queries(db)

    if not active_queries:
        print("لا توجد استعلامات نشطة لتشغيل الاكتشاف.", flush=True)
        return

    total_saved = 0
    for q_row in active_queries:
        query_text = str(q_row.get("query_text") or "").strip()
        if not query_text:
            continue
        print(f"--- جاري البحث عن: {query_text} ---", flush=True)
        candidates = fetch_candidates_via_zenrows(query_text)
        saved = upsert_candidates_to_store_offers(db, candidates, q_row)
        total_saved += saved
        print(f"تم حفظ/تحديث {saved} سجل لـ '{query_text}'", flush=True)

    print(f"=== END AUTO DISCOVERY | إجمالي السجلات المحفوظة: {total_saved} ===", flush=True)


if __name__ == "__main__":
    run_discovery()

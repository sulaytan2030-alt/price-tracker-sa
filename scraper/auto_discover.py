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
    existing = (
        db.table("products")
        .select("id, image_url")
        .eq("specs_key", parsed_specs["specs_key"])
        .limit(1)
        .execute()
    )
    if existing.data:
        prod_row = existing.data[0]
        if image_url and not prod_row.get("image_url"):
            db.table("products").update({"image_url": image_url}).eq("id", prod_row["id"]).execute()
        return prod_row["id"]

    inserted = (
        db.table("products")
        .insert(
            {
                "category": category or "mobiles",
                "brand": parsed_specs["brand"],
                "series": parsed_specs["series"],
                "model_name": parsed_specs["model_name"],
                "storage": parsed_specs["storage"],
                "color": parsed_specs["color"],
                "specs_key": parsed_specs["specs_key"],
                "image_url": image_url,
            }
        )
        .execute()
    )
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
    if not ZENROWS_API_KEY:
        print("تنبيه: ZENROWS_API_KEY غير مضبوط.")
        return []

    encoded_q = quote_plus(query_text)
    store_search_targets = [
        ("jarir.com", f"https://www.jarir.com/sa-en/catalogsearch/result?q={encoded_q}"),
        ("extra.com", f"https://www.extra.com/en-sa/search/?text={encoded_q}"),
        ("amazon.sa", f"https://www.amazon.sa/s?k={encoded_q}"),
    ]

    results: List[Dict[str, Any]] = []
    seen_urls = set()

    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        for store_domain, target_url in store_search_targets:
            try:
                resp = client.get(
                    "https://api.zenrows.com/v1/",
                    params={
                        "apikey": ZENROWS_API_KEY,
                        "url": target_url,
                        "js_render": "true",
                    },
                )
                print(
                    f"[{store_domain}] status={resp.status_code} | length={len(resp.text)}",
                    flush=True,
                )
                if resp.status_code != 200:
                    print(f"[{store_domain}] رد ZenRows: {resp.text[:250]}", flush=True)
                    continue
                html = resp.text
            except httpx.TimeoutException:
                print(f"[{store_domain}] انتهت المهلة (Timeout) أثناء جلب الصفحة.", flush=True)
                continue
            except Exception as e:
                print(f"[{store_domain}] خطأ أثناء الاتصال بـ ZenRows: {e}", flush=True)
                continue

            raw_links = re.findall(r'href=["\']([^"\']+)["\']', html)
            found_for_store = 0

            for href in raw_links:
                full_url = urljoin(f"https://www.{store_domain}", href)
                clean_url = full_url.split("?")[0].split("#")[0]
                domain = normalize_domain(clean_url)
                if domain != store_domain:
                    continue
                lower_url = clean_url.lower()
                is_product = False
                if store_domain == "jarir.com" and lower_url.endswith(".html") and "/sa-" in lower_url:
                    is_product = True
                elif store_domain == "extra.com" and "/p/" in lower_url:
                    is_product = True
                elif store_domain == "amazon.sa" and "/dp/" in lower_url:
                    is_product = True

                if not is_product or clean_url in seen_urls:
                    continue

                seen_urls.add(clean_url)
                slug = urlparse(clean_url).path.strip("/").split("/")[-1]
                slug_clean = re.sub(r"\.(html?|php|aspx)$", "", slug, flags=re.IGNORECASE)
                readable_title = re.sub(r"[-_+]+", " ", slug_clean).strip()
                title_for_parsing = (
                    f"{query_text} - {readable_title}"
                    if len(readable_title) > 5
                    else query_text
                )

                results.append(
                    {
                        "raw_title": title_for_parsing[:180],
                        "product_url": clean_url,
                        "platform": store_domain,
                        "price": None,
                        "image_url": None,
                    }
                )
                found_for_store += 1
                if found_for_store >= 5:
                    break

            print(f"[{store_domain}] تم اكتشاف {found_for_store} رابط لـ {query_text}")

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


def fetch_candidates_via_zenrows(query_text: str) -> List[Dict[str, Any]]:
    if not ZENROWS_API_KEY:
        print("تنبيه: ZENROWS_API_KEY غير مضبوط.")
        return []

    q_param = httpx.QueryParams({"q": f"{query_text} سعر السعودية"})["q"]
    search_url = f"https://www.google.com/search?q={q_param}&hl=ar&gl=sa&num=20"

    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            resp = client.get(
                "https://api.zenrows.com/v1/",
                params={
                    "apikey": ZENROWS_API_KEY,
                    "url": search_url,
                    "js_render": "true",
                    "premium_proxy": "true",
                },
            )
            if resp.status_code != 200:
                print(f"فشل طلب ZenRows برمز حالة: {resp.status_code}")
                return []
            html = resp.text
    except Exception as e:
        print(f"خطأ أثناء الاتصال بـ ZenRows: {e}")
        return []

    raw_links = re.findall(r'href=["\'](https?://[^"\']+|/url\?[^"\']+)["\']', html)
    results: List[Dict[str, Any]] = []
    seen_urls = set()

    for raw_url in raw_links:
        url = unwrap_google_url("https://www.google.com" + raw_url if raw_url.startswith("/") else raw_url)
        domain = normalize_domain(url)
        if not domain or domain not in ALLOWED_STORES:
            continue

        lower_url = url.lower()
        if any(bad in lower_url for bad in [
            "google.", "youtube.", "/search", "/cart", "/checkout",
            "/login", "/account", "/wishlist", "/category", "/categories", "/brand"
        ]):
            continue

        if url in seen_urls:
            continue
        seen_urls.add(url)

        path_parts = [p for p in urlparse(url).path.strip("/").split("/") if p]
        slug = path_parts[-1] if path_parts else ""
        # إزالة الامتدادات مثل .html أو .php
        slug_clean = re.sub(r"\.(html?|php|aspx)$", "", slug, flags=re.IGNORECASE)
        readable_title = re.sub(r"[-_+]+", " ", slug_clean).strip()

        # دمج نص البحث إذا كان الرابط مجرد رقم أو كود قصير
        if len(readable_title) < 6 or readable_title.isdigit():
            title_for_parsing = f"{query_text} {readable_title}".strip()
        else:
            title_for_parsing = f"{query_text} - {readable_title}".strip()

        results.append(
            {
                "raw_title": title_for_parsing[:180],
                "product_url": url,
                "platform": domain,
                "price": None,
                "image_url": None,
            }
        )
        if len(results) >= 15:
            break

    return results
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
        payloads.append(
            {
                "raw_title": item["raw_title"],
                "product_url": item["product_url"],
                "store_domain": item["platform"],
                "platform": item["platform"],
                "category": category,
                "brand": brand,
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

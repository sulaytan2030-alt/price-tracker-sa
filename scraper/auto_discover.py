import os
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus, urlparse, parse_qs, unquote
import requests
from bs4 import BeautifulSoup
from supabase import create_client

RAW_URL = os.environ["SUPABASE_URL"].strip()
# استخراج الدومين الأساسي فقط حتى لو كان في الـ Secret مسار إضافي
parsed_sb = urlparse(RAW_URL)
SUPABASE_URL = f"{parsed_sb.scheme}://{parsed_sb.netloc}"
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"].strip()
ZENROWS_API_KEY = os.environ["ZENROWS_API_KEY"].strip()

print(f"Connecting to Supabase: {SUPABASE_URL}")
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

TARGET_STORES = {
    "jarir.com": "Jarir",
    "extra.com": "eXtra",
    "almanea.sa": "Almanea",
    "blackbox.com.sa": "BlackBox",
    "iblackstores.com": "iBlackStores",
    "noon.com": "Noon",
    "amazon.sa": "Amazon SA",
}

EXCLUDE_KEYWORDS = [
    "case", "cover", "screen protector", "charger", "cable", "adapter",
    "كفر", "حماية", "شاحن", "كيبل", "سلك", "غلاف", "ستيكر", "حامل",
    "/category/", "/categories/", "/search?", "/brand/", "/collection/"
]

FALLBACK_QUERIES = [
    "iPhone 18 Pro Max 256GB",
]


def clean_google_url(href: str) -> str | None:
    if not href:
        return None
    if href.startswith("/url?"):
        parsed = parse_qs(urlparse(href).query)
        q = parsed.get("q", [None])[0]
        return unquote(q) if q else None
    if href.startswith("http"):
        return href
    return None


def match_target_store(url: str) -> str | None:
    try:
        domain = urlparse(url).netloc.lower().replace("www.", "")
        for store_domain, store_name in TARGET_STORES.items():
            if domain == store_domain or domain.endswith("." + store_domain):
                return store_name
    except Exception:
        pass
    return None


def is_valid_product_link(url: str, title: str, query_text: str) -> bool:
    combined = f"{url} {title}".lower()
    if any(bad in combined for bad in EXCLUDE_KEYWORDS):
        return False

    tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9\u0600-\u06FF]+", query_text) if len(t) >= 2]
    if not tokens:
        return True
    matched = sum(1 for t in tokens if t in combined)
    return matched >= max(1, int(len(tokens) * 0.6))


def search_google_via_zenrows(query_text: str) -> list[dict]:
    discovered = []
    seen_urls = set()
    seen_stores = set()

    queries_to_try = [
        f"{query_text} جرير اكسترا",
        f"{query_text} المنيع بلاك بوكس",
        f"{query_text} نون امازون",
        f"{query_text} سعر السعودية",
        f"{query_text} price KSA",
    ]

    for q in queries_to_try:
        google_url = f"https://www.google.com/search?q={quote_plus(q)}&hl=ar&num=20"
        param_variants = [
            {"apikey": ZENROWS_API_KEY, "url": google_url, "js_render": "true", "premium_proxy": "true"},
            {"apikey": ZENROWS_API_KEY, "url": google_url, "premium_proxy": "true"},
            {"apikey": ZENROWS_API_KEY, "url": google_url},
        ]

        resp = None
        for params in param_variants:
            try:
                r = requests.get("https://api.zenrows.com/v1/", params=params, timeout=60)
                if r.status_code == 200 and len(r.text) > 1000:
                    resp = r
                    break
            except Exception:
                continue

        if resp is None:
            continue

        soup = BeautifulSoup(resp.text, "html.parser")
        candidate_urls = set()

        # 1) من وسوم الروابط <a>
        for a in soup.select("a[href]"):
            u = clean_google_url(a.get("href", ""))
            if u and u.startswith("http"):
                candidate_urls.add(u.split("#")[0])

        # 2) من كامل النص/HTML عبر Regex لالتقاط أي رابط متجر مخفي أو مشفر جزئياً
        for match in re.findall(r"https?://[^\s\"'<>\\)]+", resp.text):
            cleaned = unquote(match).split("&sa=")[0].split("#")[0].rstrip("\\")
            if cleaned.startswith("http"):
                candidate_urls.add(cleaned)

        seen_stores = {item["store_name"] for item in discovered}
        raw_store_hits = 0
        for u in candidate_urls:
            if not u.startswith(("http://", "https://")):
                continue
            try:
                parsed_u = urlparse(u)
                host = (parsed_u.netloc or "").lower()
            except ValueError:
                continue

            if not host or "." not in host or "google." in host:
                continue

            path = parsed_u.path.strip("/")
            if not path or path in ["saudi-ar", "saudi-en", "ar", "en", "sa-ar", "sa-en"]:
                continue

            store_name = match_target_store(u)
            if not store_name:
                continue

            raw_store_hits += 1
            if u in seen_urls or store_name in seen_stores:
                continue
            if any(bad in u.lower() for bad in EXCLUDE_KEYWORDS):
                continue

            seen_urls.add(u)
            seen_stores.add(store_name)
            discovered.append({
                "product_name": query_text,
                "store_name": store_name,
                "url": u,
                "is_active": True,
            })
        print(f"   Query '{q[:45]}...' -> store hits: {raw_store_hits}, kept: {len(discovered)}")
        

    return discovered


def get_queries() -> list[dict]:
    try:
        res = supabase.table("search_queries").select("*").eq("is_active", True).execute()
        if res.data:
            return res.data
    except Exception as e:
        print(f"Warning reading search_queries ({e}), using fallback queries.")

    return [{"id": None, "query_text": q} for q in FALLBACK_QUERIES]


def main():
    queries = get_queries()
    print(f"Found {len(queries)} search queries to scan.")

    for q in queries:
        q_id = q.get("id")
        q_text = q["query_text"]
        print(f"Scanning Google SA for: {q_text}")
        try:
            links = search_google_via_zenrows(q_text)
            print(f" -> Discovered {len(links)} valid store links.")
            for item in links:
                supabase.table("tracked_urls").upsert(item, on_conflict="url").execute()

            if q_id:
                supabase.table("search_queries").update({
                    "last_scanned_at": datetime.now(timezone.utc).isoformat()
                }).eq("id", q_id).execute()
        except Exception as e:
            print(f"Error scanning '{q_text}': {e}")


if __name__ == "__main__":
    main()

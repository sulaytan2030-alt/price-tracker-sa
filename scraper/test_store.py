import requests
from bs4 import BeautifulSoup
import json
import re

url = input("أدخل رابط صفحة منتج في متجر: ").strip()

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "ar-SA,ar;q=0.9,en;q=0.8"
}

response = requests.get(url, headers=headers, timeout=15)
html = response.text
soup = BeautifulSoup(html, "html.parser")

print(f"\nStatus: {response.status_code} | Final URL: {response.url}")

# 1. فحص وسوم Meta / OpenGraph
title = soup.find("title")
og_title = soup.find("meta", property="og:title")
og_desc = soup.find("meta", property="og:description")
price_meta = soup.find("meta", property="product:price:amount") or soup.find("meta", attrs={"name": "twitter:data1"})

print("Page Title:", title.text.strip() if title and title.text else None)
print("OG Title:", og_title["content"] if og_title and og_title.get("content") else None)
print("Price Meta:", price_meta["content"] if price_meta and price_meta.get("content") else None)
if og_desc and og_desc.get("content"):
    print("OG Description:", og_desc["content"][:150])

# 2. البحث عن أي أرقام متبوعة بكلمة ر.س أو SAR أو ريال
text = soup.get_text(" ", strip=True)
matches = re.findall(r'(\d[\d,\.]*)\s*(?:ر\.س|SAR|ريال)', text)
if matches:
    print("Possible Prices in Text:", matches[:10])
else:
    print("No explicit price pattern found in visible text.")

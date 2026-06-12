import os
import json
import uuid
import time
import logging
import requests
from bs4 import BeautifulSoup
import cv2
import numpy as np
import base64
import datetime
import hashlib
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from seleniumbase import Driver
import urllib.parse as urlparse
from urllib.parse import parse_qs
from selenium.webdriver.chrome.options import Options
from datetime import datetime
from properties import FD_ENDPOINT
from typing import Optional
from typing import Optional, List, Dict, Any
from properties import FAD_EVENT_POSTIVE
from dateutil import parser

logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)
 
DEFAULT_THUMB = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRN6wHuZDkw11oli5mfqPMiPnxuKCQvAEeUcytXsbkdA19g6pw68Q&s"
 
def make_selenium_driver(headless: bool = False):
    # Driver(uc=True) invokes SeleniumBase's heavily customized undetected-chromedriver
    # which is currently the gold standard for bypassing Google CAPTCHA without hanging.
    driver = Driver(uc=True, headless=headless, disable_gpu=True, no_sandbox=True, window_size="1920,1080")
    return driver
 
 
# ========== META EXTRACTION ==========
def normalize_date(date_str: str) -> Optional[str]:
    """Try to parse any date format and return in YYYY-MM-DD HH:MM:SS format."""
    try:
        dt = parser.parse(date_str)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return None
 
def extract_metadata(url: str) -> tuple[str, str]:
    """
    Returns (published_date, media_source).
    published_date is always in YYYY-MM-DD HH:MM:SS format.
    media_source is from og:site_name, twitter:site, JSON-LD publisher, or domain fallback.
    """
    headers = {"User-Agent": "Mozilla/5.0"}
    published_date = None
    media_source = ""
 
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
 
        # ---- collect possible dates ----
        candidates = []
        meta_time = soup.find("meta", property="article:published_time")
        if meta_time and meta_time.get("content"):
            candidates.append(meta_time["content"])
 
        meta_date = soup.find("meta", attrs={"name": "date"})
        if meta_date and meta_date.get("content"):
            candidates.append(meta_date["content"])
 
        time_tag = soup.find("time")
        if time_tag:
            candidates.append(time_tag.get("datetime") or time_tag.text.strip())
 
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string)
                if isinstance(data, dict):
                    if "datePublished" in data:
                        candidates.append(data["datePublished"])
                    if "publisher" in data and isinstance(data["publisher"], dict):
                        media_source = data["publisher"].get("name", "")
                elif isinstance(data, list):
                    for item in data:
                        if "datePublished" in item:
                            candidates.append(item["datePublished"])
                        if "publisher" in item and isinstance(item["publisher"], dict):
                            media_source = item["publisher"].get("name", "")
            except Exception:
                continue
 
        # normalize first valid date
        for c in candidates:
            normalized = normalize_date(c)
            if normalized:
                published_date = normalized
                break
 
        # ---- media source fallback ----
        if not media_source:
            og_site = soup.find("meta", property="og:site_name")
            if og_site and og_site.get("content"):
                media_source = og_site["content"]
 
        if not media_source:
            tw_site = soup.find("meta", attrs={"name": "twitter:site"})
            if tw_site and tw_site.get("content"):
                media_source = tw_site["content"].lstrip("@")
 
        if not media_source:
            from urllib.parse import urlparse
            dom = urlparse(url).netloc
            media_source = dom.replace("www.", "")
 
    except Exception:
        pass
 
    if not published_date:
        published_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
 
    return published_date, media_source
 
 
 
def extract_fallback_thumbnail(url: str) -> str:
    """Try OpenGraph/Twitter image from article page."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        resp = requests.get(url, headers=headers, timeout=7)
        if resp.status_code != 200:
            return DEFAULT_THUMB
 
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in [
            {"property": "og:image"},
            {"name": "twitter:image"},
            {"rel": "image_src"}
        ]:
            if "property" in tag:
                meta = soup.find("meta", property=tag["property"])
            elif "name" in tag:
                meta = soup.find("meta", attrs={"name": tag["name"]})
            else:
                meta = soup.find("link", rel=tag["rel"])
 
            if meta:
                content = meta.get("content") or meta.get("href")
                if content and not content.startswith("data:image/") and not content.lower().endswith(".gif"):
                    return content
 
    except:
        pass
    return DEFAULT_THUMB
 
# ========== MAIN SCRAPER ==========
def scrape_google_images(query: str,
                         max_images:int,
                         headless: bool = False,
                         fetch_metadata: bool = True) -> List[Dict[str, Any]]:
    driver = make_selenium_driver(headless=headless)
    wait = WebDriverWait(driver, 120)  # Wait up to 120s for CAPTCHA solving

    results = []

    try:
        # 1. Go to Google Images
        search_url = f"https://www.google.com/search?tbm=isch&q={query}"
        driver.get(search_url)
        time.sleep(2)

        # Ensure we are actually on the Images tab (Google sometimes redirects to 'All' for explicit terms)
        try:
            # Check if "All" is selected, or just click "Images" to be safe
            images_tab = wait.until(
                EC.element_to_be_clickable((By.XPATH, "//*[text()='Images' or text()='Image']//ancestor-or-self::a | //*[text()='Images' or text()='Image']//ancestor-or-self::div[@role='link']"))
            )
            driver.execute_script("arguments[0].click();", images_tab)
            time.sleep(2)
        except Exception:
            pass

        # --- 👇 TRY TURNING OFF SAFESEARCH (Blur) ---
        try:
            # Look for the Blur button with a short timeout
            wait_short = WebDriverWait(driver, 5)
            blur_button = wait_short.until(
                EC.presence_of_element_located((By.XPATH, "//div[@role='button' and .//text()='Blur'] | //*[contains(@class,'niO4u') and .//span[text()='Blur']] | //span[text()='Blur']"))
            )
            driver.execute_script("arguments[0].scrollIntoView(true);", blur_button)
            time.sleep(1)
            driver.execute_script("arguments[0].click();", blur_button)
            time.sleep(1)
            
            # Now click Off in the inline group or dropdown
            off_button = wait_short.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//div[@role='button' and .//text()='Off'] | //*[text()='Off']")
                )
            )
            driver.execute_script("arguments[0].click();", off_button)
            time.sleep(2)
        except Exception:
            logger.warning("SafeSearch Blur toggle not found or already off.")

        # --- Continue with scraping ---
        # Find all website title links to start
        title_links = driver.find_elements(By.XPATH, '//a[contains(@class, "EZAeBe")]')
        
        i = 0
        empty_scrolls = 0
        seen_urls = set()
        
        while len(results) < max_images:
            if i >= len(title_links):
                # Scroll to load more
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(1.5)
                title_links = driver.find_elements(By.XPATH, '//a[contains(@class, "EZAeBe")]')
                
                if i >= len(title_links):
                    empty_scrolls += 1
                    if empty_scrolls > 3:  # No new elements loaded
                        logger.warning("No more images found. Stopping scroll.")
                        break
                    continue
                empty_scrolls = 0
                
            link_el = title_links[i]
            i += 1
            
            try:
                # 1. Extract the actual website URL
                source_url_tmp = link_el.get_attribute("href")
                if source_url_tmp and "url?" in source_url_tmp:
                    parsed = urlparse.urlparse(source_url_tmp)
                    qs = parse_qs(parsed.query)
                    if "url" in qs: source_url_tmp = qs["url"][0]
                    elif "q" in qs: source_url_tmp = qs["q"][0]
                
                # 2. Dynamically walk up the DOM to find the matching large image
                img_url = None
                try:
                    container = link_el.find_element(By.XPATH, './ancestor::div[.//img][1]')
                    while container:
                        imgs = container.find_elements(By.XPATH, './/img')
                        valid_imgs = []
                        for img in imgs:
                            src = img.get_attribute("src")
                            if not src or (src.startswith("data:image") and len(src) < 2000):
                                continue
                                
                            h = img.get_attribute("height")
                            w = img.get_attribute("width")
                            if (h and h.isdigit() and int(h) > 24) or (w and w.isdigit() and int(w) > 24):
                                valid_imgs.append(img)
                                
                        if valid_imgs:
                            img_url = valid_imgs[0].get_attribute("src")
                            break
                        else:
                            try:
                                container = container.find_element(By.XPATH, './..')
                            except:
                                break
                except:
                    pass

                thumbnail_url = img_url
                if not thumbnail_url or thumbnail_url.startswith("data:image/gif"):
                    if source_url_tmp:
                        thumbnail_url = extract_fallback_thumbnail(source_url_tmp)
                    else:
                        thumbnail_url = DEFAULT_THUMB

                source_url = source_url_tmp
                
                # Check for duplicates to prevent scraping the same image multiple times
                unique_key = f"{source_url}_{thumbnail_url}"
                if unique_key in seen_urls:
                    continue

                published_date = None
                media_source = ""
                if fetch_metadata and source_url:
                    published_date, media_source = extract_metadata(source_url)

                if thumbnail_url:
                    seen_urls.add(unique_key)
                    results.append({
                        "thumbnail_url": thumbnail_url,
                        "source_url": source_url,
                        "published_date": published_date,
                        "media_source": media_source
                    })
                    logger.info(f"[{len(results)}/{max_images}] Got one image")

            except Exception as e:
                pass

    finally:
        driver.quit()
    print(f"loop exit with lenght of images {len(results)}")
    return results

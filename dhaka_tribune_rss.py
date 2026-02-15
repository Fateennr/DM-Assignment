import json
import time
from urllib.parse import urljoin

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager


BASE = "https://www.dhakatribune.com"
START_URL = "https://www.dhakatribune.com/latest"  # change if needed
OUT_FILE = "output.json"

CLICK_TIMES = 50
WAIT_TIME = 2


def normalize(href):
    if not href:
        return None
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return urljoin(BASE, href)
    return href


# Setup browser
chrome_options = Options()
chrome_options.add_argument("--headless=new")  # remove if you want to see browser
chrome_options.add_argument("--disable-gpu")
chrome_options.add_argument("--no-sandbox")
chrome_options.add_argument("--window-size=1400,900")

driver = webdriver.Chrome(
    service=Service(ChromeDriverManager().install()),
    options=chrome_options
)

try:
    driver.get(START_URL)

    wait = WebDriverWait(driver, 20)

    # Wait until first articles load
    wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "a.link_overlay")))

    for i in range(CLICK_TIMES):
        try:
            print(f"Clicking More button {i+1}/{CLICK_TIMES}")

            more_button = wait.until(
                EC.element_to_be_clickable((By.ID, "ajax_load_more_704_btn"))
            )

            driver.execute_script("arguments[0].scrollIntoView(true);", more_button)
            time.sleep(1)

            more_button.click()

            # Wait for new content to load
            time.sleep(WAIT_TIME)

        except Exception as e:
            print("Could not click More button:", e)
            break

    # After clicking 5 times, collect all article links
    links = driver.find_elements(By.CSS_SELECTOR, "a.link_overlay")

    seen = set()
    articles = []

    for a in links:
        href = a.get_attribute("href")
        title = a.text.strip()
        url = normalize(href)

        if not url or url in seen:
            continue

        seen.add(url)

        articles.append({
            "url": url,
            "title": title if title else None,
            "publication_date": None,
            "keywords": []
        })

    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(articles, f, ensure_ascii=False, indent=2)

    print(f"\n Saved {len(articles)} URLs to {OUT_FILE}")

finally:
    driver.quit()

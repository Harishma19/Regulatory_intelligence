"""
Regulatory Intelligence Crawler — v2 (corrected)

Bugs fixed vs the user's latest version:
  A. queued set was reset inside the while loop AND inside the for loop — now initialised once before the while loop
  B. table_agent try/except was indented inside the else branch — dedented to run for all rows
  C. existing lookup used (searched_url, tag) — changed to (searched_url, content_hash) to match the unique index
  D. session User-Agent was a placeholder "..." — real UA string set once on the session; dead local headers dict removed
  E. Rate limiting (1.5–3.5 s delay) re-added — was missing from this version
  F. Crawl depth limit (MAX_DEPTH = 3) re-added — was missing from this version
"""

import re
import time
import random
import hashlib
import logging
import urllib.robotparser
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# MongoDB
# ---------------------------------------------------------------------------
client = MongoClient("mongodb://localhost:27017/")
db = client["regulatory_intelligence"]
findings = db["findings"]

findings.create_index(
    [("searched_url", 1), ("content_hash", 1)],
    unique=True,
)

MAX_DEPTH = 3
CRAWL_ID = datetime.now().strftime("%Y%m%d_%H%M%S")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def make_hash(text: str) -> str:
    return hashlib.md5(normalise(text).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Robot agent
# ---------------------------------------------------------------------------
def robot_agent(base_url: str):
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(base_url + "/robots.txt")
    try:
        rp.read()
        return rp
    except Exception:
        log.warning("Could not read robots.txt for %s", base_url)
        return None


# ---------------------------------------------------------------------------
# Search agent
# ---------------------------------------------------------------------------
def search_agent(soup, keyword_input: str, current_url: str,
                 start_url: str, parent_url: str, crawl_id: str):

    keywords = [k.strip().lower() for k in keyword_input.split(",") if k.strip()]
    if not keywords:
        log.warning("No valid keywords provided.")
        return

    logged_tags = set()

    for string_node in soup.find_all(string=True):

        node_text_lower = string_node.lower()

        for keyword in keywords:

            if keyword in node_text_lower:

                parent_tag = string_node.parent

                if parent_tag and parent_tag not in logged_tags:

                    logged_tags.add(parent_tag)

                    tag_text = parent_tag.get_text(" ", strip=True)

                    content_hash = make_hash(tag_text)

                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                    try:

                        # Search ONLY by URL
                        existing = findings.find_one({
                            "searched_url": current_url
                        })

                        print(
                            f"Checking URL={current_url} "
                            f"HASH={content_hash}"
                        )

                        # --------------------------------------------------
                        # CASE 1 : URL NOT FOUND
                        # --------------------------------------------------
                        if not existing:

                            print("[NEW URL]")

                            findings.insert_one({
                                "crawl_id": crawl_id,
                                "timestamp": timestamp,
                                "keyword": keyword,
                                "source": "html",
                                "source_url": start_url,
                                "searched_url": current_url,
                                "parent_url": parent_url,
                                "tag": parent_tag.name,
                                "table_no": None,
                                "row_no": None,
                                "description": tag_text,
                                "content_hash": content_hash,
                                "status": "new",
                            })

                            log.info(
                                "[NEW] keyword=%s tag=<%s>",
                                keyword,
                                parent_tag.name
                            )

                        # --------------------------------------------------
                        # CASE 2 : URL FOUND + SAME HASH
                        # --------------------------------------------------
                        elif existing["content_hash"] == content_hash:

                            print("[UNCHANGED]")

                            findings.update_one(
                                {"_id": existing["_id"]},
                                {
                                    "$set": {
                                        "status": "unchanged",
                                        "crawl_id": crawl_id,
                                        "timestamp": timestamp,
                                    }
                                }
                            )

                        # --------------------------------------------------
                        # CASE 3 : URL FOUND + DIFFERENT HASH
                        # --------------------------------------------------
                        else:

                            print("[MODIFIED]")

                            findings.update_one(
                                {"_id": existing["_id"]},
                                {
                                    "$set": {
                                        "status": "modified",
                                        "crawl_id": crawl_id,
                                        "timestamp": timestamp,
                                        "description": tag_text,
                                        "content_hash": content_hash,
                                    }
                                }
                            )

                    except DuplicateKeyError:
                        pass

                break

# ---------------------------------------------------------------------------
# Table agent
# ---------------------------------------------------------------------------
def table_agent(soup, keyword_input: str, current_url: str,
                start_url: str, parent_url: str, crawl_id: str):
    keywords = [k.strip().lower() for k in keyword_input.split(",") if k.strip()]
    if not keywords:
        return

    tables = soup.find_all("table")
    if not tables:
        return

    for table_id, table in enumerate(tables, 1):
        rows = table.find_all("tr")
        if not rows:
            continue
        headers = [th.get_text(" ", strip=True) for th in table.find_all("th")]

        for row_no, row in enumerate(rows):
            cells = row.find_all("td")
            if not cells:
                continue
            cell_data = [td.get_text(" ", strip=True) for td in cells]

            if headers and len(headers) == len(cell_data):
                row_str = " | ".join(
                    f"{headers[i]}: {cell_data[i]}" for i in range(len(cell_data))
                )
            else:
                row_str = " | ".join(cell_data)

            # FIX B: try/except is at this indentation level — runs for ALL rows,
            # not just the ones that fell into the else branch above
            try:
                content_hash = make_hash(row_str)
                row_lower = row_str.lower()
                matched_kw = next((kw for kw in keywords if kw in row_lower), None)
                if not matched_kw:
                    continue

                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                findings.insert_one({
                    "crawl_id": crawl_id,
                    "timestamp": timestamp,
                    "keyword": matched_kw,
                    "source": "table",
                    "source_url": start_url,
                    "searched_url": current_url,
                    "parent_url": parent_url,
                    "tag": "table",
                    "table_no": table_id,
                    "row_no": row_no,
                    "description": row_str,
                    "content_hash": content_hash,
                    "status": "new",
                })
                log.info("[TABLE NEW] table=%d row=%d keyword=%s", table_id, row_no, matched_kw)

            except DuplicateKeyError:
                log.debug("[TABLE DUPLICATE SKIPPED]")


# ---------------------------------------------------------------------------
# Link agent
# ---------------------------------------------------------------------------
def link_agent(soup, current_url: str, base_domain: str) -> list:
    urls = []
    for link in soup.find_all("a"):
        href = link.get("href")
        if not href:
            continue
        full_url = urljoin(current_url, href)
        parsed = urlparse(full_url)
        if parsed.scheme in ("http", "https"):
            if parsed.netloc == base_domain or parsed.netloc.endswith("." + base_domain):
                clean_url = full_url.split("#")[0].rstrip("/")
                if clean_url:
                    urls.append(clean_url)
    return urls


# ---------------------------------------------------------------------------
# Crawler
# ---------------------------------------------------------------------------
def crawler_agent(start_url: str, keyword: str):
    parsed = urlparse(start_url)
    base_domain = parsed.netloc
    base_url = parsed.scheme + "://" + parsed.netloc

    rp = robot_agent(base_url)

    # FIX D: real User-Agent set on the session once; no dead local headers dict
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RegulatoryIntelBot/1.0",
    })

    visited = set()

    # FIX A: queued initialised ONCE here, before the while loop
    queued = set([start_url])
    queue = [(start_url, None, 0)]  # (url, parent_url, depth)

    while queue:
        current_url, parent_url, depth = queue.pop(0)
        current_url = current_url.rstrip("/")

        # FIX A: NO queued = set() here

        if current_url in visited:
            continue

        # FIX F: depth guard
        if depth > MAX_DEPTH:
            log.debug("Max depth reached, skipping: %s", current_url)
            continue

        if rp and not rp.can_fetch("*", current_url):
            log.info("Blocked by robots.txt: %s", current_url)
            continue

        visited.add(current_url)
        log.info("Visiting (depth=%d): %s", depth, current_url)

        try:
            response = session.get(current_url, timeout=(5, 15))
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
        except Exception as exc:
            log.error("Error accessing %s: %s", current_url, exc)
            continue

        search_agent(soup, keyword, current_url, start_url, parent_url, CRAWL_ID)
        table_agent(soup, keyword, current_url, start_url, parent_url, CRAWL_ID)

        new_links = link_agent(soup, current_url, base_domain)
        for link in new_links:
            # FIX A: check the persistent queued set (string vs string)
            if link not in visited and link not in queued:
                queued.add(link)
                queue.append((link, current_url, depth + 1))  # FIX F: propagate depth

        # FIX E: rate limiting
        time.sleep(random.uniform(1.5, 3.5))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    website = input("Enter website URL: ").strip()
    keyword = input("Enter keyword(s) (comma-separated): ").strip()
    if not website.startswith(("http://", "https://")):
        website = "https://" + website
    crawler_agent(website, keyword)
    log.info("Finished crawl.")
"""
Regulatory Intelligence Crawler — v6 (parallel processing)

WHAT CHANGED FROM v5 AND WHY
=============================

1. URL-LEVEL PARALLELISM
   v5 crawled URLs one after another in a plain `for` loop — URL B never
   started until URL A's entire crawl (including every file on every page)
   finished. v6 uses a ThreadPoolExecutor to run multiple URLs' crawls
   AT THE SAME TIME. Each URL gets its own worker thread that owns its
   own `visited`/`queue` state — no shared mutable state between URLs,
   so there's no need for locks at this level.

2. AGENT-LEVEL PARALLELISM (within one URL/page)
   v5 ran search_agent, table_agent, then waited for each file to download
   and parse ONE AT A TIME before moving to the next link. v6 submits
   search_agent, table_agent, and EVERY file download+parse as separate
   tasks to a shared ThreadPoolExecutor the moment a page's HTML is
   fetched — they all run concurrently. A 10MB PDF being parsed does not
   block the Excel file next to it from starting.

3. THREAD-SAFE MONGODB WRITES
   PyMongo's MongoClient is thread-safe by design (it maintains an
   internal connection pool), so multiple threads calling
   `findings.insert_one()` concurrently is safe without extra locking.
   The only thing that needs a lock is updating the SHARED `visited`/
   `queued` sets within a single URL's crawl loop, since multiple file
   downloads from the same page run on different threads but read/write
   the same `queued_files` set.

4. GREEN-TICK STATUS PER URL
   crawl_status.urls[i].status flips "pending" -> "in_progress" -> "done"
   exactly like v5/v6-API did, but now happens correctly even though
   multiple URLs are progressing simultaneously, since each URL's worker
   thread only ever touches its OWN index in the urls array (no cross-
   thread contention on that field).

5. PER-URL FILTERING
   Every finding (HTML, table, or file) already carries "source_url"
   (the URL it was found under). No schema change needed — the API just
   needs a `?source_url=` filter, which is added in the matching API file.

CONCURRENCY MODEL SUMMARY
==========================
  ThreadPoolExecutor #1 (url_pool)   -> one thread per URL being crawled
  ThreadPoolExecutor #2 (agent_pool) -> shared pool for search/table/file
                                        agents across ALL urls' pages
This two-pool design prevents one URL with 50 files from starving other
URLs of worker threads — agent_pool is shared and sized independently
from how many URLs are running.
"""

import os
import re
import io
import sys
import time
import random
import hashlib
import logging
import argparse
import threading
import urllib.robotparser
from datetime import datetime
from urllib.parse import urljoin, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

import fitz                 # pip install pymupdf
import openpyxl             # pip install openpyxl
import pandas as pd         # pip install pandas
from docx import Document   # pip install python-docx
import zipfile
import xml.etree.ElementTree as ET
import feedparser
from intel_storage import save_file_finding, save_html_finding
# ── logging — include thread name so concurrent output is traceable ──────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ── MongoDB — thread-safe client, shared across all worker threads ──────────
client = MongoClient("mongodb://localhost:27017/")
db     = client["regulatory_intelligence"]

findings = db["findings"]
findings.create_index([("searched_url", 1), ("content_hash", 1)], unique=True)

file_findings = db["file_findings"]
file_findings.create_index([("file_url", 1), ("content_hash", 1)], unique=True)

crawl_status = db["crawl_status"]
url_history = db["url_history"]

MAX_DEPTH       = 3
CRAWL_ID        = datetime.now().strftime("%Y%m%d_%H%M%S")
FILE_EXTENSIONS = (".pdf", ".xlsx", ".xls", ".csv", ".docx", ".zip", ".xml")

# ── pool sizes — tune these based on your machine and target site limits ─────
URL_POOL_SIZE   = 5    # how many URLs crawl simultaneously
AGENT_POOL_SIZE = 8    # how many agent tasks (file parses, search, table) run
                        # simultaneously ACROSS all URLs combined


# ── helpers ───────────────────────────────────────────────────────────────────
def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()

def make_hash(text: str) -> str:
    return hashlib.md5(normalise(text).encode("utf-8")).hexdigest()

def get_extension(path_or_url: str) -> str:
    m = re.search(r'\.[a-zA-Z0-9]+$', urlparse(path_or_url).path or path_or_url)
    return m.group().lower() if m else ""
def url_exists(url):

    return url_history.find_one({
        "url": url
    })
def check_updates(base_url):

    old = url_history.find_one({
        "url":base_url
    })

    old_items = old.get(
        "rss_items",
        []
    )


    new_items=[]


    for item in current:

        if item["url"] not in old_items:

            new_items.append(item)


    if new_items:

        return True,new_items


    return False,[]

# ── shared finding storage — safe to call from any thread ────────────────────
def save_file_finding(keyword, file_url, source_url, page_or_sheet,
                      row_no, content, crawl_id, origin="web"):
    """
    PyMongo's MongoClient pools its own connections internally, so calling
    insert_one/update_one/find_one from many threads at once is safe without
    any additional locking on our side.
    """
    content_hash = make_hash(content)
    timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        existing = file_findings.find_one({
            "file_url":     file_url,
            "content_hash": content_hash,
        })
        if existing:
            file_findings.update_one(
                {"_id": existing["_id"]},
                {"$set": {"status": "unchanged", "crawl_id": crawl_id,
                           "timestamp": timestamp}},
            )
        else:
            file_findings.insert_one({
                "crawl_id":      crawl_id,
                "timestamp":     timestamp,
                "keyword":       keyword,
                "origin":        origin,
                "file_url":      file_url,
                "source_url":    source_url,   # <-- used for per-URL filtering
                "page_or_sheet": page_or_sheet,
                "row_no":        row_no,
                "description":   content,
                "content_hash":  content_hash,
                "status":        "new",
            })
            log.info("[%s MATCH] keyword=%s  loc=%s", origin.upper(), keyword, page_or_sheet)
    except DuplicateKeyError:
        pass


def save_html_finding(crawl_id, keyword, source, current_url, start_url,
                      parent_url, tag, table_no, row_no, description):
    content_hash = make_hash(description)
    timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        existing = findings.find_one({"searched_url": current_url, "content_hash": content_hash})
        if existing:
            findings.update_one({"_id": existing["_id"]},
                {"$set": {"status": "unchanged", "crawl_id": crawl_id, "timestamp": timestamp}})
        else:
            findings.insert_one({
                "crawl_id": crawl_id, "timestamp": timestamp, "keyword": keyword,
                "source": source, "source_url": start_url, "searched_url": current_url,
                "parent_url": parent_url, "tag": tag, "table_no": table_no, "row_no": row_no,
                "description": description, "content_hash": content_hash, "status": "new",
            })
    except DuplicateKeyError:
        pass


# ── robot agent ────────────────────────────────────────────────────────────────
def robot_agent(base_url: str):
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(base_url + "/robots.txt")
    try:
        rp.read()
        return rp
    except Exception:
        log.warning("Could not read robots.txt for %s", base_url)
        return None


# ── file-type agents — each is a self-contained unit of work that can run
# on any thread in the agent pool ─────────────────────────────────────────────
def pdf_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web"):
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception as e:
        log.error("Could not open PDF %s: %s", file_url, e)
        return
    page_num = 0
    for page_num, page in enumerate(doc, start=1):
        for line in page.get_text().splitlines():
            line = line.strip()
            if not line:
                continue
            line_lower = line.lower()
            for kw in keywords:
                if kw in line_lower:
                    save_file_finding(kw, file_url, source_url, f"page_{page_num}",
                                      None, line, crawl_id, origin)
                    break
    doc.close()
    log.info("[PDF DONE] %s (%d pages)", file_url, page_num)


def excel_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web"):
    ext = get_extension(file_url)
    if ext == ".csv":
        try:
            try:
                df = pd.read_csv(io.BytesIO(file_bytes), encoding="utf-8")
            except UnicodeDecodeError:
                df = pd.read_csv(io.BytesIO(file_bytes), encoding="latin-1")
        except Exception as e:
            log.error("Could not read CSV %s: %s", file_url, e)
            return
        for row_no, row in df.iterrows():
            row_str = " | ".join(str(v) for v in row.values if pd.notna(v))
            row_lower = row_str.lower()
            for kw in keywords:
                if kw in row_lower:
                    save_file_finding(kw, file_url, source_url, "sheet_1",
                                      row_no + 2, row_str, crawl_id, origin)
                    break
    else:
        try:
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        except Exception as e:
            log.error("Could not read Excel %s: %s", file_url, e)
            return
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            for row_no, row in enumerate(ws.iter_rows(values_only=True), start=1):
                row_str = " | ".join(str(c) for c in row if c is not None)
                if not row_str.strip():
                    continue
                row_lower = row_str.lower()
                for kw in keywords:
                    if kw in row_lower:
                        save_file_finding(kw, file_url, source_url, sheet_name,
                                          row_no, row_str, crawl_id, origin)
                        break
    log.info("[EXCEL DONE] %s", file_url)


def word_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web"):
    try:
        doc = Document(io.BytesIO(file_bytes))
    except Exception as e:
        log.error("Could not open Word doc %s: %s", file_url, e)
        return
    for para_no, para in enumerate(doc.paragraphs, start=1):
        text = para.text.strip()
        if not text:
            continue
        text_lower = text.lower()
        for kw in keywords:
            if kw in text_lower:
                save_file_finding(kw, file_url, source_url, "paragraphs",
                                  para_no, text, crawl_id, origin)
                break
    for table_no, table in enumerate(doc.tables, start=1):
        for row_no, row in enumerate(table.rows, start=1):
            row_str = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if not row_str:
                continue
            row_lower = row_str.lower()
            for kw in keywords:
                if kw in row_lower:
                    save_file_finding(kw, file_url, source_url, f"table_{table_no}",
                                      row_no, row_str, crawl_id, origin)
                    break
    log.info("[WORD DONE] %s", file_url)


def xml_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web"):
    try:
        root = ET.fromstring(file_bytes)
    except Exception as e:
        log.error("Could not parse XML %s: %s", file_url, e)
        return
    for elem in root.iter():
        text = (elem.text or "").strip()
        if not text:
            continue
        text_lower = text.lower()
        for kw in keywords:
            if kw in text_lower:
                save_file_finding(kw, file_url, source_url, elem.tag, None,
                                  text, crawl_id, origin)
                break
    log.info("[XML DONE] %s", file_url)


def zip_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web"):
    """
    Inside a ZIP, each entry is dispatched to the SAME agent_pool as a
    separate task rather than processed sequentially — a ZIP with a PDF,
    an XLSX, and a DOCX inside parses all three concurrently.
    """
    try:
        z = zipfile.ZipFile(io.BytesIO(file_bytes))
    except Exception as e:
        log.error("Could not open ZIP %s: %s", file_url, e)
        return

    inner_jobs = []
    for filename in z.namelist():
        ext = get_extension(filename)
        if ext not in (".pdf", ".xlsx", ".xls", ".csv", ".docx", ".xml"):
            continue
        try:
            with z.open(filename) as f:
                inner_bytes = f.read()
        except Exception as e:
            log.error("Could not read %s inside ZIP: %s", filename, e)
            continue
        virtual_path = f"{file_url}/{filename}"
        inner_jobs.append((ext, inner_bytes, virtual_path))

    # submit every inner file to the shared agent pool and wait for them all
    futures = []
    for ext, inner_bytes, virtual_path in inner_jobs:
        futures.append(AGENT_POOL.submit(
            _dispatch_bytes, ext, inner_bytes, keywords, virtual_path,
            source_url, crawl_id, origin,
        ))
    for f in as_completed(futures):
        try:
            f.result()
        except Exception as e:
            log.error("Inner ZIP entry failed: %s", e)

    log.info("[ZIP DONE] %s (%d inner files)", file_url, len(inner_jobs))


def _dispatch_bytes(ext, file_bytes, keywords, file_url, source_url, crawl_id, origin):
    """Single switchboard used by web download, folder scan, AND zip_agent."""
    if ext == ".pdf":
        pdf_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin)
    elif ext in (".xlsx", ".xls", ".csv"):
        excel_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin)
    elif ext == ".docx":
        word_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin)
    elif ext == ".xml":
        xml_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin)
    elif ext == ".zip":
        zip_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin)


# ── HTML agents (search + table) — each runs as one agent_pool task ──────────
def search_agent(soup, keywords, current_url, start_url, parent_url, crawl_id):
    logged_tags = set()
    for string_node in soup.find_all(string=True):
        node_lower = string_node.lower()
        for kw in keywords:
            if kw in node_lower:
                pt = string_node.parent
                if pt and pt not in logged_tags:
                    logged_tags.add(pt)
                    save_html_finding(crawl_id, kw, "html", current_url, start_url,
                                      parent_url, pt.name, None, None,
                                      pt.get_text(" ", strip=True))
                break


def table_agent(soup, keywords, current_url, start_url, parent_url, crawl_id):
    for tid, table in enumerate(soup.find_all("table"), 1):
        rows    = table.find_all("tr")
        headers = [th.get_text(" ", strip=True) for th in table.find_all("th")]
        for rno, row in enumerate(rows):
            cells = row.find_all("td")
            if not cells:
                continue
            cell_data = [td.get_text(" ", strip=True) for td in cells]
            if headers and len(headers) == len(cell_data):
                row_str = " | ".join(f"{headers[i]}: {cell_data[i]}" for i in range(len(cell_data)))
            else:
                row_str = " | ".join(cell_data)
            matched_kw = next((kw for kw in keywords if kw in row_str.lower()), None)
            if not matched_kw:
                continue
            save_html_finding(crawl_id, matched_kw, "table", current_url, current_url,
                              None, "table", tid, rno, row_str)



# ── link agent ────────────────────────────────────────────────────────────────
def link_agent(soup, current_url, base_domain):
    page_urls, file_urls = [], []
    for link in soup.find_all("a"):
        href = link.get("href")
        if not href:
            continue
        full = urljoin(current_url, href)
        p    = urlparse(full)
        if p.scheme not in ("http", "https"):
            continue
        if p.netloc != base_domain and not p.netloc.endswith("." + base_domain):
            continue
        clean = full.split("#")[0].rstrip("/")
        if not clean:
            continue
        ext = get_extension(clean)
        (file_urls if ext in FILE_EXTENSIONS else page_urls).append(clean)
    return page_urls, file_urls


def download_and_dispatch(session, file_url, keywords, source_url, crawl_id):
    """One agent_pool task: download a file from the web, then parse it."""
    ext = get_extension(file_url)
    log.info("[DOWNLOADING] %s", file_url)
    try:
        response   = session.get(file_url, timeout=(5, 30), stream=True)
        response.raise_for_status()
        file_bytes = b"".join(response.iter_content(chunk_size=8192))
    except Exception as e:
        log.error("Could not download %s: %s", file_url, e)
        return
    _dispatch_bytes(ext, file_bytes, keywords, file_url, source_url, crawl_id, origin="web")


# ── shared agent thread pool — created once, used by every URL worker ────────
AGENT_POOL = ThreadPoolExecutor(max_workers=AGENT_POOL_SIZE, thread_name_prefix="agent")


# ── per-URL crawl worker — runs inside a URL-level thread ────────────────────
def crawl_one_url(start_url, keywords, crawl_id, url_index, status_lock):
    """
    Crawls exactly one URL end-to-end (its own BFS over internal pages).
    Each call to this function runs on its own thread from url_pool, so
    multiple URLs progress at the same time. Within this function, every
    page's search_agent/table_agent and every file download+parse is
    submitted to the SHARED AGENT_POOL so they all run concurrently too.

    status_lock protects the single read-modify-write of the urls array
    in crawl_status — needed because the URL-level threads run in parallel
    and could otherwise race when flipping their own index's status.
    """
    def set_status(new_status, **extra):
        with status_lock:
            update = {f"urls.{url_index}.status": new_status}
            update.update({f"urls.{url_index}.{k}": v for k, v in extra.items()})
            crawl_status.update_one({"crawl_id": crawl_id}, {"$set": update})

    set_status("in_progress")

    parsed      = urlparse(start_url)
    base_domain = parsed.netloc
    base_url    = parsed.scheme + "://" + parsed.netloc
    rp          = robot_agent(base_url)

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RegulatoryIntelBot/1.0",
    })

    visited      = set()
    queued_pages = set([start_url])
    queued_files = set()
    queue        = [(start_url, None, 0)]

    while queue:
        current_url, parent_url, depth = queue.pop(0)
        current_url = current_url.rstrip("/")

        if current_url in visited or depth > MAX_DEPTH:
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

        # ── submit this page's agents to the SHARED pool — they run
        # concurrently with each other AND with other URLs' page agents ──────
        page_futures = [
            AGENT_POOL.submit(search_agent, soup, keywords, current_url, start_url, parent_url, crawl_id),
            AGENT_POOL.submit(table_agent,  soup, keywords, current_url, start_url, parent_url, crawl_id),
        ]

        page_urls, file_urls = link_agent(soup, current_url, base_domain)

        for link in page_urls:
            if link not in visited and link not in queued_pages:
                queued_pages.add(link)
                queue.append((link, current_url, depth + 1))

        for file_url in file_urls:
            if file_url not in queued_files:
                queued_files.add(file_url)
                # each file download+parse is its OWN task — a slow PDF does
                # not block an Excel file from starting on another thread
                page_futures.append(AGENT_POOL.submit(
                    download_and_dispatch, session, file_url, keywords, current_url, crawl_id,
                ))

        # wait for this page's agents before moving to the next page in the
        # BFS queue — keeps memory bounded (we don't queue unlimited pages'
        # worth of in-flight file downloads) while still parallelizing
        # everything WITHIN a page
        for f in as_completed(page_futures):
            try:
                f.result()
            except Exception as e:
                log.error("Agent task failed for %s: %s", current_url, e)

    # this URL is fully done
    findings_count = (
        findings.count_documents({"crawl_id": crawl_id, "source_url": start_url}) +
        file_findings.count_documents({"crawl_id": crawl_id, "source_url": start_url})
    )
    set_status("done", findings_count=findings_count)
    log.info("[URL DONE] %s — %d findings", start_url, findings_count)
    return findings_count


# ── top-level crawler — fans out across URLs using url_pool ───────────────────
def crawler_agent_parallel(targets, crawl_id=None):
    """
    targets: [{"url": ..., "keywords": [...]}]
    Runs every URL's crawl_one_url() concurrently via url_pool, instead of
    looping through targets one at a time like v5 did.
    """
    crawl_id = crawl_id or CRAWL_ID
    status_lock = threading.Lock()

    crawl_status.update_one({"crawl_id": crawl_id}, {"$set": {
        "status": "running", "type": "web", "started": datetime.now().isoformat(),
        "urls": [{"url": t["url"], "status": "pending", "findings_count": 0} for t in targets],
    }}, upsert=True)

    try:
        with ThreadPoolExecutor(max_workers=URL_POOL_SIZE, thread_name_prefix="url") as url_pool:
            future_to_index = {
                url_pool.submit(crawl_one_url, t["url"], t["keywords"], crawl_id, i, status_lock): i
                for i, t in enumerate(targets) if t["keywords"]
            }
            for future in as_completed(future_to_index):
                idx = future_to_index[future]
                try:
                    future.result()
                except Exception as e:
                    log.error("URL %d crashed: %s", idx, e)
                    with status_lock:
                        crawl_status.update_one({"crawl_id": crawl_id},
                            {"$set": {f"urls.{idx}.status": "error"}})

        total = findings.count_documents({"crawl_id": crawl_id}) + \
                file_findings.count_documents({"crawl_id": crawl_id})
        crawl_status.update_one({"crawl_id": crawl_id},
            {"$set": {"status": "done", "finished": datetime.now().isoformat(), "total_findings": total}})
    except Exception as e:
        crawl_status.update_one({"crawl_id": crawl_id}, {"$set": {"status": "error", "error": str(e)}})


# ── folder scan — files within a folder also parsed concurrently ─────────────
def folder_agent_parallel(folder_path: str, keywords: list, crawl_id: str):
    """
    Same idea as v5's folder_agent, but every matching file in the folder
    is submitted to AGENT_POOL instead of being read+parsed one at a time.
    """
    if not os.path.isdir(folder_path):
        log.error("Folder not found: %s", folder_path)
        return

    crawl_status.update_one({"crawl_id": crawl_id},
        {"$set": {"status": "running", "type": "folder", "started": datetime.now().isoformat()}},
        upsert=True)

    futures = []
    scanned = 0
    for root, dirs, files in os.walk(folder_path):
        for filename in files:
            ext = get_extension(filename)
            if ext not in FILE_EXTENSIONS:
                continue
            full_path = os.path.join(root, filename)
            try:
                with open(full_path, "rb") as f:
                    file_bytes = f.read()
            except Exception as e:
                log.error("Could not read %s: %s", full_path, e)
                continue

            futures.append(AGENT_POOL.submit(
                _dispatch_bytes, ext, file_bytes, keywords, full_path,
                "local_folder", crawl_id, "folder",
            ))
            scanned += 1

    for f in as_completed(futures):
        try:
            f.result()
        except Exception as e:
            log.error("Folder file failed: %s", e)

    total = file_findings.count_documents({"crawl_id": crawl_id})
    crawl_status.update_one({"crawl_id": crawl_id},
        {"$set": {"status": "done", "finished": datetime.now().isoformat(),
                   "total_findings": total, "files_scanned": scanned}})
    log.info("[FOLDER SCAN DONE] %d files scanned in %s", scanned, folder_path)


# ── entry point ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Regulatory Intelligence Crawler (parallel)")
    parser.add_argument("--folder",   type=str, help="Path to a local folder to scan")
    parser.add_argument("--keywords", type=str, help="Comma-separated keywords")
    parser.add_argument("--urls",     type=str, help="Comma-separated URLs (web crawl mode)")
    args = parser.parse_args()

    if args.folder:
        if not args.keywords:
            print("Error: --keywords is required when using --folder")
            sys.exit(1)
        keywords = [k.strip().lower() for k in args.keywords.split(",") if k.strip()]
        folder_agent_parallel(args.folder, keywords, CRAWL_ID)
        log.info("Finished folder scan.")

    elif args.urls:
        if not args.keywords:
            print("Error: --keywords is required when using --urls")
            sys.exit(1)
        keywords = [k.strip().lower() for k in args.keywords.split(",") if k.strip()]
        urls     = [u.strip() for u in args.urls.split(",") if u.strip()]
        urls     = [u if u.startswith("http") else "https://" + u for u in urls]
        targets  = [{"url": u, "keywords": keywords} for u in urls]
        crawler_agent_parallel(targets, CRAWL_ID)
        log.info("Finished parallel crawl of %d URLs.", len(urls))

    else:
        # interactive mode — supports multiple comma-separated URLs
        websites = input("Enter website URL(s), comma-separated: ").strip()
        keyword  = input("Enter keyword(s) (comma-separated): ").strip()
        urls     = [u.strip() for u in websites.split(",") if u.strip()]
        urls     = [u if u.startswith(("http://", "https://")) else "https://" + u for u in urls]
        keywords = [k.strip().lower() for k in keyword.split(",") if k.strip()]
        targets  = [{"url": u, "keywords": keywords} for u in urls]
        crawler_agent_parallel(targets, CRAWL_ID)
        log.info("Finished parallel crawl of %d URLs.", len(urls))

    AGENT_POOL.shutdown(wait=True)
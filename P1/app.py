"""
Regulatory Intelligence API — v8 (parallel crawling)

Changes from v7:
  - run_crawl() now uses the SAME ThreadPoolExecutor-based parallel engine
    as regulatory_crawler_v6.py — URLs crawl simultaneously, and within
    each URL, search/table/file agents run concurrently via a shared
    agent pool. This replaces the old sequential `for target in targets`
    loop entirely.
  - GET /findings and /file-findings now accept ?source_url=... so the
    frontend can filter results down to exactly one URL from the sidebar
    list — this is what powers "click a URL, see only its findings".
  - crawl_status.urls[i] continues to flip pending -> in_progress -> done,
    but now multiple indices can be "in_progress" AT THE SAME TIME since
    URLs run in parallel threads rather than one after another.
  - Added XML and ZIP file support (matching the crawler), with ZIP files
    recursively unpacked and every inner file dispatched to the same
    agent pool.
"""

import os
import re
import io
import time
import random
import hashlib
import logging
import shutil
import tempfile
import threading
import zipfile
import xml.etree.ElementTree as ET
import urllib.robotparser
from datetime import datetime
from urllib.parse import urljoin, urlparse
from typing import List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup
from fastapi import FastAPI, Query, BackgroundTasks, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from bson import ObjectId
from pymongo import MongoClient, TEXT
from pymongo.errors import ServerSelectionTimeoutError, DuplicateKeyError

import fitz
import openpyxl
import pandas as pd
from docx import Document

logging.basicConfig(level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s")
log = logging.getLogger(__name__)

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client        = MongoClient("mongodb://localhost:27017/", serverSelectionTimeoutMS=3000)
db            = client["regulatory_intelligence"]
findings      = db["findings"]
file_findings = db["file_findings"]
documents     = db["documents"]
crawl_status  = db["crawl_status"]
url_history = db["url_history"]

findings.create_index([("searched_url", 1), ("content_hash", 1)], unique=True)
file_findings.create_index([("file_url", 1), ("content_hash", 1)], unique=True)
documents.create_index([("file_url", 1), ("content_hash", 1)], unique=True)
try:
    documents.create_index([("content", TEXT)], name="content_text_index", default_language="english")
except Exception:
    pass
findings.create_index([("timestamp", 1)])
file_findings.create_index([("timestamp", 1)])
findings.create_index([("source_url", 1)])        # NEW — speeds up per-URL filtering
file_findings.create_index([("source_url", 1)])   # NEW

FILE_EXTENSIONS = (".pdf", ".xlsx", ".xls", ".csv", ".docx", ".zip", ".xml")
MAX_DEPTH       = 3

# pool sizes — tune for your machine / target site rate limits
URL_POOL_SIZE   = 5
AGENT_POOL_SIZE = 8
AGENT_POOL      = ThreadPoolExecutor(max_workers=AGENT_POOL_SIZE, thread_name_prefix="agent")

@app.on_event("startup")
def check_db():
    try:
        client.admin.command("ping")
        log.info("MongoDB connected")
    except ServerSelectionTimeoutError:
        raise RuntimeError("Cannot connect to MongoDB")

@app.on_event("shutdown")
def shutdown_pool():
    AGENT_POOL.shutdown(wait=False)

# ── helpers ───────────────────────────────────────────────────────────────────
def normalise(text):
    return re.sub(r"\s+", " ", text).strip().lower()
def make_hash(text):
    return hashlib.md5(normalise(text).encode()).hexdigest()
def get_extension(path_or_url):
    m = re.search(r'\.[a-zA-Z0-9]+$', urlparse(path_or_url).path or path_or_url)
    return m.group().lower() if m else ""


# ── shared finding storage — thread-safe via PyMongo's internal pool ─────────
def store_finding(crawl_id, keyword, source, current_url, start_url, parent_url,
                  tag, table_no, row_no, description):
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

def store_file_finding(crawl_id, keyword, file_url, source_url, page_or_sheet,
                       row_no, content, origin="web"):
    content_hash = make_hash(content)
    timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        existing = file_findings.find_one({"file_url": file_url, "content_hash": content_hash})
        if existing:
            file_findings.update_one({"_id": existing["_id"]},
                {"$set": {"status": "unchanged", "crawl_id": crawl_id, "timestamp": timestamp}})
        else:
            file_findings.insert_one({
                "crawl_id": crawl_id, "timestamp": timestamp, "keyword": keyword,
                "origin": origin, "file_url": file_url, "source_url": source_url,
                "page_or_sheet": page_or_sheet, "row_no": row_no,
                "description": content, "content_hash": content_hash, "status": "new",
            })
    except DuplicateKeyError:
        pass


# ── file-type agents ──────────────────────────────────────────────────────────
def pdf_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin):
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception as e:
        log.error("PDF open failed %s: %s", file_url, e); return
    for pno, page in enumerate(doc, 1):
        for line in page.get_text().splitlines():
            line = line.strip()
            if not line: continue
            for kw in keywords:
                if kw in line.lower():
                    store_file_finding(crawl_id, kw, file_url, source_url, f"page_{pno}", None, line, origin)
                    break
    doc.close()

def excel_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin):
    ext = get_extension(file_url)
    if ext == ".csv":
        try:
            try: df = pd.read_csv(io.BytesIO(file_bytes), encoding="utf-8")
            except UnicodeDecodeError: df = pd.read_csv(io.BytesIO(file_bytes), encoding="latin-1")
        except Exception as e:
            log.error("CSV read failed %s: %s", file_url, e); return
        for rno, row in df.iterrows():
            row_str = " | ".join(str(v) for v in row.values if pd.notna(v))
            for kw in keywords:
                if kw in row_str.lower():
                    store_file_finding(crawl_id, kw, file_url, source_url, "sheet_1", rno+2, row_str, origin)
                    break
    else:
        try:
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        except Exception as e:
            log.error("Excel read failed %s: %s", file_url, e); return
        for sname in wb.sheetnames:
            for rno, row in enumerate(wb[sname].iter_rows(values_only=True), 1):
                row_str = " | ".join(str(c) for c in row if c is not None)
                if not row_str.strip(): continue
                for kw in keywords:
                    if kw in row_str.lower():
                        store_file_finding(crawl_id, kw, file_url, source_url, sname, rno, row_str, origin)
                        break

def word_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin):
    try:
        doc = Document(io.BytesIO(file_bytes))
    except Exception as e:
        log.error("Word read failed %s: %s", file_url, e); return
    for pno, para in enumerate(doc.paragraphs, 1):
        text = para.text.strip()
        if not text: continue
        for kw in keywords:
            if kw in text.lower():
                store_file_finding(crawl_id, kw, file_url, source_url, "paragraphs", pno, text, origin)
                break
    for tno, table in enumerate(doc.tables, 1):
        for rno, row in enumerate(table.rows, 1):
            row_str = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if not row_str: continue
            for kw in keywords:
                if kw in row_str.lower():
                    store_file_finding(crawl_id, kw, file_url, source_url, f"table_{tno}", rno, row_str, origin)
                    break

def xml_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin):
    try:
        root = ET.fromstring(file_bytes)
    except Exception as e:
        log.error("XML parse failed %s: %s", file_url, e); return
    for elem in root.iter():
        text = (elem.text or "").strip()
        if not text: continue
        for kw in keywords:
            if kw in text.lower():
                store_file_finding(crawl_id, kw, file_url, source_url, elem.tag, None, text, origin)
                break

def zip_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin):
    """Unpacks a ZIP and dispatches every inner file to the SHARED agent pool
    concurrently — a ZIP with 5 PDFs inside parses all 5 at once."""
    try:
        z = zipfile.ZipFile(io.BytesIO(file_bytes))
    except Exception as e:
        log.error("ZIP open failed %s: %s", file_url, e); return

    futures = []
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
        futures.append(AGENT_POOL.submit(
            dispatch_file_bytes, inner_bytes, ext, keywords, virtual_path, source_url, crawl_id, origin,
        ))
    for f in as_completed(futures):
        try: f.result()
        except Exception as e: log.error("Inner ZIP entry failed: %s", e)


def dispatch_file_bytes(file_bytes, ext, keywords, file_url, source_url, crawl_id, origin):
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


# ── HTML agents — each call is one agent_pool task ────────────────────────────
def search_agent(soup, keywords, current_url, start_url, parent_url, crawl_id):
    logged_tags = set()
    for string_node in soup.find_all(string=True):
        node_lower = string_node.lower()
        for kw in keywords:
            if kw in node_lower:
                pt = string_node.parent
                if pt and pt not in logged_tags:
                    logged_tags.add(pt)
                    store_finding(crawl_id, kw, "html", current_url, start_url,
                                  parent_url, pt.name, None, None, pt.get_text(" ", strip=True))
                break

def table_agent(soup, keywords, current_url, start_url, parent_url, crawl_id):
    for tid, table in enumerate(soup.find_all("table"), 1):
        rows    = table.find_all("tr")
        headers = [th.get_text(" ", strip=True) for th in table.find_all("th")]
        for rno, row in enumerate(rows):
            cells = row.find_all("td")
            if not cells: continue
            cell_data = [td.get_text(" ", strip=True) for td in cells]
            if headers and len(headers) == len(cell_data):
                row_str = " | ".join(f"{headers[i]}: {cell_data[i]}" for i in range(len(cell_data)))
            else:
                row_str = " | ".join(cell_data)
            matched_kw = next((kw for kw in keywords if kw in row_str.lower()), None)
            if not matched_kw:
                continue
            store_finding(crawl_id, matched_kw, "table", current_url, start_url,
                          parent_url, "table", tid, rno, row_str)

def link_agent(soup, current_url, base_domain):
    page_urls, file_urls = [], []
    for link in soup.find_all("a"):
        href = link.get("href")
        if not href: continue
        full = urljoin(current_url, href)
        p    = urlparse(full)
        if p.scheme not in ("http","https"): continue
        if p.netloc != base_domain and not p.netloc.endswith("." + base_domain): continue
        clean = full.split("#")[0].rstrip("/")
        if not clean: continue
        ext = get_extension(clean)
        (file_urls if ext in FILE_EXTENSIONS else page_urls).append(clean)
    return page_urls, file_urls

def download_and_dispatch(session, file_url, keywords, source_url, crawl_id):
    """One agent_pool task: download then parse — runs concurrently with
    other files' downloads and with search_agent/table_agent for this page."""
    ext = get_extension(file_url)
    try:
        r = session.get(file_url, timeout=(5,30), stream=True)
        r.raise_for_status()
        file_bytes = b"".join(r.iter_content(8192))
    except Exception as e:
        log.error("Download failed %s: %s", file_url, e); return
    dispatch_file_bytes(file_bytes, ext, keywords, file_url, source_url, crawl_id, origin="web")

def robot_agent(base_url):
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(base_url + "/robots.txt")
    try: rp.read(); return rp
    except: return None


# ── per-URL crawl worker — one of these runs per URL, in its own thread ──────
def crawl_one_url(start_url, keywords, crawl_id, url_index, status_lock):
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
    session.headers.update({"User-Agent": "Mozilla/5.0 RegulatoryIntelBot/1.0"})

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
            continue

        visited.add(current_url)
        crawl_status.update_one({"crawl_id": crawl_id},
            {"$set": {f"urls.{url_index}.current_page": current_url,
                       f"urls.{url_index}.pages_visited": len(visited)}})

        try:
            resp = session.get(current_url, timeout=(5,15))
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
        except Exception as e:
            log.error("Error %s: %s", current_url, e); continue

        # this page's agents run concurrently with each other AND with
        # other URLs' page agents, since they all share AGENT_POOL
        page_futures = [
            AGENT_POOL.submit(search_agent, soup, keywords, current_url, start_url, parent_url, crawl_id),
            AGENT_POOL.submit(table_agent,  soup, keywords, current_url, start_url, parent_url, crawl_id),
        ]

        page_urls, file_urls = link_agent(soup, current_url, base_domain)

        for link in page_urls:
            if link not in visited and link not in queued_pages:
                queued_pages.add(link); queue.append((link, current_url, depth+1))
        for fu in file_urls:
            if fu not in queued_files:
                queued_files.add(fu)
                page_futures.append(AGENT_POOL.submit(
                    download_and_dispatch, session, fu, keywords, current_url, crawl_id,
                ))

        for f in as_completed(page_futures):
            try: f.result()
            except Exception as e: log.error("Agent task failed: %s", e)

    findings_count = (
        findings.count_documents({"crawl_id": crawl_id, "source_url": start_url}) +
        file_findings.count_documents({"crawl_id": crawl_id, "source_url": start_url})
    )
    set_status("done", findings_count=findings_count)
    return findings_count


# ── top-level parallel crawl runner — called from the background task ────────
def run_crawl(crawl_id, targets):
    """
    targets: [{"url": ..., "keywords": [...]}]
    Replaces the old sequential `for target in targets` loop — every
    target's crawl_one_url() now runs on its OWN thread, all simultaneously,
    via url_pool. This is the core of the parallelism requirement.
    """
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


# ── folder scan — files parsed concurrently too ───────────────────────────────
def run_folder_scan(crawl_id, folder_path, keywords, cleanup=False):
    crawl_status.update_one({"crawl_id": crawl_id},
        {"$set": {"status": "running", "type": "folder", "started": datetime.now().isoformat()}}, upsert=True)

    futures, scanned = [], 0
    try:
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
                    log.error("Read failed %s: %s", full_path, e); continue

                display_path = os.path.relpath(full_path, folder_path)
                futures.append(AGENT_POOL.submit(
                    dispatch_file_bytes, file_bytes, ext, keywords, display_path,
                    "local_folder", crawl_id, "folder",
                ))
                scanned += 1
                crawl_status.update_one({"crawl_id": crawl_id},
                    {"$set": {"pages_visited": scanned, "current_url": display_path}})

        for f in as_completed(futures):
            try: f.result()
            except Exception as e: log.error("Folder file failed: %s", e)

        total = file_findings.count_documents({"crawl_id": crawl_id})
        crawl_status.update_one({"crawl_id": crawl_id},
            {"$set": {"status": "done", "finished": datetime.now().isoformat(),
                       "total_findings": total, "files_scanned": scanned}})
    except Exception as e:
        crawl_status.update_one({"crawl_id": crawl_id}, {"$set": {"status": "error", "error": str(e)}})
    finally:
        if cleanup and os.path.isdir(folder_path):
            shutil.rmtree(folder_path, ignore_errors=True)


# ── API models ────────────────────────────────────────────────────────────────
class CrawlTarget(BaseModel):
    url: str
    extra_keywords: List[str] = []

class CrawlRequest(BaseModel):
    shared_keywords: List[str] = []
    targets: List[CrawlTarget]

class FolderPathRequest(BaseModel):
    folder_path: str
    keywords: List[str]

class BulkDeleteRequest(BaseModel):
    collection: str
    ids: List[str]

class FilterScope(BaseModel):
    keyword:    Optional[str] = None
    crawl_id:   Optional[str] = None
    source_url: Optional[str] = None     # NEW — scope by which URL produced it
    date_from:  Optional[str] = None
    date_to:    Optional[str] = None
    origin:     Optional[str] = None
    source:     Optional[str] = None
    file_type:  Optional[str] = None

class BulkKeepRequest(BaseModel):
    collection: str
    ids: List[str]
    scope: FilterScope = FilterScope()


# ── crawl endpoint ─────────────────────────────────────────────────────────────
@app.post("/crawl")
def start_crawl(body: CrawlRequest, background_tasks: BackgroundTasks):
    crawl_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    shared   = [k.strip().lower() for k in body.shared_keywords if k.strip()]

    targets = []
    for t in body.targets:
        url = t.url.strip()
        if not url:
            continue
        if not url.startswith("http"):
            url = "https://" + url
        extra  = [k.strip().lower() for k in t.extra_keywords if k.strip()]
        merged = list(dict.fromkeys(shared + extra))
        targets.append({"url": url, "keywords": merged})

    if not targets:
        raise HTTPException(400, "At least one URL is required")
    if not any(t["keywords"] for t in targets):
        raise HTTPException(400, "At least one keyword (shared or per-URL) is required")

    # run_crawl() itself fans out across targets in parallel — the
    # background task here just kicks that off without blocking the request
    background_tasks.add_task(run_crawl, crawl_id, targets)
    return {"crawl_id": crawl_id, "status": "started", "targets": len(targets)}


@app.post("/scan-folder/upload")
async def scan_folder_upload(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    keywords: str = Form(...),
):
    kw_list = [k.strip().lower() for k in keywords.split(",") if k.strip()]
    if not kw_list:
        raise HTTPException(400, "At least one keyword is required")

    crawl_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_dir = tempfile.mkdtemp(prefix="folder_scan_")

    saved_count = 0
    for upload in files:
        relative_path = upload.filename.replace("\\", "/")
        dest_path      = os.path.join(temp_dir, relative_path)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        try:
            content = await upload.read()
            with open(dest_path, "wb") as f:
                f.write(content)
            saved_count += 1
        except Exception as e:
            log.error("Could not save upload %s: %s", upload.filename, e)

    background_tasks.add_task(run_folder_scan, crawl_id, temp_dir, kw_list, True)
    return {"crawl_id": crawl_id, "status": "started", "files_received": saved_count}


@app.post("/scan-folder/path")
def scan_folder_path(body: FolderPathRequest, background_tasks: BackgroundTasks):
    if not os.path.isdir(body.folder_path):
        raise HTTPException(404, f"Folder not found: {body.folder_path}")
    kw_list = [k.strip().lower() for k in body.keywords if k.strip()]
    if not kw_list:
        raise HTTPException(400, "At least one keyword is required")
    crawl_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    background_tasks.add_task(run_folder_scan, crawl_id, body.folder_path, kw_list, False)
    return {"crawl_id": crawl_id, "status": "started", "folder_path": body.folder_path}


@app.get("/crawl-status/{crawl_id}")
def get_crawl_status(crawl_id: str):
    doc = crawl_status.find_one({"crawl_id": crawl_id})
    if not doc:
        return {"status": "not_found"}
    doc["_id"] = str(doc["_id"])
    return doc


# ── query builder — now includes source_url for per-URL filtering ────────────
def _date_filter(date_from, date_to):
    q = {}
    if date_from:
        q["$gte"] = date_from + " 00:00:00" if len(date_from) == 10 else date_from
    if date_to:
        q["$lte"] = date_to + " 23:59:59" if len(date_to) == 10 else date_to
    return {"timestamp": q} if q else {}

def _build_query(keyword=None, crawl_id=None, source=None, origin=None,
                 file_type=None, date_from=None, date_to=None, source_url=None):
    q = {}
    if keyword:    q["keyword"]    = keyword
    if crawl_id:   q["crawl_id"]   = crawl_id
    if source:     q["source"]     = source
    if origin:     q["origin"]     = origin
    if source_url: q["source_url"] = source_url   # NEW — exact URL match
    if file_type:
        ext = file_type if file_type.startswith(".") else "." + file_type
        q["file_url"] = {"$regex": f"\\{ext}($|\\?)", "$options": "i"}
    q.update(_date_filter(date_from, date_to))
    return q


@app.get("/findings")
def get_findings(
    keyword:    str = Query(None),
    crawl_id:   str = Query(None),
    source:     str = Query(None),
    source_url: str = Query(None, description="Filter to findings from exactly this URL"),
    date_from:  str = Query(None),
    date_to:    str = Query(None),
    limit:      int = Query(100, le=500),
    skip:       int = Query(0),
):
    q = _build_query(keyword=keyword, crawl_id=crawl_id, source=source,
                     date_from=date_from, date_to=date_to, source_url=source_url)
    total = findings.count_documents(q)
    data  = []
    for doc in findings.find(q).sort("timestamp", -1).skip(skip).limit(limit):
        doc["_id"] = str(doc["_id"]); data.append(doc)
    return {"total": total, "results": data}


@app.get("/file-findings")
def get_file_findings(
    keyword:    str = Query(None),
    crawl_id:   str = Query(None),
    file_type:  str = Query(None),
    origin:     str = Query(None),
    source_url: str = Query(None, description="Filter to findings from exactly this URL"),
    date_from:  str = Query(None),
    date_to:    str = Query(None),
    limit:      int = Query(100, le=500),
    skip:       int = Query(0),
):
    q = _build_query(keyword=keyword, crawl_id=crawl_id, origin=origin,
                     file_type=file_type, date_from=date_from, date_to=date_to,
                     source_url=source_url)
    total = file_findings.count_documents(q)
    data  = []
    for doc in file_findings.find(q).sort("timestamp", -1).skip(skip).limit(limit):
        doc["_id"] = str(doc["_id"]); data.append(doc)
    return {"total": total, "results": data}


@app.post("/findings/bulk-delete")
def bulk_delete(body: BulkDeleteRequest):
    if body.collection not in ("findings", "file_findings"):
        raise HTTPException(400, "collection must be 'findings' or 'file_findings'")
    if not body.ids:
        raise HTTPException(400, "No ids provided")
    coll = findings if body.collection == "findings" else file_findings
    try:
        object_ids = [ObjectId(i) for i in body.ids]
    except Exception:
        raise HTTPException(400, "One or more ids are not valid ObjectIds")
    result = coll.delete_many({"_id": {"$in": object_ids}})
    return {"deleted_count": result.deleted_count}


@app.post("/findings/bulk-keep")
def bulk_keep(body: BulkKeepRequest):
    if body.collection not in ("findings", "file_findings"):
        raise HTTPException(400, "collection must be 'findings' or 'file_findings'")
    coll = findings if body.collection == "findings" else file_findings
    try:
        keep_object_ids = [ObjectId(i) for i in body.ids]
    except Exception:
        raise HTTPException(400, "One or more ids are not valid ObjectIds")

    q = _build_query(
        keyword=body.scope.keyword, crawl_id=body.scope.crawl_id,
        source=body.scope.source, origin=body.scope.origin,
        file_type=body.scope.file_type, date_from=body.scope.date_from,
        date_to=body.scope.date_to, source_url=body.scope.source_url,
    )
    q["_id"] = {"$nin": keep_object_ids}
    result = coll.delete_many(q)
    return {"deleted_count": result.deleted_count}


@app.get("/crawl-summary")
def crawl_summary():
    pipeline = [
        {"$group": {"_id": "$crawl_id", "findings": {"$sum": 1}}},
        {"$sort":  {"_id": -1}},
    ]
    return [{"crawl_id": r["_id"], "findings": r["findings"]} for r in findings.aggregate(pipeline)]


@app.get("/documents/search")
def text_search(q: str=Query(...), limit: int=Query(20,le=100)):
    query = {"$text": {"$search": q}}
    proj  = {"embedding": 0, "score": {"$meta": "textScore"}}
    data  = []
    for doc in documents.find(query, proj).sort([("score",{"$meta":"textScore"})]).limit(limit):
        doc["_id"] = str(doc["_id"]); data.append(doc)
    return {"query": q, "count": len(data), "results": data}
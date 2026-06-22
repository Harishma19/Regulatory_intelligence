

import os
import re
import io
import sys
import time
import random
import hashlib
import logging
import argparse
import urllib.robotparser
from datetime import datetime
from urllib.parse import urljoin, urlparse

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

# ── logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ── MongoDB ───────────────────────────────────────────────────────────────────
client = MongoClient("mongodb://localhost:27017/")
db     = client["regulatory_intelligence"]

findings = db["findings"]
findings.create_index([("searched_url", 1), ("content_hash", 1)], unique=True)

file_findings = db["file_findings"]
# NOTE: index unchanged — (file_url, content_hash) still uniquely identifies
# a match whether it came from a web crawl or a local folder scan, because
# folder scans use the local file path AS the file_url.
file_findings.create_index([("file_url", 1), ("content_hash", 1)], unique=True)

MAX_DEPTH       = 3
CRAWL_ID        = datetime.now().strftime("%Y%m%d_%H%M%S")
FILE_EXTENSIONS = (".pdf", ".xlsx", ".xls", ".csv", ".docx",".zip",".xml")


# ── helpers ───────────────────────────────────────────────────────────────────
def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()

def make_hash(text: str) -> str:
    return hashlib.md5(normalise(text).encode("utf-8")).hexdigest()

def get_extension(path_or_url: str) -> str:
    # works for both URLs and local file paths since both end in .ext
    m = re.search(r'\.[a-zA-Z0-9]+$', urlparse(path_or_url).path or path_or_url)
    return m.group().lower() if m else ""


# ── shared finding storage (used by web crawl AND folder scan) ───────────────
def save_file_finding(keyword, file_url, source_url, page_or_sheet,
                      row_no, content, crawl_id, origin="web"):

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
                "origin":        origin,          # NEW FIELD: "web" or "folder"
                "file_url":      file_url,
                "source_url":    source_url,
                "page_or_sheet": page_or_sheet,
                "row_no":        row_no,
                "description":   content,
                "content_hash":  content_hash,
                "status":        "new",
            })
            log.info("[%s MATCH] keyword=%s  loc=%s", origin.upper(), keyword, page_or_sheet)
    except DuplicateKeyError:
        pass


# ── robot agent (web crawl only) ──────────────────────────────────────────────
def robot_agent(base_url: str):
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(base_url + "/robots.txt")
    try:
        rp.read()
        return rp
    except Exception:
        log.warning("Could not read robots.txt for %s", base_url)
        return None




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

def xml_agent(
        file_bytes,
        keywords,
        file_url,
        source_url,
        crawl_id,
        origin="web"
):
    try:
        root = ET.fromstring(file_bytes)

    except Exception as e:
        log.error(
            "Could not parse XML %s: %s",
            file_url,
            e
        )
        return

    for elem in root.iter():

        text = (elem.text or "").strip()

        if not text:
            continue

        text_lower = text.lower()

        for kw in keywords:

            if kw in text_lower:

                save_file_finding(
                    kw,
                    file_url,
                    source_url,
                    elem.tag,
                    None,
                    text,
                    crawl_id,
                    origin
                )

                break

    log.info("[XML DONE] %s", file_url)


def zip_agent(file_bytes,keywords,file_url,source_url,crawl_id,origin="web"):
    try:
        z = zipfile.ZipFile(io.BytesIO(file_bytes))
    except Exception as e:
        log.error("Could not open ZIP %s: %s", file_url, e)
        return

    for filename in z.namelist():

        ext = get_extension(filename)

        try:
            with z.open(filename) as f:
                inner_bytes = f.read()
        except Exception as e:
            log.error("Could not read %s inside ZIP: %s",
                      filename, e)
            continue

        virtual_path = f"{file_url}/{filename}"

        if ext == ".pdf":

            pdf_agent(
                inner_bytes,
                keywords,
                virtual_path,
                source_url,
                crawl_id,
                origin
            )

        elif ext in (".xlsx", ".xls", ".csv"):

            excel_agent(
                inner_bytes,
                keywords,
                virtual_path,
                source_url,
                crawl_id,
                origin
            )

        elif ext == ".docx":

            word_agent(
                inner_bytes,
                keywords,
                virtual_path,
                source_url,
                crawl_id,
                origin
            )
        elif ext == ".xml":

            xml_agent(
                inner_bytes,
                keywords,
                virtual_path,
                source_url,
                crawl_id,
                origin
            )

    log.info("[ZIP DONE] %s", file_url)

# ── search agent + table agent (HTML — unchanged) ─────────────────────────────
def search_agent(soup, keyword_input, current_url, start_url, parent_url, crawl_id):
    keywords    = [k.strip().lower() for k in keyword_input.split(",") if k.strip()]
    logged_tags = set()
    for string_node in soup.find_all(string=True):
        node_lower = string_node.lower()
        for keyword in keywords:
            if keyword in node_lower:
                pt = string_node.parent
                if pt and pt not in logged_tags:
                    logged_tags.add(pt)
                    tag_text     = pt.get_text(" ", strip=True)
                    content_hash = make_hash(tag_text)
                    timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    try:
                        existing = findings.find_one({
                            "searched_url": current_url, "content_hash": content_hash,
                        })
                        if existing:
                            findings.update_one({"_id": existing["_id"]},
                                {"$set": {"status": "unchanged", "crawl_id": crawl_id,
                                           "timestamp": timestamp}})
                        else:
                            findings.insert_one({
                                "crawl_id": crawl_id, "timestamp": timestamp,
                                "keyword": keyword, "source": "html",
                                "source_url": start_url, "searched_url": current_url,
                                "parent_url": parent_url, "tag": pt.name,
                                "table_no": None, "row_no": None,
                                "description": tag_text, "content_hash": content_hash,
                                "status": "new",
                            })
                    except DuplicateKeyError:
                        pass
                break


def table_agent(soup, keyword_input, current_url, start_url, parent_url, crawl_id):
    keywords = [k.strip().lower() for k in keyword_input.split(",") if k.strip()]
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
            try:
                content_hash = make_hash(row_str)
                matched_kw   = next((kw for kw in keywords if kw in row_str.lower()), None)
                if not matched_kw:
                    continue
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                findings.insert_one({
                    "crawl_id": crawl_id, "timestamp": timestamp, "keyword": matched_kw,
                    "source": "table", "source_url": current_url, "searched_url": current_url,
                    "parent_url": None, "tag": "table", "table_no": tid, "row_no": rno,
                    "description": row_str, "content_hash": content_hash, "status": "new",
                })
            except DuplicateKeyError:
                pass


# ── link agent (web crawl only) ───────────────────────────────────────────────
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


def dispatch_file(session, file_url, keywords, source_url, crawl_id):
    """Downloads a file from the WEB and routes it to the right agent."""
    ext = get_extension(file_url)
    log.info("[DOWNLOADING] %s", file_url)
    try:
        response   = session.get(file_url, timeout=(5, 30), stream=True)
        response.raise_for_status()
        file_bytes = b"".join(response.iter_content(chunk_size=8192))
    except Exception as e:
        log.error("Could not download %s: %s", file_url, e)
        return

    if ext == ".pdf":
        pdf_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web")
    elif ext in (".xlsx", ".xls", ".csv"):
        excel_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web")
    elif ext == ".docx":
        word_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web")
    elif ext==".zip":
        zip_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web")
    elif ext==".xml":
        xml_agent(file_bytes, keywords, file_url, source_url, crawl_id, origin="web")


# ── NEW: folder agent — scans a LOCAL folder recursively ─────────────────────
def folder_agent(folder_path: str, keywords: list, crawl_id: str):
    """
    Walks a local folder (and all subfolders) looking for files with
    extensions in FILE_EXTENSIONS. Reads each file from DISK as bytes
    (instead of downloading from the web) and routes it through the
    SAME pdf_agent / excel_agent / word_agent functions used for web crawling.

    os.walk(folder_path) recursively visits every subfolder:
      root  -> current folder being visited
      dirs  -> subfolders inside root (we don't need to touch this list)
      files -> filenames inside root (just the names, not full paths)

    file_url is set to the LOCAL FILE PATH so it still uniquely identifies
    the file in the (file_url, content_hash) unique index — no schema change
    needed to support folder scans.
    """
    if not os.path.isdir(folder_path):
        log.error("Folder not found: %s", folder_path)
        return

    scanned = 0
    for root, dirs, files in os.walk(folder_path):
        for filename in files:
            ext = get_extension(filename)
            if ext not in FILE_EXTENSIONS:
                continue   # skip files we don't have an agent for

            full_path = os.path.join(root, filename)
            log.info("[SCANNING] %s", full_path)

            try:
                with open(full_path, "rb") as f:
                    file_bytes = f.read()
            except Exception as e:
                log.error("Could not read %s: %s", full_path, e)
                continue

            # source_url is "local_folder" for folder scans since there's no
            # web page that linked to this file — it was found by walking disk
            source_url = "local_folder"

            if ext == ".pdf":
                pdf_agent(file_bytes, keywords, full_path, source_url, crawl_id, origin="folder")
            elif ext in (".xlsx", ".xls", ".csv"):
                excel_agent(file_bytes, keywords, full_path, source_url, crawl_id, origin="folder")
            elif ext == ".docx":
                word_agent(file_bytes, keywords, full_path, source_url, crawl_id, origin="folder")
            elif ext==".zip":
                zip_agent(file_bytes, keywords, full_path, source_url, crawl_id, origin="folder")
            elif ext==".xml":
                xml_agent(file_bytes, keywords, full_path ,source_url, crawl_id, origin="folder")

            scanned += 1

    log.info("[FOLDER SCAN DONE] %d files scanned in %s", scanned, folder_path)


# ── crawler agent (web crawl — unchanged from v4) ─────────────────────────────
def crawler_agent(start_url, keyword):
    parsed      = urlparse(start_url)
    base_domain = parsed.netloc
    base_url    = parsed.scheme + "://" + parsed.netloc
    keywords    = [k.strip().lower() for k in keyword.split(",") if k.strip()]

    rp = robot_agent(base_url)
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

        if current_url in visited:
            continue
        if depth > MAX_DEPTH:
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
        page_urls, file_urls = link_agent(soup, current_url, base_domain)

        for link in page_urls:
            if link not in visited and link not in queued_pages:
                queued_pages.add(link)
                queue.append((link, current_url, depth + 1))

        for file_url in file_urls:
            if file_url not in queued_files:
                queued_files.add(file_url)
                dispatch_file(session, file_url, keywords, current_url, CRAWL_ID)
                time.sleep(random.uniform(1.0, 2.5))

        time.sleep(random.uniform(1.5, 3.5))


# ── entry point — supports BOTH web crawl AND folder scan ────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Regulatory Intelligence Crawler")
    parser.add_argument("--folder",   type=str, help="Path to a local folder to scan")
    parser.add_argument("--keywords", type=str, help="Comma-separated keywords (used with --folder)")
    args = parser.parse_args()

    if args.folder:
        # ── folder-scan mode ──────────────────────────────────────────────
        if not args.keywords:
            print("Error: --keywords is required when using --folder")
            sys.exit(1)
        keywords = [k.strip().lower() for k in args.keywords.split(",") if k.strip()]
        folder_agent(args.folder, keywords, CRAWL_ID)
        log.info("Finished folder scan.")

    else:
        # ── interactive web-crawl mode (unchanged) ────────────────────────
        website = input("Enter website URL: ").strip()
        keyword = input("Enter keyword(s) (comma-separated): ").strip()
        if not website.startswith(("http://", "https://")):
            website = "https://" + website
        crawler_agent(website, keyword)
        log.info("Finished crawl.")
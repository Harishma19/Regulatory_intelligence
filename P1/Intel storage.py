"""
intel_storage.py — Drop-in replacements for save_file_finding() and
save_html_finding() that run content through intelligence_agent.enrich()
before writing to MongoDB.

HOW TO USE
==========
In regulatory_crawler_v6.py and regulatory_api_v8.py, replace:

    from <wherever> import save_file_finding, save_html_finding

with:

    from intel_storage import save_file_finding, save_html_finding

Everything else (call signatures, MongoDB schema) stays identical.

NEW FIELDS STORED IN MONGODB
=============================
Each finding document now gets two additional fields:
  - raw_content   : the original extracted text (before enrichment)
  - intel         : the full structured dict from Claude (summary,
                    obligation, deadline, applies_to, regulation,
                    jurisdiction, action_required, penalty) — stored
                    as a subdocument for fine-grained querying

The 'description' field (which the UI already displays) becomes the
Claude-formatted human-readable summary instead of raw extracted text.

THREAD SAFETY
=============
enrich() is stateless and makes a self-contained HTTP call per
invocation — safe to call from multiple threads simultaneously.
"""

import logging
from datetime import datetime

from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

from intelligence_agent import enrich_with_metadata

log = logging.getLogger(__name__)

# ── MongoDB — shared client, thread-safe ──────────────────────────────────────
_client       = MongoClient("mongodb://localhost:27017/")
_db           = _client["regulatory_intelligence"]
_findings     = _db["findings"]
_file_findings = _db["file_findings"]

import hashlib, re

def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()

def _make_hash(text: str) -> str:
    return hashlib.md5(_normalise(text).encode("utf-8")).hexdigest()


# ── enriched save_file_finding ────────────────────────────────────────────────
def save_file_finding(keyword, file_url, source_url, page_or_sheet,
                      row_no, content, crawl_id, origin="web"):
    """
    Enriches `content` via Claude, then upserts into file_findings.
    Drop-in replacement for the original function.
    """
    enriched    = enrich_with_metadata(content, keyword)
    description = enriched["description"]
    raw_content = enriched["raw_content"]
    intel       = enriched["intel"]  # structured dict or None

    # Hash on the RAW content so dedup still works correctly across
    # re-crawls even if Claude words things slightly differently.
    content_hash = _make_hash(raw_content)
    timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        existing = _file_findings.find_one({
            "file_url":     file_url,
            "content_hash": content_hash,
        })
        if existing:
            _file_findings.update_one(
                {"_id": existing["_id"]},
                {"$set": {
                    "status":      "unchanged",
                    "crawl_id":    crawl_id,
                    "timestamp":   timestamp,
                    "description": description,   # refresh enrichment
                    "intel":       intel,
                }},
            )
        else:
            doc = {
                "crawl_id":      crawl_id,
                "timestamp":     timestamp,
                "keyword":       keyword,
                "origin":        origin,
                "file_url":      file_url,
                "source_url":    source_url,
                "page_or_sheet": page_or_sheet,
                "row_no":        row_no,
                "description":   description,    # enriched
                "raw_content":   raw_content,    # original
                "content_hash":  content_hash,
                "status":        "new",
            }
            # store structured intel fields as a subdocument
            if intel:
                doc["intel"] = intel
                # also hoist key fields to top level for easy filtering
                for field in ("deadline", "jurisdiction", "regulation",
                              "applies_to", "obligation"):
                    val = intel.get(field, "")
                    if val and val not in ("N/A", "Not specified",
                                          "Not identified", "Not mentioned"):
                        doc[field] = val

            _file_findings.insert_one(doc)
            log.info("[INTEL SAVED] keyword=%s  loc=%s", keyword, page_or_sheet)

    except DuplicateKeyError:
        pass


# ── enriched save_html_finding ────────────────────────────────────────────────
def save_html_finding(crawl_id, keyword, source, current_url, start_url,
                      parent_url, tag, table_no, row_no, description):
    """
    Enriches `description` via Claude, then upserts into findings.
    Drop-in replacement for the original function.
    """
    enriched       = enrich_with_metadata(description, keyword)
    rich_desc      = enriched["description"]
    raw_content    = enriched["raw_content"]
    intel          = enriched["intel"]

    # dedup on raw content hash
    content_hash = _make_hash(raw_content)
    timestamp    = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        existing = _findings.find_one({
            "searched_url": current_url,
            "content_hash": content_hash,
        })
        if existing:
            _findings.update_one(
                {"_id": existing["_id"]},
                {"$set": {
                    "status":      "unchanged",
                    "crawl_id":    crawl_id,
                    "timestamp":   timestamp,
                    "description": rich_desc,
                    "intel":       intel,
                }},
            )
        else:
            doc = {
                "crawl_id":     crawl_id,
                "timestamp":    timestamp,
                "keyword":      keyword,
                "source":       source,
                "source_url":   start_url,
                "searched_url": current_url,
                "parent_url":   parent_url,
                "tag":          tag,
                "table_no":     table_no,
                "row_no":       row_no,
                "description":  rich_desc,    # enriched
                "raw_content":  raw_content,  # original
                "content_hash": content_hash,
                "status":       "new",
            }
            if intel:
                doc["intel"] = intel
                for field in ("deadline", "jurisdiction", "regulation",
                              "applies_to", "obligation"):
                    val = intel.get(field, "")
                    if val and val not in ("N/A", "Not specified",
                                          "Not identified", "Not mentioned"):
                        doc[field] = val

            _findings.insert_one(doc)

    except DuplicateKeyError:
        pass
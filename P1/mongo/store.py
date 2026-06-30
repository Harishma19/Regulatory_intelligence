
from datetime import datetime
import logging

from pymongo.errors import DuplicateKeyError

from P1.mongo.store import file_findings, make_hash   # wherever you keep these

log = logging.getLogger(__name__)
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

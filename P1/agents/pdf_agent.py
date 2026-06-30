import fitz
import logging
from P1.mongo.store import save_file_finding
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)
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
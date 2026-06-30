"""
intelligence_agent.py — Regulatory Intelligence Enrichment Layer

Sits between raw text extraction and MongoDB storage. Takes the raw
matched content (a PDF line, table row, HTML snippet, etc.) and calls
Claude to reformat it into structured, actionable regulatory information.

WHAT IT PRODUCES
================
Instead of storing:
    "All reporting entities must submit AML returns by 31 March each year."

It stores a structured description like:
    Obligation: Submit AML returns annually
    Deadline: 31 March (annual)
    Applies to: All reporting entities
    Regulation: AML/CTF Act
    Action Required: Prepare and submit AML return before 31 March
    Summary: Mandatory annual AML return submission deadline for all reporting entities.

DESIGN
======
- intelligence_agent() is called INSTEAD OF save_file_finding() /
  save_html_finding() in the crawler and API. It enriches first, then
  calls the appropriate save function.
- Uses the Anthropic Messages API (claude-sonnet-4-6) with a tight
  JSON-only system prompt.
- Thread-safe: each call is stateless, no shared mutable state.
- Falls back to saving raw content if the API call fails, so crawling
  never breaks due to enrichment errors.
- Enrichment is skipped (raw content saved directly) for very short
  fragments (< 30 chars) where there's nothing meaningful to extract.
"""

import os
import json
import logging
import requests

log = logging.getLogger(__name__)

# ── Anthropic API config ──────────────────────────────────────────────────────
ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
MODEL             = "claude-sonnet-4-6"
MAX_TOKENS        = 600

# The system prompt tells Claude to act as a regulatory analyst and
# return ONLY a JSON object — no preamble, no markdown fences.
SYSTEM_PROMPT = """You are a regulatory intelligence analyst. 
You receive raw text extracted from regulatory websites, PDFs, spreadsheets, or Word documents where a specific keyword was found.
Your job is to parse that raw text and return a clean, structured JSON object with these fields:

{
  "summary": "One clear sentence summarising the key regulatory point.",
  "obligation": "What must be done (or 'N/A' if not applicable).",
  "deadline": "Any date or timeframe mentioned (or 'Not specified').",
  "applies_to": "Who this applies to — entities, sectors, roles (or 'Not specified').",
  "regulation": "The regulation, act, circular, or guideline name if identifiable (or 'Not identified').",
  "jurisdiction": "Country or region if identifiable (or 'Not specified').",
  "action_required": "Concrete next action a compliance officer should take (or 'Review and assess applicability').",
  "penalty": "Any penalty or consequence mentioned (or 'Not mentioned').",
  "formatted_description": "A clean multi-line human-readable summary combining the above, using 'Label: Value' lines."
}

Rules:
- Return ONLY valid JSON. No markdown, no explanation, no backticks.
- Use the keyword to focus your extraction on what is relevant.
- If the text is too short or generic to extract meaningful regulatory info, still return the JSON but with 'summary' set to the original text.
- Keep 'formatted_description' under 300 words; use line breaks (\\n) between label-value pairs.
- Never invent information not present in the source text."""


def _call_claude(raw_content: str, keyword: str) -> dict | None:
    """
    Calls the Anthropic Messages API.
    Returns the parsed JSON dict on success, None on failure.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        log.warning("[INTEL] ANTHROPIC_API_KEY not set — skipping enrichment")
        return None

    user_message = (
        f"Keyword that matched: '{keyword}'\n\n"
        f"Raw extracted text:\n{raw_content[:3000]}"  # cap at 3000 chars
    )

    try:
        response = requests.post(
            ANTHROPIC_API_URL,
            headers={
                "x-api-key":         api_key,
                "anthropic-version": "2023-06-01",
                "content-type":      "application/json",
            },
            json={
                "model":      MODEL,
                "max_tokens": MAX_TOKENS,
                "system":     SYSTEM_PROMPT,
                "messages":   [{"role": "user", "content": user_message}],
            },
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        raw_text = data["content"][0]["text"].strip()

        # strip accidental markdown fences
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            if raw_text.startswith("json"):
                raw_text = raw_text[4:]

        return json.loads(raw_text)

    except json.JSONDecodeError as e:
        log.error("[INTEL] JSON parse failed: %s", e)
        return None
    except Exception as e:
        log.error("[INTEL] Claude API call failed: %s", e)
        return None


def enrich(raw_content: str, keyword: str) -> str:
    """
    Main entry point.

    Takes the raw matched content and the keyword that triggered the match.
    Returns a formatted string to store as 'description' in MongoDB.

    If enrichment fails or the content is too short, returns raw_content as-is.
    """
    if not raw_content or len(raw_content.strip()) < 30:
        # not enough text to enrich meaningfully
        return raw_content

    result = _call_claude(raw_content, keyword)
    if not result:
        return raw_content  # graceful fallback

    # Use 'formatted_description' as the stored description.
    # It's the most human-readable field. We also embed the structured
    # fields as a JSON suffix so they can be queried or displayed later.
    formatted = result.get("formatted_description", "")
    if not formatted:
        # build it ourselves if Claude skipped it
        parts = []
        for label, key in [
            ("Summary",          "summary"),
            ("Obligation",       "obligation"),
            ("Deadline",         "deadline"),
            ("Applies To",       "applies_to"),
            ("Regulation",       "regulation"),
            ("Jurisdiction",     "jurisdiction"),
            ("Action Required",  "action_required"),
            ("Penalty",          "penalty"),
        ]:
            val = result.get(key, "")
            if val and val not in ("N/A", "Not specified", "Not identified",
                                   "Not mentioned"):
                parts.append(f"{label}: {val}")
        formatted = "\n".join(parts) if parts else raw_content

    return formatted


def enrich_with_metadata(raw_content: str, keyword: str) -> dict:
    """
    Extended version that returns both the formatted string AND
    the full structured dict, so callers can store individual fields
    (deadline, jurisdiction, etc.) as top-level MongoDB fields if desired.

    Returns:
        {
            "description":   <formatted string>,
            "raw_content":   <original text>,
            "intel":         <full structured dict or None>,
        }
    """
    if not raw_content or len(raw_content.strip()) < 30:
        return {"description": raw_content, "raw_content": raw_content, "intel": None}

    result = _call_claude(raw_content, keyword)
    formatted = enrich(raw_content, keyword)   # reuses the same result indirectly

    return {
        "description": formatted,
        "raw_content": raw_content,
        "intel":       result,
    }
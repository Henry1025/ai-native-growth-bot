"""Read company-published earnings material announced by the IR RSS feeds."""

import asyncio
import logging
import re
from io import BytesIO

import aiohttp
from pypdf import PdfReader

logger = logging.getLogger(__name__)
EARNINGS_TEXT_LIMIT = 9000
_MAX_PDF_BYTES = 12 * 1024 * 1024
_QUARTERS = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_TITLE = re.compile(
    r"^(?:Meta Reports|AppLovin Announces) (First|Second|Third|Fourth) Quarter"
    r"(?: and Full Year)? (20\d{2}) (?:Financial )?Results\b",
    re.I,
)
_GROWTH_TERMS = re.compile(
    r"\b(?:advertisers?|ads?|advertising|axon|advantage\+|e-commerce|ecommerce|"
    r"conversion|recommendations?|monetization|onboarding|engagement|"
    r"self-serve|ROAS|impressions|distribution|retention|incrementality)\b",
    re.I,
)


def earnings_period(title: str) -> tuple[int, int] | None:
    match = _TITLE.match(title.strip())
    if not match:
        return None
    return int(match[2]), _QUARTERS[match[1].lower()]


def _document_urls(company: str, year: int, quarter: int) -> list[str]:
    # Both official sites publish attachments on their own Q4 CDN tenant.
    # Newer quarters can live under content_files instead of doc_financials.
    if company == "meta":
        base = "https://s21.q4cdn.com/399680738/files"
        transcript = f"META-Q{quarter}-{year}-Earnings-Call-Transcript.pdf"
        return [
            f"{base}/content_files/{transcript}",
            f"{base}/doc_financials/{year}/q{quarter}/{transcript}",
        ]
    if company == "applovin":
        base = "https://s21.q4cdn.com/165405286/files"
        period = f"{quarter}Q{year % 100:02d}"
        return [
            f"{base}/doc_financials/{year}/q{quarter}/Q{quarter}-{year}-AppLovin-Earnings-Presentation.pdf",
            f"{base}/content_files/{period}-Financial-Update.pdf",
            f"{base}/doc_financials/{year}/q{quarter}/{period}-Financial-Update.pdf",
            f"{base}/content_files/{period}-Earnings-Press-Release.pdf",
        ]
    return []


def _growth_excerpt(pages: list[str]) -> str:
    chunks = []
    for page_number, raw_page in enumerate(pages, 1):
        page = re.sub(r"\s+", " ", raw_page).strip()
        for start in range(0, len(page), 1150):
            chunk = page[max(0, start - 80):start + 1150]
            score = len(set(term.lower() for term in _GROWTH_TERMS.findall(chunk)))
            chunks.append((score, f"[Page {page_number}] {chunk}"))
    # Put the strongest growth evidence first, before tables and disclaimers.
    ranked = sorted(chunks, key=lambda item: item[0], reverse=True)
    return "\n\n".join(chunk for _, chunk in ranked)[:EARNINGS_TEXT_LIMIT]


def _extract_pdf(data: bytes) -> str:
    pdf = PdfReader(BytesIO(data))
    return _growth_excerpt([page.extract_text() or "" for page in pdf.pages[:30]])


async def fetch_earnings_documents(
    session: aiohttp.ClientSession, company: str, period: tuple[int, int]
) -> tuple[str, str]:
    documents: list[tuple[str, str]] = []
    for url in _document_urls(company, *period):
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as response:
                if response.status in (403, 404):
                    continue
                response.raise_for_status()
                data = bytearray()
                async for block in response.content.iter_chunked(64 * 1024):
                    data.extend(block)
                    if len(data) > _MAX_PDF_BYTES:
                        break
            if len(data) > _MAX_PDF_BYTES or not data.startswith(b"%PDF-"):
                continue
            text = await asyncio.to_thread(_extract_pdf, bytes(data))
        except Exception as exc:
            logger.warning("Earnings attachment unavailable: %s (%s)", url, type(exc).__name__)
            continue
        if len(text) >= 200:
            documents.append((url, text))
            if company == "meta" or len(documents) == 2:
                break

    if not documents:
        return "", ""
    per_document = EARNINGS_TEXT_LIMIT // len(documents)
    content = "\n\n".join(
        f"Official attachment: {url}\n{text[:per_document - len(url) - 25]}"
        for url, text in documents
    )
    return documents[0][0], content

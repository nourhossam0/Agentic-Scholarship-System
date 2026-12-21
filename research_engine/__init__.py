"""Public retrieval and offline extraction API."""
from .browser_fetcher import BrowserConfig, BrowserFetcher
from .config import FetchConfig
from .content_models import CleanResult, ExtractedLink
from .html_cleaner import clean_html
from .http_fetcher import HttpFetcher
from .models import FetchResult
from .pdf_extractor import PDFConfig, PDFPage, PDFResult, extract_pdf
from .discovery import classify_link
from .research import ResearchLimits, ResearchResult, research_university
from .retrieval import ContentResult, retrieve_content
from .extraction import extract_program, default_limits
from .extraction_models import ExtractionLimits, ExtractionResult
from .extraction_provider import ExtractionProvider, OllamaProvider, ProviderReply, ProviderRequest, ProviderError
from .evidence import prepare_evidence

__all__ = [
    "BrowserConfig", "BrowserFetcher", "CleanResult", "ContentResult", "ExtractedLink",
    "FetchConfig", "FetchResult", "HttpFetcher", "PDFConfig", "PDFPage", "PDFResult",
    "ResearchLimits", "ResearchResult", "classify_link", "research_university",
    "clean_html", "extract_pdf", "retrieve_content",
    "extract_program", "default_limits", "prepare_evidence", "ExtractionLimits", "ExtractionResult",
    "ExtractionProvider", "OllamaProvider", "ProviderReply", "ProviderRequest", "ProviderError",
]

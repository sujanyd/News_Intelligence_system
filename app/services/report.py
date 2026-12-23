"""
Evidence-Based Report Generation Service.

Responsible for:
1. Synthesizing structured intelligence reports from a completed NewsComparison session.
2. Including:
   - Story and event overview
   - Participating news publishers
   - Articles compared
   - Main factual claims and extracted topics
   - Tone and framing discrepancies
   - Relevant political presentation signals
   - Exact supporting evidence citations
   - Limitations, uncertainty, and methodological boundaries
3. Persisting generated reports in the `REPORT` (`reports`) table.
"""

from datetime import datetime, timezone
import html
from html.parser import HTMLParser
import json
import logging
from typing import Any, Dict, List, Optional
import urllib.parse

from sqlalchemy.orm import Session, joinedload

from app.models.ai_detection_result import AIDetectionResult
from app.models.news_comparison import NewsComparison
from app.models.report import Report
from app.schemas.comparison_report import ReportResponse
from app.services.comparison import get_comparison_service

logger = logging.getLogger(__name__)

_SAFE_HTML_TAGS = frozenset({"p", "strong", "em", "b", "i", "ul", "ol", "li", "br"})
_ALLOWED_LINK_SCHEMES = frozenset({"http", "https"})


def escape_html_text(value: Any) -> str:
    """Context-safe HTML escaping for untrusted text and attribute values."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def sanitize_safe_url(url: Optional[str]) -> Optional[str]:
    """
    Validate URL scheme against an explicit HTTP/HTTPS allowlist.
    Rejects javascript:, data:, vbscript:, file:, and control-character URLs.
    """
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if any(ord(ch) < 32 for ch in cleaned):
        return None
    parsed = urllib.parse.urlsplit(cleaned)
    if (parsed.scheme or "").lower() not in _ALLOWED_LINK_SCHEMES:
        return None
    if not parsed.netloc:
        return None
    return cleaned


class _AllowlistHTMLSanitizer(HTMLParser):
    """Restrictive HTML allowlist sanitizer stripping all attributes, scripts, styles, and unsafe tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._skip_depth: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "iframe", "object", "embed", "svg", "math"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t in _SAFE_HTML_TAGS:
            self._parts.append(f"<{t}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "iframe", "object", "embed", "svg", "math"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in _SAFE_HTML_TAGS and t != "br":
            self._parts.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(html.escape(data, quote=True))

    def get_html(self) -> str:
        return "".join(self._parts)


def sanitize_rich_html(raw_html: Optional[str]) -> str:
    """Sanitize explicitly permitted rich HTML using a strict zero-attribute allowlist."""
    if not raw_html:
        return ""
    parser = _AllowlistHTMLSanitizer()
    parser.feed(str(raw_html))
    parser.close()
    return parser.get_html()


def _fmt_float(val: Optional[float], fmt: str = ".2f", fallback: str = "N/A") -> str:
    if val is None:
        return fallback
    return format(float(val), fmt)


from app.services.error_monitoring import capture_service_errors


class ReportGenerationService:
    """
    Synthesizes comparison findings into comprehensive analytical intelligence reports.
    """

    def __init__(self):
        self.comparison_service = get_comparison_service()

    @capture_service_errors("reporting", error_code="REPORT_GENERATION_ERROR")
    def generate_comparison_report(
        self,
        db: Session,
        comparison_id: int,
        title: Optional[str] = None,
        report_format: str = "markdown",
    ) -> ReportResponse:
        """
        Synthesizes an analytical intelligence report from a NewsComparison session,
        stores the result in the `reports` table, and returns a structured response.
        """
        # Fetch comparison detail with full relationships
        detail = self.comparison_service.get_comparison_detail(db=db, comparison_id=comparison_id)

        report_title = title or f"Intelligence Synthesis: {detail.title}"

        # 1. Gather publishers & articles
        publishers = sorted(list({a.source_name or "Unknown Source" for a in detail.articles}))

        # 1b. Gather any existing AI-detection results for compared articles
        art_ids = [a.id for a in detail.articles]
        ai_results = (
            db.query(AIDetectionResult)
            .filter(AIDetectionResult.article_id.in_(art_ids))
            .all()
        )
        ai_by_art_id = {r.article_id: r for r in ai_results}

        # 2. Compile executive summary
        summary = (
            f"Cross-media comparative analysis across {len(detail.articles)} articles from "
            f"{len(publishers)} publishers ({', '.join(publishers)}). "
            f"Identified {len(detail.evidences)} contrastive evidence signals and "
            f"{len(detail.political_signals)} political leaning evaluations."
        )

        # 3. Generate content body according to requested format
        if report_format == "json":
            content_dict = {
                "title": report_title,
                "comparison_id": comparison_id,
                "summary": summary,
                "publishers": publishers,
                "articles": [
                    {"id": a.id, "title": a.title, "source": a.source_name, "published_at": str(a.published_at)}
                    for a in detail.articles
                ],
                "coverage_evaluation": [
                    {
                        "article_id": c.article_id,
                        "source": c.source_name,
                        "coverage_score": c.coverage_score,
                        "tone_score": c.tone_score,
                        "primary_frame": c.primary_frame,
                        "omissions": c.omitted_topics,
                    }
                    for c in detail.coverages
                ],
                "evidences": [
                    {
                        "type": e.evidence_type,
                        "claim_or_topic": e.claim_or_topic,
                        "content": e.content,
                    }
                    for e in detail.evidences
                ],
                "political_signals": [
                    {
                        "article_id": ps.article_id,
                        "source": ps.source_name,
                        "leaning": ps.political_leaning,
                        "slant": ps.slant_score,
                    }
                    for ps in detail.political_signals
                ],
                "ai_detection_estimates": [
                    {
                        "article_id": a.id,
                        "source": a.source_name,
                        "ai_likelihood": ai_by_art_id[a.id].ai_likelihood,
                        "confidence": ai_by_art_id[a.id].confidence_score,
                        "model": ai_by_art_id[a.id].model_name,
                        "flagged_for_review": ai_by_art_id[a.id].is_flagged_for_review,
                    }
                    for a in detail.articles if a.id in ai_by_art_id
                ],
                "methodological_limitations": (
                    "All classifications, tone evaluations, and political signals represent empirical "
                    "algorithmic approximations. Mentions of political entities do not equate to institutional bias."
                ),
            }
            content_str = json.dumps(content_dict, indent=2)

        elif report_format == "html":
            article_parts: List[str] = []
            for a in detail.articles:
                safe_src = escape_html_text(a.source_name or "Outlet")
                safe_title = escape_html_text(a.title)
                safe_url = sanitize_safe_url(a.url)
                if safe_url:
                    href = escape_html_text(safe_url)
                    article_parts.append(
                        f'<li><strong>{safe_src}</strong>: '
                        f'<a href="{href}" rel="noopener noreferrer" target="_blank">{safe_title}</a></li>'
                    )
                else:
                    article_parts.append(f"<li><strong>{safe_src}</strong>: {safe_title}</li>")
            article_items = "".join(article_parts)

            coverage_rows = "".join(
                "<tr>"
                f"<td>{escape_html_text(cov.source_name or 'N/A')}</td>"
                f"<td><code>{escape_html_text(cov.primary_frame)}</code></td>"
                f"<td>{escape_html_text(_fmt_float(cov.tone_score, '+.2f'))}</td>"
                f"<td>{escape_html_text(_fmt_float(cov.coverage_score, '.2f'))}</td>"
                f"<td>{escape_html_text(cov.omitted_topics or 'None')}</td>"
                "</tr>"
                for cov in detail.coverages
            )
            evidence_items = "".join(
                f"<li><em>{escape_html_text(e.evidence_type)}</em> "
                f"({escape_html_text(e.claim_or_topic)}): {escape_html_text(e.content)}</li>"
                for e in detail.evidences
            )
            political_items = "".join(
                f"<li><strong>{escape_html_text(ps.source_name or 'Outlet')}</strong>: "
                f"Leaning <code>{escape_html_text(ps.political_leaning)}</code> "
                f"(Slant: {escape_html_text(_fmt_float(ps.slant_score, '+.2f'))}, "
                f"Partisanship: {escape_html_text(_fmt_float(ps.partisanship_score, '.2f'))}) — "
                f"{escape_html_text(ps.signal_description)}</li>"
                for ps in detail.political_signals
            )
            ai_items = "".join(
                f"<li><strong>{escape_html_text(a.source_name or 'Outlet')}</strong>: "
                f"Estimated AI Likelihood <code>{escape_html_text(_fmt_float(ai_by_art_id[a.id].ai_likelihood, '.0%'))}</code> "
                f"(Confidence: {escape_html_text(_fmt_float(ai_by_art_id[a.id].confidence_score, '.2f'))}, "
                f"Flagged: {escape_html_text(ai_by_art_id[a.id].is_flagged_for_review)})</li>"
                for a in detail.articles
                if a.id in ai_by_art_id
            )
            content_str = f"""<div class="news-intelligence-report">
<h1>{escape_html_text(report_title)}</h1>
<p class="summary">{escape_html_text(summary)}</p>
<h2>Compared Outlets</h2>
<ul>{article_items}</ul>
<h2>Coverage &amp; Framing Overview</h2>
<table><thead><tr><th>Source</th><th>Frame</th><th>Tone</th><th>Coverage</th><th>Omissions</th></tr></thead><tbody>{coverage_rows}</tbody></table>
<h2>Key Framing &amp; Tone Evidence</h2>
<ul>{evidence_items}</ul>
<h2>Political Presentation Signals</h2>
<ul>{political_items}</ul>
<h2>AI-Generated Text Likelihood Estimates</h2>
<ul>{ai_items}</ul>
<h2>Methodological Limitations</h2>
<p>Analytical outputs are observational estimates based on textual evidence, not established objective truth.</p>
</div>"""

        else:
            # Default Markdown format
            def _md_article_line(a: Any) -> str:
                safe_title = str(a.title or "").replace("[", "\\[").replace("]", "\\]")
                safe_url = sanitize_safe_url(a.url)
                label = f"[{safe_title}]({safe_url})" if safe_url else safe_title
                return f"- **{a.source_name or 'Outlet'}**: {label} (Published: {a.published_at or 'N/A'})"

            article_lines = "\n".join(_md_article_line(a) for a in detail.articles)

            coverage_table = (
                "| Source | Dominant Frame | Tone Score | Coverage Depth | Identified Topic Omissions |\n"
                "|---|---|---|---|---|\n"
            )
            for cov in detail.coverages:
                coverage_table += (
                    f"| {cov.source_name or 'N/A'} | `{cov.primary_frame}` | {_fmt_float(cov.tone_score, '+.2f')} | "
                    f"{_fmt_float(cov.coverage_score, '.2f')} | {cov.omitted_topics} |\n"
                )

            evidence_lines = "\n".join(
                f"- **{ev.evidence_type.replace('_', ' ').title()}** ({ev.claim_or_topic}):\n  > {ev.content}"
                for ev in detail.evidences
            ) or "- No significant framing divergences identified among compared coverage."

            political_lines = "\n".join(
                f"- **{ps.source_name or 'Outlet'}**: Leaning `{ps.political_leaning}` "
                f"(Slant: {_fmt_float(ps.slant_score, '+.2f')}, Partisanship: {_fmt_float(ps.partisanship_score, '.2f')})\n  *{ps.signal_description}*"
                for ps in detail.political_signals
            ) or "- No overt partisan presentation detected."

            ai_lines = "\n".join(
                f"- **{a.source_name or 'Outlet'}**: Estimated AI Likelihood `{_fmt_float(ai_by_art_id[a.id].ai_likelihood, '.0%')}` "
                f"(Confidence: {_fmt_float(ai_by_art_id[a.id].confidence_score, '.2f')}, Flagged for Review: {ai_by_art_id[a.id].is_flagged_for_review})"
                for a in detail.articles if a.id in ai_by_art_id
            ) or "- No AI-generated text evaluations recorded for compared articles."

            content_str = f"""# {report_title}

## Executive Summary
{summary}

---

## 1. Scope & Participating Publishers
{article_lines}

---

## 2. Comparative Coverage & Framing Analysis
{coverage_table}

---

## 3. Grounded Framing Contrasts & Verbatim Evidence
{evidence_lines}

---

## 4. Political Presentation & Leaning Signals
{political_lines}

---

## 5. AI-Generated Text Likelihood Estimates
{ai_lines}

---

## 6. Methodological Notes & Limitations
- **Observational Nature**: Model predictions and lexicon heuristics represent analytical estimates, not established factual reality.
- **Contextual Independence**: Negative valence or critical scrutiny does not equate to ideological prejudice.
- **AI Detection Uncertainty**: Likelihood percentages represent statistical pacing entropy and burstiness, not definitive proof of machine generation.
- **Corpus Boundaries**: Analysis is strictly bound to the articles evaluated within this comparison session.
"""

        # Persist report in database
        report = Report(
            comparison_id=comparison_id,
            title=report_title,
            summary=summary,
            content=content_str,
            report_format=report_format,
            created_at=datetime.now(timezone.utc),
        )
        db.add(report)
        db.commit()
        db.refresh(report)

        return ReportResponse(
            id=report.id,
            comparison_id=report.comparison_id,
            title=report.title,
            summary=report.summary,
            content=report.content,
            report_format=report.report_format,
            created_at=report.created_at,
        )

    def get_report(self, db: Session, report_id: int) -> ReportResponse:
        """Retrieves a single intelligence report by ID."""
        rep = db.query(Report).filter(Report.id == report_id).first()
        if not rep:
            raise ValueError(f"Report with ID {report_id} does not exist.")
        return ReportResponse.model_validate(rep)

    def list_reports(self, db: Session, limit: int = 50, offset: int = 0) -> List[ReportResponse]:
        """Lists intelligence reports ordered by recency."""
        rows = (
            db.query(Report)
            .order_by(Report.created_at.desc(), Report.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [ReportResponse.model_validate(r) for r in rows]


_report_service: Optional[ReportGenerationService] = None


def get_report_service() -> ReportGenerationService:
    global _report_service
    if _report_service is None:
        _report_service = ReportGenerationService()
    return _report_service

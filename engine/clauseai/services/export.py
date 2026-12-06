"""Server-side report exports: JSON, Markdown, PDF, and DOCX.

The same renderer feeds the HTTP download route and the durable export job, so
a downloaded file and an exported file are byte-for-byte the same for a given
report and format.
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any, Literal
from xml.sax.saxutils import escape as xml_escape

from ..models import Report, Severity

ExportFormat = Literal["json", "md", "pdf", "docx"]

SUPPORTED_EXPORT_FORMATS: tuple[ExportFormat, ...] = ("json", "md", "pdf", "docx")

_MEDIA_TYPES: dict[ExportFormat, str] = {
    "json": "application/json",
    "md": "text/markdown; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

_EXTENSIONS: dict[ExportFormat, str] = {
    "json": "json",
    "md": "md",
    "pdf": "pdf",
    "docx": "docx",
}

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class ExportError(ValueError):
    """An unsupported format or an export that could not be rendered."""


def normalise_format(value: str) -> ExportFormat:
    lowered = value.strip().lower().lstrip(".")
    if lowered == "markdown":
        lowered = "md"
    if lowered not in SUPPORTED_EXPORT_FORMATS:
        raise ExportError(
            f"unsupported export format '{value}'; choose one of "
            + ", ".join(SUPPORTED_EXPORT_FORMATS)
        )
    return lowered


def media_type(fmt: ExportFormat) -> str:
    return _MEDIA_TYPES[fmt]


def filename_for(report: Report, fmt: ExportFormat) -> str:
    stem = _UNSAFE_NAME.sub("-", report.document.filename or "report").strip(".-")
    stem = stem or "report"
    return f"clauseai-{report.analysis_id}-{stem}.{_EXTENSIONS[fmt]}"


def export_report(report: Report, fmt: str) -> bytes:
    """Render a complete report in the requested format."""
    resolved = normalise_format(fmt)
    match resolved:
        case "json":
            return _export_json(report)
        case "md":
            return _export_markdown(report).encode("utf-8")
        case "pdf":
            return _export_pdf(report)
        case "docx":
            return _export_docx(report)
    raise ExportError(f"unsupported export format '{fmt}'")  # pragma: no cover


# --------------------------------------------------------------------------- #
# JSON
# --------------------------------------------------------------------------- #


def _export_json(report: Report) -> bytes:
    payload = report.model_dump_json(indent=2)
    # Round-trip so an export can never drift from the report contract.
    Report.model_validate_json(payload)
    return (payload + "\n").encode("utf-8")


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #


def _severity_count(report: Report, severity: str) -> int:
    return int(report.risk_score.counts.get(Severity(severity), 0))


def _stamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M UTC")


def _export_markdown(report: Report) -> str:
    lines: list[str] = [
        f"# Contract risk report — {report.document.filename}",
        "",
        f"> {report.disclaimer}",
        "",
        "## Summary",
        "",
        f"- **Analysis:** `{report.analysis_id}`",
        f"- **Document:** {report.document.filename} ({report.document.mime})",
        f"- **SHA-256:** `{report.document.sha256}`",
        f"- **Pages:** {report.document.page_count or 'n/a'}",
        f"- **Words:** {report.document.word_count}",
        f"- **Generated:** {_stamp(report.provenance.generated_at)}",
        f"- **Options:** depth `{report.options.depth}`, "
        f"jurisdiction `{report.options.jurisdiction}`, "
        f"language `{report.options.language}`, LLM `{report.options.use_llm}`",
        "",
        "## Risk score",
        "",
        f"**{report.risk_score.level} — {report.risk_score.overall}/100**",
        "",
        report.risk_score.explanation,
        "",
        "| Severity | Findings |",
        "| --- | ---: |",
    ]
    for severity in ("critical", "high", "medium", "low"):
        lines.append(f"| {severity.title()} | {_severity_count(report, severity)} |")

    lines.extend(
        ["", "## Dimensions", "", "| Dimension | Score | Findings |", "| --- | ---: | ---: |"]
    )
    for dimension in report.dimensions:
        lines.append(
            f"| {dimension.dimension.value.replace('_', ' ').title()} "
            f"| {dimension.score} | {dimension.finding_count} |"
        )

    lines.extend(["", "## Findings", ""])
    if not report.risks:
        lines.append("_No rule or model findings._")
    for finding in report.risks:
        lines.extend(
            [
                f"### {finding.name} ({finding.severity.value.upper()})",
                "",
                f"- **Dimension:** {finding.dimension.value}",
                f"- **Confidence:** {finding.confidence:.0%}",
                f"- **Source:** {finding.source}",
            ]
        )
        if finding.section:
            lines.append(f"- **Section:** {finding.section}")
        lines.extend(
            [
                "",
                finding.explanation,
                "",
                f"**Recommendation:** {finding.recommendation}",
                "",
            ]
        )
        if finding.legal_basis:
            lines.extend([f"**Legal basis:** {finding.legal_basis}", ""])
        if finding.evidence.excerpt:
            lines.extend(["**Evidence:**", "", f"> {_blockquote(finding.evidence.excerpt)}", ""])

    lines.extend(["", "## Missing protections", ""])
    if not report.missing_clauses:
        lines.append("_None detected._")
    for missing in report.missing_clauses:
        lines.extend(
            [
                f"- **{missing.name}** ({missing.importance.value.upper()}): {missing.rationale}",
            ]
        )
        if missing.suggested_clause:
            lines.append(f"  - Suggested: {missing.suggested_clause}")

    lines.extend(["", "## Model analysis", "", f"Status: `{report.ai_analysis.status}`"])
    if report.ai_analysis.document_type != "unknown":
        lines.append(f"Document type: `{report.ai_analysis.document_type}`")
    if report.ai_analysis.executive_summary:
        lines.extend(["", report.ai_analysis.executive_summary])
    for concern in report.ai_analysis.top_concerns:
        lines.extend(
            [
                "",
                f"### {concern.name}",
                "",
                f"- **Why:** {concern.why}",
                f"- **Action:** {concern.action}",
            ]
        )
        if concern.clause_ids:
            lines.append(f"- **Clauses:** {', '.join(concern.clause_ids)}")
    if report.ai_analysis.negotiation_leverage:
        lines.extend(["", f"**Negotiation leverage:** {report.ai_analysis.negotiation_leverage}"])
    if report.ai_analysis.red_flags:
        lines.extend(["", f"**Red flags:** {report.ai_analysis.red_flags}"])
    if report.ai_analysis.overall_verdict:
        lines.extend(["", f"**Overall verdict:** {report.ai_analysis.overall_verdict}"])
    if report.ai_analysis.error:
        lines.extend(["", f"**Model error:** {report.ai_analysis.error}"])

    lines.extend(["", "## Clauses", ""])
    for clause in report.clauses:
        heading = clause.section or clause.type.replace("_", " ").title()
        lines.extend([f"### {clause.id} — {heading}", "", "```text", clause.text, "```", ""])

    lines.extend(["", "## Sections", ""])
    for section in report.sections:
        lines.append(f"- {'  ' * (section.level - 1)}{section.title} (`{section.id}`)")

    lines.extend(
        [
            "",
            "## Coverage",
            "",
            f"- Sections: {report.coverage.sections_analyzed}/{report.coverage.sections_total}",
            f"- Characters: {report.coverage.chars_analyzed}/{report.coverage.chars_total}",
            f"- Truncated: {report.coverage.truncated}",
            f"- Strategy: `{report.coverage.strategy}`",
            "",
            "## Provenance",
            "",
            f"- App version: {report.provenance.app_version}",
            f"- Report schema: {report.provenance.report_schema}",
            f"- Rules version: {report.provenance.rules_version}",
            f"- Prompt version: {report.provenance.prompt_version}",
            f"- Provider: {report.provenance.provider}",
            f"- Model: {report.provenance.model}",
            f"- Duration: {report.provenance.duration_ms} ms",
            "",
            f"> {report.disclaimer}",
            "",
        ]
    )
    return "\n".join(lines)


def _blockquote(text: str) -> str:
    return "\n".join("> " + line if line else ">" for line in text.splitlines())


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #


def _export_pdf(report: Report) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        ListFlowable,
        ListItem,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font_name = _register_pdf_font(pdfmetrics, TTFont)
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "Body",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=9.5,
        leading=13,
        alignment=TA_LEFT,
        spaceAfter=5,
    )
    small = ParagraphStyle("Small", parent=body, fontSize=8, leading=10, textColor=colors.grey)
    title = ParagraphStyle("Title", parent=body, fontSize=18, leading=22, spaceAfter=10)
    heading = ParagraphStyle(
        "Heading", parent=body, fontSize=12.5, leading=16, spaceBefore=10, spaceAfter=5
    )
    subheading = ParagraphStyle(
        "Subheading", parent=body, fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=3
    )
    quote_style = ParagraphStyle(
        "Quote",
        parent=body,
        leftIndent=8,
        borderColor=colors.lightgrey,
        borderWidth=0.5,
        borderPadding=5,
        backColor=colors.whitesmoke,
    )

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Contract risk report — {report.document.filename}",
        author="ClauseAI",
    )

    story: list[object] = [
        Paragraph(xml_escape(f"Contract risk report — {report.document.filename}"), title),
        Paragraph(xml_escape(report.disclaimer), small),
        Spacer(1, 4 * mm),
        Paragraph("Summary", heading),
    ]
    summary_rows = [
        ["Analysis", report.analysis_id],
        ["Document", report.document.filename],
        ["MIME type", report.document.mime],
        ["SHA-256", report.document.sha256],
        ["Pages", str(report.document.page_count or "n/a")],
        ["Words", str(report.document.word_count)],
        ["Generated", _stamp(report.provenance.generated_at)],
        ["Jurisdiction", report.options.jurisdiction],
        ["Depth", str(report.options.depth)],
    ]
    story.append(_pdf_table(summary_rows, body, Table, TableStyle, colors))
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph("Risk score", heading))
    story.append(
        Paragraph(
            xml_escape(
                f"{report.risk_score.level} — {report.risk_score.overall}/100. "
                f"{report.risk_score.explanation}"
            ),
            body,
        )
    )
    severity_rows = [["Severity", "Findings"]] + [
        [severity.title(), str(_severity_count(report, severity))]
        for severity in ("critical", "high", "medium", "low")
    ]
    story.append(_pdf_grid(severity_rows, body, Table, TableStyle, colors))
    story.append(Spacer(1, 3 * mm))

    story.append(Paragraph("Dimensions", heading))
    dimension_rows = [["Dimension", "Score", "Findings"]] + [
        [
            dimension.dimension.value.replace("_", " ").title(),
            str(dimension.score),
            str(dimension.finding_count),
        ]
        for dimension in report.dimensions
    ]
    story.append(_pdf_grid(dimension_rows, body, Table, TableStyle, colors))

    story.append(PageBreak())
    story.append(Paragraph("Findings", heading))
    if not report.risks:
        story.append(Paragraph("No rule or model findings.", body))
    for finding in report.risks:
        story.append(
            Paragraph(
                xml_escape(f"{finding.name} ({finding.severity.value.upper()})"),
                subheading,
            )
        )
        story.append(
            Paragraph(
                xml_escape(
                    f"Dimension: {finding.dimension.value} · "
                    f"Confidence: {finding.confidence:.0%} · Source: {finding.source}"
                ),
                small,
            )
        )
        story.append(Paragraph(xml_escape(finding.explanation), body))
        story.append(Paragraph(xml_escape(f"Recommendation: {finding.recommendation}"), body))
        if finding.evidence.excerpt:
            story.append(
                Paragraph(xml_escape(f"Evidence: {finding.evidence.excerpt}"), quote_style)
            )
        story.append(Spacer(1, 2 * mm))

    story.append(Paragraph("Missing protections", heading))
    if not report.missing_clauses:
        story.append(Paragraph("None detected.", body))
    for missing in report.missing_clauses:
        story.append(
            Paragraph(
                xml_escape(
                    f"{missing.name} ({missing.importance.value.upper()}): {missing.rationale}"
                ),
                body,
            )
        )

    story.append(Paragraph("Model analysis", heading))
    story.append(Paragraph(xml_escape(f"Status: {report.ai_analysis.status}"), small))
    for paragraph in (
        report.ai_analysis.executive_summary,
        report.ai_analysis.negotiation_leverage,
        report.ai_analysis.red_flags,
        report.ai_analysis.overall_verdict,
        report.ai_analysis.error or "",
    ):
        if paragraph:
            story.append(Paragraph(xml_escape(paragraph), body))
    for concern in report.ai_analysis.top_concerns:
        story.append(Paragraph(xml_escape(concern.name), subheading))
        story.append(Paragraph(xml_escape(f"Why: {concern.why}"), body))
        story.append(Paragraph(xml_escape(f"Action: {concern.action}"), body))

    story.append(PageBreak())
    story.append(Paragraph("Clauses", heading))
    for clause in report.clauses:
        story.append(
            Paragraph(xml_escape(f"{clause.id} — {clause.section or clause.type}"), subheading)
        )
        story.append(Paragraph(xml_escape(clause.text), body))
    if not report.clauses:
        story.append(Paragraph("No clauses extracted.", body))

    story.append(Paragraph("Sections", heading))
    if report.sections:
        items = [
            ListItem(
                Paragraph(xml_escape(section.title) + f" ({section.id})", body),
                leftIndent=10,
            )
            for section in report.sections
        ]
        story.append(ListFlowable(items, bulletType="bullet", start="•"))
    else:
        story.append(Paragraph("No sections detected.", body))

    story.append(Paragraph("Coverage and provenance", heading))
    story.append(
        Paragraph(
            xml_escape(
                f"Sections {report.coverage.sections_analyzed}/{report.coverage.sections_total} · "
                f"characters {report.coverage.chars_analyzed}/{report.coverage.chars_total} · "
                f"truncated {report.coverage.truncated} · "
                f"strategy {report.coverage.strategy}"
            ),
            body,
        )
    )
    story.append(
        Paragraph(
            xml_escape(
                f"App {report.provenance.app_version} · schema {report.provenance.report_schema} · "
                f"rules {report.provenance.rules_version} · prompts {report.provenance.prompt_version}"
            ),
            body,
        )
    )
    story.append(
        Paragraph(
            xml_escape(
                f"Provider {report.provenance.provider} · model {report.provenance.model} · "
                f"duration {report.provenance.duration_ms} ms"
            ),
            body,
        )
    )
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(xml_escape(report.disclaimer), small))

    document.build(story)
    return buffer.getvalue()


def _register_pdf_font(pdfmetrics: Any, ttfont_cls: Any) -> str:
    """Use DejaVu when present so non-Latin contract text renders correctly."""
    candidates = (
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("DejaVuSans", "/usr/share/fonts/dejavu/DejaVuSans.ttf"),
        ("LiberationSans", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    )
    for name, path in candidates:
        try:
            pdfmetrics.registerFont(ttfont_cls(name, path))
            return name
        except Exception:  # noqa: BLE001 - fall back to a built-in font
            continue
    return "Helvetica"


def _pdf_table(
    rows: list[list[str]],
    body: Any,
    table_cls: Any,
    table_style_cls: Any,
    colors: Any,
) -> Any:
    data = [[_pdf_cell("Field", body, bold=True), _pdf_cell("Value", body, bold=True)]]
    data.extend(
        [_pdf_cell(str(label), body, bold=True), _pdf_cell(str(value), body)]
        for label, value in rows
    )
    table = table_cls(data, colWidths=[38 * 2.83465, 125 * 2.83465])
    table.setStyle(
        table_style_cls(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def _pdf_grid(
    rows: list[list[str]],
    body: Any,
    table_cls: Any,
    table_style_cls: Any,
    colors: Any,
) -> Any:
    data = [
        [_pdf_cell(str(cell), body, bold=index == 0) for cell in row]
        for index, row in enumerate(rows)
    ]
    table = table_cls(data, colWidths=[58 * 2.83465, 25 * 2.83465, 25 * 2.83465])
    table.setStyle(
        table_style_cls(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def _pdf_cell(text: str, body: Any, *, bold: bool = False) -> Any:
    from reportlab.platypus import Paragraph

    style = body if not bold else body.clone("Bold", fontName=body.fontName, fontSize=body.fontSize)
    return Paragraph(xml_escape(text), style)


# --------------------------------------------------------------------------- #
# DOCX
# --------------------------------------------------------------------------- #


def _export_docx(report: Report) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    document = Document()
    styles = document.styles
    styles["Normal"].font.name = "Calibri"
    styles["Normal"].font.size = Pt(10)

    heading = document.add_heading(f"Contract risk report — {report.document.filename}", level=0)
    heading.alignment = WD_ALIGN_PARAGRAPH.LEFT

    disclaimer = document.add_paragraph(report.disclaimer)
    disclaimer.runs[0].italic = True

    document.add_heading("Summary", level=1)
    summary = document.add_table(rows=0, cols=2)
    summary.style = "Light Grid Accent 1"
    for label, value in (
        ("Analysis", report.analysis_id),
        ("Document", report.document.filename),
        ("MIME type", report.document.mime),
        ("SHA-256", report.document.sha256),
        ("Pages", str(report.document.page_count or "n/a")),
        ("Words", str(report.document.word_count)),
        ("Generated", _stamp(report.provenance.generated_at)),
        ("Jurisdiction", report.options.jurisdiction),
        ("Depth", str(report.options.depth)),
    ):
        cells = summary.add_row().cells
        cells[0].text = label
        cells[1].text = value

    document.add_heading("Risk score", level=1)
    document.add_paragraph(
        f"{report.risk_score.level} — {report.risk_score.overall}/100. {report.risk_score.explanation}"
    )
    severity_table = document.add_table(rows=1, cols=2)
    severity_table.style = "Light Grid Accent 1"
    severity_table.rows[0].cells[0].text = "Severity"
    severity_table.rows[0].cells[1].text = "Findings"
    for severity in ("critical", "high", "medium", "low"):
        cells = severity_table.add_row().cells
        cells[0].text = severity.title()
        cells[1].text = str(_severity_count(report, severity))

    document.add_heading("Dimensions", level=1)
    dimension_table = document.add_table(rows=1, cols=3)
    dimension_table.style = "Light Grid Accent 1"
    for index, label in enumerate(("Dimension", "Score", "Findings")):
        dimension_table.rows[0].cells[index].text = label
    for dimension in report.dimensions:
        cells = dimension_table.add_row().cells
        cells[0].text = dimension.dimension.value.replace("_", " ").title()
        cells[1].text = str(dimension.score)
        cells[2].text = str(dimension.finding_count)

    document.add_page_break()  # type: ignore[no-untyped-call]
    document.add_heading("Findings", level=1)
    if not report.risks:
        document.add_paragraph("No rule or model findings.")
    for finding in report.risks:
        document.add_heading(f"{finding.name} ({finding.severity.value.upper()})", level=2)
        document.add_paragraph(
            f"Dimension: {finding.dimension.value} · Confidence: {finding.confidence:.0%} · "
            f"Source: {finding.source}"
        )
        document.add_paragraph(finding.explanation)
        recommendation = document.add_paragraph()
        recommendation.add_run("Recommendation: ").bold = True
        recommendation.add_run(finding.recommendation)
        if finding.evidence.excerpt:
            evidence = document.add_paragraph(finding.evidence.excerpt)
            evidence.style = "Intense Quote"

    document.add_heading("Missing protections", level=1)
    if not report.missing_clauses:
        document.add_paragraph("None detected.")
    for missing in report.missing_clauses:
        item = document.add_paragraph(style="List Bullet")
        item.add_run(f"{missing.name} ({missing.importance.value.upper()}): ").bold = True
        item.add_run(missing.rationale)
        if missing.suggested_clause:
            document.add_paragraph(missing.suggested_clause, style="Intense Quote")

    document.add_heading("Model analysis", level=1)
    document.add_paragraph(f"Status: {report.ai_analysis.status}")
    if report.ai_analysis.document_type != "unknown":
        document.add_paragraph(f"Document type: {report.ai_analysis.document_type}")
    for paragraph in (
        report.ai_analysis.executive_summary,
        report.ai_analysis.negotiation_leverage,
        report.ai_analysis.red_flags,
        report.ai_analysis.overall_verdict,
        report.ai_analysis.error or "",
    ):
        if paragraph:
            document.add_paragraph(paragraph)
    for concern in report.ai_analysis.top_concerns:
        document.add_heading(concern.name, level=2)
        document.add_paragraph(concern.why)
        document.add_paragraph(concern.action)

    document.add_page_break()  # type: ignore[no-untyped-call]
    document.add_heading("Clauses", level=1)
    for clause in report.clauses:
        document.add_heading(f"{clause.id} — {clause.section or clause.type}", level=2)
        document.add_paragraph(clause.text)
    if not report.clauses:
        document.add_paragraph("No clauses extracted.")

    document.add_heading("Sections", level=1)
    if report.sections:
        for section in report.sections:
            document.add_paragraph(section.title, style="List Bullet")
    else:
        document.add_paragraph("No sections detected.")

    document.add_heading("Coverage and provenance", level=1)
    document.add_paragraph(
        f"Sections {report.coverage.sections_analyzed}/{report.coverage.sections_total} · "
        f"characters {report.coverage.chars_analyzed}/{report.coverage.chars_total} · "
        f"truncated {report.coverage.truncated} · strategy {report.coverage.strategy}"
    )
    document.add_paragraph(
        f"App {report.provenance.app_version} · schema {report.provenance.report_schema} · "
        f"rules {report.provenance.rules_version} · prompts {report.provenance.prompt_version}"
    )
    document.add_paragraph(
        f"Provider {report.provenance.provider} · model {report.provenance.model} · "
        f"duration {report.provenance.duration_ms} ms"
    )
    document.add_paragraph(report.disclaimer)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


__all__ = [
    "ExportError",
    "ExportFormat",
    "SUPPORTED_EXPORT_FORMATS",
    "export_report",
    "filename_for",
    "media_type",
    "normalise_format",
]

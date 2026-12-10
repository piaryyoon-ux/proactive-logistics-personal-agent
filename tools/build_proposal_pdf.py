#!/usr/bin/env python3
"""Build the Miri 10-page proposal PDF from docs/PROPOSAL_10P.md.

Markdown -> reportlab platypus (A4, Korean). Uses the subset Noto Sans KR
TrueType face in tools/fonts/ so the PDF stays small.

Usage: python3 tools/build_proposal_pdf.py [src.md] [out.pdf] [body_pt]
"""
from __future__ import annotations

import os
import re
import sys

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    PageTemplate,
    Paragraph,
    Preformatted,
    Spacer,
    Table,
    TableStyle,
)

FONT = "tools/fonts/NotoSansKR.ttf"
pdfmetrics.registerFont(TTFont("NotoKR", FONT))

BODY = float(sys.argv[3]) if len(sys.argv) > 3 else 10.2
LEAD = BODY * 1.62

S = {
    "title": ParagraphStyle("title", fontName="NotoKR", fontSize=21, leading=26,
                            spaceAfter=6, textColor=colors.HexColor("#0b1220")),
    "h2": ParagraphStyle("h2", fontName="NotoKR", fontSize=14.4, leading=19,
                         spaceBefore=18, spaceAfter=6, textColor=colors.HexColor("#0f766e")),
    "h3": ParagraphStyle("h3", fontName="NotoKR", fontSize=11.2, leading=15,
                         spaceBefore=9, spaceAfter=3, textColor=colors.HexColor("#1f2937")),
    "body": ParagraphStyle("body", fontName="NotoKR", fontSize=BODY, leading=LEAD,
                           spaceAfter=5, alignment=TA_LEFT, wordWrap="CJK", splitLongWords=1),
    "bullet": ParagraphStyle("bullet", fontName="NotoKR", fontSize=BODY, leading=LEAD,
                             leftIndent=11, bulletIndent=2, spaceAfter=3, wordWrap="CJK",
                             splitLongWords=1),
    "num": ParagraphStyle("num", fontName="NotoKR", fontSize=BODY, leading=LEAD,
                          leftIndent=16, bulletIndent=2, spaceAfter=3, wordWrap="CJK",
                          splitLongWords=1),
    "cell": ParagraphStyle("cell", fontName="NotoKR", fontSize=BODY - 1.2,
                           leading=(BODY - 1.2) * 1.45, wordWrap="CJK", splitLongWords=1),
    "cellhead": ParagraphStyle("cellhead", fontName="NotoKR", fontSize=BODY - 1.2,
                               leading=(BODY - 1.2) * 1.45, wordWrap="CJK",
                               textColor=colors.white, splitLongWords=1),
    "code": ParagraphStyle("code", fontName="NotoKR", fontSize=BODY - 1.6,
                           leading=(BODY - 1.6) * 1.4, wordWrap="CJK"),
    "quote": ParagraphStyle("quote", fontName="NotoKR", fontSize=BODY, leading=LEAD,
                            leftIndent=10, textColor=colors.HexColor("#374151"),
                            wordWrap="CJK", splitLongWords=1),
}


def inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r'<font color="#0f766e">\1</font>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*]+)\*(?![\w*])", r"<i>\1</i>", text)
    return text


def make_table(rows: list[str]) -> Table:
    grid = []
    for row in rows:
        if re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", row) and "-" in row:
            continue
        grid.append([c.strip() for c in row.strip().strip("|").split("|")])
    ncols = max(len(r) for r in grid)
    grid = [r + [""] * (ncols - len(r)) for r in grid]
    data = []
    for i, row in enumerate(grid):
        st = S["cellhead"] if i == 0 else S["cell"]
        data.append([Paragraph(inline(c), st) for c in row])
    avail = 168 * mm
    weights = []
    for c in range(ncols):
        longest = max(len(r[c]) for r in grid)
        weights.append(max(longest, 5) ** 0.8)
    total = sum(weights)
    widths = [avail * w / total for w in weights]
    # give every column at least 20 mm so short Korean labels stay on one line
    floor = min(22 * mm, avail / ncols)
    if any(w < floor for w in widths):
        deficit = sum(max(0.0, floor - w) for w in widths)
        flex = sum(w for w in widths if w > floor) or 1.0
        widths = [max(w, floor) - (max(0.0, w - floor) / flex) * deficit for w in widths]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#134e4a")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7f7")]),
    ]))
    return t


def cover():
    from reportlab.platypus import Spacer as Sp
    big = ParagraphStyle("big", fontName="NotoKR", fontSize=30, leading=38,
                         textColor=colors.HexColor("#0b1220"), spaceAfter=2)
    mid = ParagraphStyle("mid", fontName="NotoKR", fontSize=13, leading=20,
                         textColor=colors.HexColor("#0f766e"))
    small = ParagraphStyle("small", fontName="NotoKR", fontSize=10.5, leading=17,
                           textColor=colors.HexColor("#374151"), alignment=TA_LEFT)
    rows = [
        ["작품명", "미리 (Miri) — 라스트마일 물류 담당자를 위한 퍼스널 에이전트"],
        ["대회", "2026 LangChain Personal Agent Hackathon (AIFactory 9326)"],
        ["심사 기준", "알아차림 → 판단 → 준비 → 통제(승인) → 기록"],
        ["팀", "팀 미리 (1인) · 윤희원 (Dylan Yun)"],
        ["제출일", "2026-12-10"],
        ["저장소", "github.com/piaryyoon-ux/proactive-logistics-personal-agent"],
        ["재현", "pip install -e \".[dev]\" && PYTHONPATH=src python -m miri demo"],
        ["연락", "piaryyoon@gmail.com"],
    ]
    data = [[Paragraph(f"<b>{k}</b>", small), Paragraph(v, small)] for k, v in rows]
    t = Table(data, colWidths=[24 * mm, 132 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#e5e7eb")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return [Sp(1, 62 * mm), Paragraph("미리", big), Paragraph("(Miri)", mid), Sp(1, 8 * mm),
            Paragraph("새 정보가 없으면 조용히 있고, 새 정보가 있으면 다음 단계까지 준비해 둔다.<br/>"
                      "돈과 사람에게 가는 일은 내 승인 뒤에만.", mid),
            Sp(1, 26 * mm), t]


def build(src: str, dst: str) -> int:
    lines = open(src, encoding="utf-8").read().splitlines()
    story = []
    buf: list[str] = []
    i = 0

    def flush() -> None:
        if buf:
            story.append(Paragraph(inline(" ".join(buf)), S["body"]))
            buf.clear()

    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("```"):
            flush()
            i += 1
            block = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            story.append(Preformatted("\n".join(block), S["code"]))
            story.append(Spacer(1, 4))
            i += 1
            continue
        if not s:
            flush(); i += 1; continue
        if re.fullmatch(r"-{3,}", s):
            flush()
            story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#d1d5db"),
                                    spaceBefore=4, spaceAfter=6))
            i += 1; continue
        if s.startswith("|") and i + 1 < len(lines) and lines[i + 1].strip().startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i]); i += 1
            story.append(make_table(rows))
            story.append(Spacer(1, 7))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            flush()
            lvl = len(m.group(1)); text = inline(m.group(2))
            if lvl == 1:
                story.append(Paragraph(text, S["title"]))
                story.append(HRFlowable(width="100%", thickness=1.1, color=colors.HexColor("#0f766e"),
                                        spaceBefore=2, spaceAfter=8))
            elif lvl == 2:
                story.append(Paragraph(text, S["h2"]))
            else:
                story.append(Paragraph(text, S["h3"]))
            i += 1; continue
        if re.match(r"^[-*]\s+", s):
            flush()
            story.append(Paragraph(inline(re.sub(r"^[-*]\s+", "", s)), S["bullet"], bulletText="•"))
            i += 1; continue
        m = re.match(r"^(\d+)\.\s+(.*)$", s)
        if m:
            flush()
            story.append(Paragraph(inline(m.group(2)), S["num"], bulletText=f"{m.group(1)}."))
            i += 1; continue
        if s.startswith(">"):
            flush()
            story.append(Paragraph(inline(s.lstrip("> ")), S["quote"]))
            i += 1; continue
        buf.append(s); i += 1
    flush()

    if os.environ.get("COVER", "0") == "1":
        from reportlab.platypus import PageBreak
        story = cover() + [PageBreak()] + story

    doc = BaseDocTemplate(dst, pagesize=A4, leftMargin=21 * mm, rightMargin=21 * mm,
                          topMargin=17 * mm, bottomMargin=16 * mm,
                          title="미리 (Miri) — 10쪽 설명서", author="윤희원",
                          subject="2026 LangChain Personal Agent Hackathon")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("NotoKR", 7.2)
        canvas.setFillColor(colors.HexColor("#9ca3af"))
        canvas.drawString(doc_.leftMargin, 9 * mm,
                          "미리 (Miri) · 2026 LangChain Personal Agent Hackathon · 팀 미리")
        canvas.drawRightString(A4[0] - doc_.rightMargin, 9 * mm, str(doc_.page))
        canvas.restoreState()

    doc.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=footer)])
    doc.build(story)
    import pymupdf
    n = pymupdf.open(dst).page_count
    return n


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "docs/PROPOSAL_10P.md"
    dst = sys.argv[2] if len(sys.argv) > 2 else "docs/PROPOSAL_10P.pdf"
    pages = build(src, dst)
    print(f"wrote {dst} ({pages} pages)")

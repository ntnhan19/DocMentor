from datetime import datetime
import logging
import os
from typing import List, Dict, Any, Tuple
from xml.sax.saxutils import escape

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak

logger = logging.getLogger(__name__)

_FONT_CANDIDATES: List[Tuple[str, str]] = [
    # Linux (Render / Debian / Ubuntu)
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    # Windows local development
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("C:/Windows/Fonts/tahoma.ttf", "C:/Windows/Fonts/tahomabd.ttf"),
]


def _register_unicode_fonts() -> Tuple[str, str]:
    """Register a Vietnamese-capable Unicode TTF font pair on Linux or Windows."""
    if "DocMentorSans" in pdfmetrics.getRegisteredFontNames():
        return "DocMentorSans", "DocMentorSans-Bold"

    for reg_path, bold_path in _FONT_CANDIDATES:
        if os.path.exists(reg_path) and os.path.exists(bold_path):
            try:
                pdfmetrics.registerFont(TTFont("DocMentorSans", reg_path))
                pdfmetrics.registerFont(TTFont("DocMentorSans-Bold", bold_path))
                pdfmetrics.registerFontFamily(
                    "DocMentorSans",
                    normal="DocMentorSans",
                    bold="DocMentorSans-Bold",
                )
                return "DocMentorSans", "DocMentorSans-Bold"
            except Exception as e:
                logger.warning(f"Could not register font {reg_path}: {e}")

    return "Helvetica", "Helvetica-Bold"


class ExportService:
    """Service for exporting summaries and quizzes with full Vietnamese Unicode support."""

    def __init__(self):
        self.export_dir = "exports"
        os.makedirs(self.export_dir, exist_ok=True)
        self.font_regular, self.font_bold = _register_unicode_fonts()

    def export_summary_to_pdf(
        self,
        document_title: str,
        summary: str,
        metadata: Dict[str, Any] = None,
    ) -> str:
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            filepath = os.path.join(self.export_dir, f"summary_{timestamp}.pdf")

            doc = SimpleDocTemplate(filepath, pagesize=A4)
            story = []
            styles = getSampleStyleSheet()

            title_style = ParagraphStyle(
                "CustomTitle",
                parent=styles["Heading1"],
                fontName=self.font_bold,
                fontSize=18,
                textColor=colors.HexColor("#4B8BBE"),
                spaceAfter=24,
                alignment=1,
            )
            heading_style = ParagraphStyle(
                "CustomHeading",
                parent=styles["Heading2"],
                fontName=self.font_bold,
                fontSize=13,
                spaceAfter=10,
            )
            body_style = ParagraphStyle(
                "CustomBody",
                parent=styles["BodyText"],
                fontName=self.font_regular,
                fontSize=11,
                leading=16,
                spaceAfter=12,
            )
            footer_style = ParagraphStyle(
                "Footer",
                parent=styles["Normal"],
                fontName=self.font_regular,
                fontSize=9,
                textColor=colors.grey,
                alignment=1,
            )

            story.append(Paragraph("TÓM TẮT TÀI LIỆU", title_style))
            story.append(Spacer(1, 0.15 * inch))
            story.append(Paragraph(f"<b>Tài liệu:</b> {escape(document_title or '')}", body_style))

            if metadata:
                story.append(
                    Paragraph(f"<b>Độ dài:</b> {escape(str(metadata.get('length', 'medium')).title())}", body_style)
                )
                story.append(Paragraph(f"<b>Số từ:</b> {int(metadata.get('word_count', 0))}", body_style))

            story.append(Paragraph(f"<b>Ngày tạo:</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}", body_style))
            story.append(Spacer(1, 0.25 * inch))
            story.append(Paragraph("NỘI DUNG TÓM TẮT:", heading_style))

            for para in (summary or "").split("\n"):
                if para.strip():
                    story.append(Paragraph(escape(para.strip()), body_style))

            story.append(Spacer(1, 0.4 * inch))
            story.append(Paragraph("Được tạo bởi DocMentor - AI Document Analysis System", footer_style))

            doc.build(story)
            return filepath
        except Exception as e:
            logger.error(f"Error exporting PDF summary: {e}")
            raise

    def export_summary_to_docx(
        self,
        document_title: str,
        summary: str,
        metadata: Dict[str, Any] = None,
    ) -> str:
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            filepath = os.path.join(self.export_dir, f"summary_{timestamp}.docx")

            doc = DocxDocument()
            title = doc.add_heading("TÓM TẮT TÀI LIỆU", 0)
            title.alignment = WD_ALIGN_PARAGRAPH.CENTER

            doc.add_paragraph()
            info_para = doc.add_paragraph()
            info_para.add_run("Tài liệu: ").bold = True
            info_para.add_run(document_title or "")

            if metadata:
                length_para = doc.add_paragraph()
                length_para.add_run("Độ dài: ").bold = True
                length_para.add_run(str(metadata.get("length", "medium")).title())

                count_para = doc.add_paragraph()
                count_para.add_run("Số từ: ").bold = True
                count_para.add_run(str(metadata.get("word_count", 0)))

            date_para = doc.add_paragraph()
            date_para.add_run("Ngày tạo: ").bold = True
            date_para.add_run(datetime.now().strftime("%d/%m/%Y %H:%M"))

            doc.add_paragraph()
            doc.add_heading("NỘI DUNG TÓM TẮT:", level=1)

            for para in (summary or "").split("\n"):
                if para.strip():
                    p = doc.add_paragraph(para.strip())
                    p.paragraph_format.line_spacing = 1.5

            doc.add_paragraph()
            footer = doc.add_paragraph("Được tạo bởi DocMentor - AI Document Analysis System")
            footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
            footer_run = footer.runs[0]
            footer_run.font.size = Pt(9)
            footer_run.font.color.rgb = RGBColor(128, 128, 128)

            doc.save(filepath)
            return filepath
        except Exception as e:
            logger.error(f"Error exporting DOCX summary: {e}")
            raise

    def export_quiz_to_pdf(
        self,
        document_title: str,
        questions: List[Dict[str, Any]],
        difficulty: str,
        include_answers: bool = False,
    ) -> str:
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            filepath = os.path.join(self.export_dir, f"quiz_{timestamp}.pdf")

            doc = SimpleDocTemplate(filepath, pagesize=A4)
            story = []
            styles = getSampleStyleSheet()

            title_style = ParagraphStyle(
                "QuizTitle",
                parent=styles["Heading1"],
                fontName=self.font_bold,
                fontSize=18,
                textColor=colors.HexColor("#4B8BBE"),
                spaceAfter=20,
                alignment=1,
            )
            info_style = ParagraphStyle(
                "QuizInfo",
                parent=styles["Normal"],
                fontName=self.font_regular,
                fontSize=11,
                leading=15,
            )
            question_style = ParagraphStyle(
                "Question",
                parent=styles["Normal"],
                fontName=self.font_bold,
                fontSize=11,
                leading=15,
                spaceAfter=6,
            )
            option_style = ParagraphStyle(
                "Option",
                parent=styles["Normal"],
                fontName=self.font_regular,
                fontSize=10,
                leading=14,
                leftIndent=20,
                spaceAfter=4,
            )

            story.append(Paragraph("BÀI KIỂM TRA", title_style))
            story.append(Spacer(1, 0.15 * inch))
            story.append(Paragraph(f"<b>Tài liệu:</b> {escape(document_title or '')}", info_style))
            story.append(Paragraph(f"<b>Độ khó:</b> {escape((difficulty or '').title())}", info_style))
            story.append(Paragraph(f"<b>Số câu hỏi:</b> {len(questions)}", info_style))
            story.append(Paragraph(f"<b>Ngày tạo:</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}", info_style))
            story.append(Spacer(1, 0.25 * inch))

            for idx, q in enumerate(questions, 1):
                story.append(Paragraph(f"Câu {idx}: {escape(str(q.get('question', '')))}", question_style))
                for option in q.get("options", []):
                    story.append(Paragraph(escape(str(option)), option_style))
                story.append(Spacer(1, 0.12 * inch))

            if include_answers:
                story.append(PageBreak())
                story.append(Paragraph("ĐÁP ÁN", title_style))
                story.append(Spacer(1, 0.2 * inch))
                for idx, q in enumerate(questions, 1):
                    correct = escape(str(q.get("correct", "")))
                    explanation = escape(str(q.get("explanation", "")))
                    story.append(Paragraph(f"Câu {idx}: <b>{correct}</b> - {explanation}", info_style))
                    story.append(Spacer(1, 0.1 * inch))

            doc.build(story)
            return filepath
        except Exception as e:
            logger.error(f"Error exporting PDF quiz: {e}")
            raise

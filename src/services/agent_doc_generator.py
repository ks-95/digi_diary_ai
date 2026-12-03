from pathlib import Path
from typing import List, Dict, Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

from models.models import Case, CaseDiary, SeizureRecord, StatementRecord
from utils.roman import format_indian_date, int_to_roman


GENERATED_DIR = Path(__file__).resolve().parent.parent / "generated_docs"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)


def _set_cell_borders(table) -> None:
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for border_name in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{border_name}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "6")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "1E293B")
        borders.append(el)
    tblPr.append(borders)


def _set_cell_text(cell, text: str, bold: bool = False, size: int = 9, align=None) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    if align is not None:
        p.alignment = align
    run = p.add_run(text or "")
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "Calibri"


def _clean_filename(val: str) -> str:
    return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (val or "doc"))


def build_case_diary_docx(case: Case, diaries: List[CaseDiary], output_dir: Path = GENERATED_DIR) -> str:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.5)
        sec.bottom_margin = Inches(0.5)
        sec.left_margin = Inches(0.55)
        sec.right_margin = Inches(0.55)

    cd_header_law = "UNDER SECTION 172 Cr.P.C" if (case.legal_code or "").upper() == "CRPC_1973" else "UNDER SECTION 192 B.N.S.S"
    fir_dt = format_indian_date(case.complaint_date) if case.complaint_date else ""

    for idx, diary in enumerate(diaries):
        if idx > 0:
            doc.add_page_break()

        table = doc.add_table(rows=6, cols=4)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_cell_borders(table)

        r0 = table.rows[0]
        r0.cells[0].merge(r0.cells[3])
        _set_cell_text(r0.cells[0], f"CASE DIARY {cd_header_law}\n(PRB Form No. 43 – Vide Rule 239)", bold=True, size=11, align=WD_ALIGN_PARAGRAPH.CENTER)

        r1 = table.rows[1]
        r1.cells[0].merge(r1.cells[1])
        r1.cells[2].merge(r1.cells[3])
        _set_cell_text(r1.cells[0], f"P.S.: {case.police_station or ''}", bold=True, size=9)
        _set_cell_text(r1.cells[2], f"DISTRICT: {case.district or ''}", bold=True, size=9)

        r2 = table.rows[2]
        r2.cells[1].merge(r2.cells[2])
        secs = ", ".join(diary.sections_snapshot or case.offense_sections or [])
        _set_cell_text(r2.cells[0], f"FIR No. {case.fir_number}", bold=True, size=9)
        _set_cell_text(r2.cells[1], f"Date: {fir_dt}", bold=True, size=9)
        _set_cell_text(r2.cells[3], f"Section: {secs}", bold=True, size=9)

        r3 = table.rows[3]
        r3.cells[0].merge(r3.cells[3])
        _set_cell_text(r3.cells[0], f"Name of the complainant: {case.complainant_name}", bold=True, size=9)

        cd_roman = diary.cd_number_roman or int_to_roman(idx + 1)
        r4 = table.rows[4]
        r4.cells[0].merge(r4.cells[1])
        r4.cells[2].merge(r4.cells[3])
        _set_cell_text(r4.cells[0], f"CD No: {cd_roman}", bold=True, size=10)
        _set_cell_text(r4.cells[2], f"Date: {format_indian_date(diary.entry_date)}", bold=True, size=10)

        r5 = table.rows[5]
        r5.cells[1].merge(r5.cells[2])
        _set_cell_text(r5.cells[0], f"Arrested and sent up:\n{diary.arrested_accused or 'NIL'}", size=8)
        _set_cell_text(r5.cells[1], f"Released on bail:\n{diary.bailed_accused or 'NIL'}", size=8)
        _set_cell_text(r5.cells[3], f"At Large:\n{diary.at_large_accused or 'NIL'}", size=8)

        ent_table = doc.add_table(rows=1, cols=4)
        ent_table.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_cell_borders(ent_table)
        hdr = ent_table.rows[0].cells
        _set_cell_text(hdr[0], "Sl No. & hours of entry", bold=True, size=9)
        _set_cell_text(hdr[1], "Place of entry", bold=True, size=9)
        _set_cell_text(hdr[2], "Synopsis of entry", bold=True, size=9)
        _set_cell_text(hdr[3], "PARTICULARS OF ENQUIRY", bold=True, size=9)

        rows_data = diary.entries or [
            {"sl_no": "I", "time": diary.diary_entry_time or "12:00 hrs", "place": diary.place_of_entry or case.police_station or "", "synopsis": diary.action_taken, "particulars": diary.investigation_summary}
        ]
        widths = [Inches(1.0), Inches(1.1), Inches(1.4), Inches(3.8)]
        for row_data in rows_data:
            row = ent_table.add_row().cells
            _set_cell_text(row[0], f"{row_data.get('sl_no', '')}\n{row_data.get('time', '')}", bold=True, size=8)
            _set_cell_text(row[1], row_data.get("place", diary.place_of_entry or case.police_station or ""), size=8)
            _set_cell_text(row[2], row_data.get("synopsis", ""), bold=True, size=8)
            _set_cell_text(row[3], row_data.get("particulars", ""), size=9)
            for c, w in zip(row, widths):
                c.width = w

        sig_row = ent_table.add_row().cells
        sig_row[0].merge(sig_row[2])
        _set_cell_text(sig_row[0], f"SHA-256 Audit: {diary.entry_hash[:24]}...", size=7)
        _set_cell_text(
            sig_row[3],
            f"\nSubmitted\n..................................\n(Signature of the I.O.)\n{case.io_name or 'SI Investigation Officer'}\n{case.police_station or ''}, {case.district or ''}",
            bold=True,
            size=9,
            align=WD_ALIGN_PARAGRAPH.RIGHT,
        )

    suffix = f"CD_{diaries[0].cd_number_roman or 'I'}" if len(diaries) == 1 else "Full_Case_Diary_Book"
    file_path = output_dir / f"{_clean_filename(case.crime_number)}_{suffix}.docx"
    doc.save(str(file_path))
    return str(file_path)


def build_seizure_list_docx(case: Case, seizure: SeizureRecord, output_dir: Path = GENERATED_DIR) -> str:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = Document()
    sec_ref = "u/s 102 Cr.P.C" if (case.legal_code or "").upper() == "CRPC_1973" else "u/s 105 / 106 B.N.S.S"
    fir_dt = format_indian_date(case.complaint_date) if case.complaint_date else ""

    h = doc.add_heading("SEIZURE LIST / MEMO", level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph(f"({sec_ref})")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_paragraph(
        f"1. Police Station & Case Ref: {case.police_station or ''}, Dist. {case.district or ''} | FIR No. {case.fir_number} dtd. {fir_dt}\n"
        f"2. Sections: {', '.join((case.offense_sections or []) + (case.added_sections or []))}\n"
        f"3. Date & Time of Seizure: {seizure.seizure_date} at {seizure.seizure_time}\n"
        f"4. Place of Seizure: {seizure.place_of_seizure}\n"
        f"5. Name & Particulars of Person from whom Seized: {seizure.seized_from_name}"
        f"{' (' + seizure.seized_from_details + ')' if seizure.seized_from_details else ''}\n"
        f"6. PS Property Regd (PR) No.: {seizure.pr_reg_no or 'Pending'}"
        + (f"\n7. Videography / e-Sakshya Ref: {seizure.videography_ref}" if seizure.videography_ref else "")
    )

    doc.add_heading("List of Articles / Exhibits Seized", level=2)
    table = doc.add_table(rows=1, cols=5)
    _set_cell_borders(table)
    hdr = table.rows[0].cells
    for idx, label in enumerate(("Sl No.", "Description of Article / Property", "IMEI / ID / Ref", "Est. Value", "Remarks")):
        _set_cell_text(hdr[idx], label, bold=True, size=9)

    for it in seizure.items or []:
        row = table.add_row().cells
        _set_cell_text(row[0], str(it.get("sl_no", "")), size=9)
        _set_cell_text(row[1], it.get("description", ""), size=9)
        _set_cell_text(row[2], it.get("imei_or_id") or "-", size=9)
        _set_cell_text(row[3], it.get("estimated_value") or "NA", size=9)
        _set_cell_text(row[4], it.get("remarks") or "-", size=9)

    doc.add_heading("Seizure Witnesses", level=2)
    for idx, w in enumerate(seizure.witnesses or [], start=1):
        doc.add_paragraph(
            f"{idx}. {w.get('name', '')}"
            f"{', S/O ' + w['father_name'] if w.get('father_name') else ''}"
            f"{', R/O ' + w['address'] if w.get('address') else ''}"
            f"{' (Mob: ' + w['phone'] + ')' if w.get('phone') else ''}"
        )

    doc.add_paragraph("\n\nSignature of Person from whom Seized: ______________________")
    sig = doc.add_paragraph(f"\nSeizing Officer:\n{seizure.seizing_officer}\n{case.police_station or ''}, {case.district or ''}")
    sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    file_path = output_dir / f"{_clean_filename(case.crime_number)}_Seizure_{str(seizure.seizure_id)[:8]}.docx"
    doc.save(str(file_path))
    return str(file_path)


def build_statement_docx(case: Case, statement: StatementRecord, output_dir: Path = GENERATED_DIR) -> str:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = Document()
    fir_dt = format_indian_date(case.complaint_date) if case.complaint_date else ""
    secs = ", ".join((case.offense_sections or []) + (case.added_sections or []))
    header = (
        f"Statement of {statement.person_name}"
        f"{' (' + statement.age + ')' if statement.age else ''}"
        f"{', S/O ' + statement.father_name if statement.father_name else ''}"
        f"{', R/O ' + statement.address if statement.address else ''} "
        f"recorded {statement.legal_section} in C/W- {case.police_station or ''} Case No. {case.fir_number}, "
        f"dt. {fir_dt} u/s {secs}."
    )
    p_hdr = doc.add_paragraph()
    r = p_hdr.add_run(header)
    r.bold = True
    r.font.size = Pt(11)

    doc.add_paragraph("")
    body_p = doc.add_paragraph(statement.statement_text)
    body_p.paragraph_format.line_spacing = 1.25

    doc.add_paragraph("")
    footer = doc.add_paragraph(
        f"Recorded by me\n\n{statement.recorded_by}\nCamp at {statement.camp_location}\nDate: {statement.statement_date}"
    )
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    file_path = output_dir / f"{_clean_filename(case.crime_number)}_Statement_{_clean_filename(statement.person_name)}.docx"
    doc.save(str(file_path))
    return str(file_path)


def build_wbp39_chargesheet_docx(case: Case, cs_data: Dict[str, Any], output_dir: Path = GENERATED_DIR) -> str:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.55)
        sec.bottom_margin = Inches(0.55)
        sec.left_margin = Inches(0.6)
        sec.right_margin = Inches(0.6)

    legal_hdr = "(Under section 173 Cr.P.C)" if (case.legal_code or "").upper() == "CRPC_1973" else "(Under section 193 B.N.S.S)"
    t = doc.add_heading("W.B.P Form No. 39   CHARGE SHEET / FINAL REPORT", level=0)
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub = doc.add_paragraph(f"{legal_hdr}\n{cs_data.get('court_name', 'IN THE COURT OF Ld. CJM')}")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_paragraph(
        f"1. Dist: {cs_data.get('district', '')} | P.S.: {cs_data.get('police_station', '')} | "
        f"Year: {cs_data.get('year', '')} | FIR No.: {cs_data.get('fir_no', case.fir_number)} | Date: {cs_data.get('fir_date', '')}\n"
        f"2. Final Report / Charge sheet No: {cs_data.get('chargesheet_no', '')}   3. Date: {cs_data.get('chargesheet_date', '')}"
    )

    acts_lines = [f"   ({i+1}) Act: {a.get('act', '')} — Section: {a.get('sections', '')}" for i, a in enumerate(cs_data.get("acts_and_sections") or [])]
    doc.add_paragraph("4. Acts & Sections:\n" + ("\n".join(acts_lines) if acts_lines else "   NA"))
    doc.add_paragraph(
        f"5. Type of final report: {cs_data.get('final_report_type', 'Charge Sheeted')}\n"
        f"6. If F.R un-occurred: {cs_data.get('fr_unoccurred_reason', 'NA')}\n"
        f"7. Supplementary or Original: {cs_data.get('supplementary_or_original', 'Original')}\n"
        f"8. Name, Rank and Number of I.O.(s): {cs_data.get('io_names', '')}\n"
        f"9. (a) Complainant / Informant: {cs_data.get('complainant_name', case.complainant_name)}  "
        f"(b) Father's Name: {cs_data.get('complainant_father_name', '')}\n"
        f"10. Date on which complainant was informed of result: {cs_data.get('complainant_informed_date', '')}"
    )

    doc.add_paragraph("11. Detail of properties/Articles/Document recovered/Seized during investigation and relied upon:")
    props = cs_data.get("seized_properties") or []
    ptable = doc.add_table(rows=1, cols=6)
    _set_cell_borders(ptable)
    for idx, col in enumerate(("SL No", "Property Description", "Est. Value", "PS Property Regd No.", "From whom/where seized", "Disposal")):
        _set_cell_text(ptable.rows[0].cells[idx], col, bold=True, size=8)
    if props:
        for pr in props:
            r = ptable.add_row().cells
            _set_cell_text(r[0], str(pr.get("sl_no", "")), size=8)
            _set_cell_text(r[1], pr.get("description", ""), size=8)
            _set_cell_text(r[2], pr.get("estimated_value", "NA"), size=8)
            _set_cell_text(r[3], pr.get("ps_property_regd_no", ""), size=8)
            _set_cell_text(r[4], pr.get("seized_from", ""), size=8)
            _set_cell_text(r[5], pr.get("disposal", ""), size=8)
    else:
        r = ptable.add_row().cells
        r[0].merge(r[5])
        _set_cell_text(r[0], "NIL / No physical seizure recorded.", size=8)

    doc.add_paragraph(
        f"\n11.A. Number of accused persons charge sheeted: {cs_data.get('num_accused_chargesheeted', 0)}\n"
        f"11.B. Number of accused persons not charge sheeted: {cs_data.get('num_accused_not_chargesheeted', 'N.A.')}"
    )

    doc.add_paragraph("12. Particulars of accused persons charge sheeted:")
    acc_list = cs_data.get("accused_chargesheeted") or []
    if acc_list:
        for idx, acc in enumerate(acc_list):
            letter = chr(65 + (idx % 26))
            doc.add_paragraph(
                f"({letter}) Name: {acc.get('name', '')} | Father/Husband: {acc.get('father_name', '')} | Age: {acc.get('age', '')}\n"
                f"    Sex: {acc.get('sex', 'Male')} | Nationality: {acc.get('nationality', 'Indian')} | Address: {acc.get('address', '')}\n"
                f"    Date of Arrest: {acc.get('arrest_date', 'NA')} | Date Forwarded: {acc.get('court_forward_date', 'NA')} | Status: {acc.get('status', '')}\n"
                f"    Under Act & Section: {', '.join(acc.get('sections') or [])}"
            )
    else:
        doc.add_paragraph("    NIL (No accused arrested/chargesheeted yet).")

    doc.add_paragraph(f"13. Particulars of accused persons not charge sheeted: {cs_data.get('accused_not_chargesheeted', 'NIL UNDER ALL HEADS.')}")

    doc.add_paragraph("14. Particulars of witnesses to be examined:")
    wtable = doc.add_table(rows=1, cols=5)
    _set_cell_borders(wtable)
    for idx, col in enumerate(("SL No", "Name & Father's Name", "Address / Contact", "Occupation", "Type of evidence")):
        _set_cell_text(wtable.rows[0].cells[idx], col, bold=True, size=8)
    for w in cs_data.get("witnesses") or []:
        r = wtable.add_row().cells
        _set_cell_text(r[0], str(w.get("sl_no", "")), size=8)
        _set_cell_text(r[1], f"{w.get('name', '')} {('S/O ' + w['father_name']) if w.get('father_name') else ''}", size=8)
        _set_cell_text(r[2], f"{w.get('address', '')} {w.get('phone', '')}".strip(), size=8)
        _set_cell_text(r[3], w.get("occupation", ""), size=8)
        _set_cell_text(r[4], w.get("evidence_type", "Witness"), size=8)

    doc.add_paragraph(
        f"\n15. If F.R. is false, action u/s 182/211 IPC / 217/248 BNS: {cs_data.get('false_fr_action', 'N.A.')}\n"
        f"16. Result of laboratory analysis: {cs_data.get('lab_analysis_result', 'N.A.')}"
    )

    doc.add_heading("17. Brief fact of this case:", level=2)
    doc.add_paragraph(cs_data.get("brief_facts", ""))

    for heading, key in (
        ("Money Trail & Beneficiary Account Analysis", "money_trail_summary"),
        ("Digital & Technical Evidence Correlation", "digital_evidence_summary"),
        ("Raids & Arrests", "raids_and_arrests"),
        ("Modus Operandi (Reconstructed from Evidence)", "modus_operandi"),
    ):
        items = cs_data.get(key) or []
        if items:
            doc.add_heading(heading, level=3)
            for item in items:
                doc.add_paragraph(f"• {item}")

    if cs_data.get("accused_wise_evidence"):
        doc.add_heading("Evidences against specific individual accused persons", level=3)
        for ae in cs_data["accused_wise_evidence"]:
            p = doc.add_paragraph()
            r = p.add_run(f"Accused: {ae.get('accused_details', ae.get('accused_name', ''))}\n")
            r.bold = True
            p.add_run(f"Charges: {ae.get('charges', '')}\n")
            p.add_run("Documentary Evidence: " + "; ".join(ae.get("documentary_evidence") or []) + "\n")
            p.add_run("Material Evidence: " + "; ".join(ae.get("material_evidence") or []) + "\n")
            p.add_run("Prosecution Witnesses: " + "; ".join(ae.get("prosecution_witnesses") or []))

    doc.add_heading("Concluding Prayer", level=3)
    doc.add_paragraph(cs_data.get("concluding_prayer", ""))

    sig = doc.add_paragraph(
        f"\nSignature of the Investigating Officer\nSubmitting the Final Report / Charge Sheet\n"
        f"Name: {cs_data.get('submitting_io_name', '')}\n"
        f"Rank: {cs_data.get('submitting_io_rank', '')}\n"
        f"Date: {cs_data.get('dispatch_date', '')}"
    )
    sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    file_path = output_dir / f"{_clean_filename(case.crime_number)}_Chargesheet_WBP39.docx"
    doc.save(str(file_path))
    return str(file_path)

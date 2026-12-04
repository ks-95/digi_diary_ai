import json
from typing import Dict, List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import LearnedRule, TrainingExample, AppSetting
from utils.settings import settings


SKILL_CATALOG: List[Dict[str, str]] = [
    {
        "key": "fir_analysis",
        "name": "1. FIR Intake & Key-Point Extraction",
        "short": "FIR Intake",
        "form_ref": "I.I.F.-I (u/s 173 BNSS) / WBP Form 27",
        "description": "Parses lodged FIRs (typed NCRB I.I.F.-I or handwritten complaints), extracts PS, Case No., GDE, Sections, Complainant, Accused, Bank/Mobile/NCRP artifacts, and IO endorsement.",
    },
    {
        "key": "first_cd",
        "name": "2. First Case Diary (CD No. I)",
        "short": "First CD (CD I)",
        "form_ref": "PRB Form No. 43 (Rule 239) u/s 192 BNSS",
        "description": "Formats CD No. I directly from FIR facts: Entry I (took up investigation citing FIR/GDE), Entry II (complainant examination & initial Sec. 94 BNSS bank/telecom notices), Entry III (Closing).",
    },
    {
        "key": "subsequent_cd",
        "name": "3. Subsequent Case Diary (Auto CD No.)",
        "short": "Next CD (II..N)",
        "form_ref": "PRB Form No. 43 Continuity Ledger",
        "description": "Ingests investigation notes/documents, auto-increments Roman CD No., begins with mandatory RI link to prior CD, maintains custody/bail/section snapshots, and logs attachments.",
    },
    {
        "key": "seizure_and_cd",
        "name": "4. Seizure List & Seizure CD Entry",
        "short": "Seizure & CD",
        "form_ref": "Sec. 105 / 106 BNSS Seizure Memo + CD",
        "description": "Formats itemized Seizure List (IMEI, SIM, bank passbook/card, PR Regd No., independent witnesses, videography ref) and generates matching CD entry referencing all seized items.",
    },
    {
        "key": "statement_and_cd",
        "name": "5. Statement Recording & Attachment CD",
        "short": "Statement u/s 180",
        "form_ref": "Sec. 180 BNSS (or 161 CrPC) + CD",
        "description": "Formats witness/victim/accused statements (English, Bengali, or Hindi) with Camp/Date/Recorded-by block, updates witness registry, and attaches matching Statement CD.",
    },
    {
        "key": "nil_progress_cd",
        "name": "6. Nil-Finding / Routine Progress CD",
        "short": "Nil-Finding CD",
        "form_ref": "PRB Form No. 43 Continuity Entry",
        "description": "Maintains clean statutory continuity when raids yield nil recovery, suspects are absconding, or investigation awaits bank/CDR/CFDEEL lab replies.",
    },
    {
        "key": "chargesheet",
        "name": "7. Final Report / Chargesheet Compilation",
        "short": "Chargesheet WBP-39",
        "form_ref": "W.B.P Form No. 39 (u/s 193 BNSS)",
        "description": "Compiles complete case history, Col 11 Property table, Col 12 Accused profiles, Col 14 Witness table, Col 17 Brief Facts, Modus Operandi, and Accused-wise Evidence Matrix.",
    },
]


SEED_RULES: List[Dict] = [
    {"skill_key": "fir_analysis", "category": "CHECKPOINT", "priority": 1, "rule_text": "Always extract District, Police Station, Year, FIR No., FIR Reg No., Date & Time of FIR, and General Diary Reference (GDE No. & date/time). Normalize padded I.I.F.-I numbers to Case Diary format (e.g. FIR No. 0013 Year 2026 -> 13/2026; FIR No. 0007 Year 2026 -> 07/2026), keeping FIR No. and FIR Date immutable across every subsequent Case Diary."},
    {"skill_key": "fir_analysis", "category": "LEGAL", "priority": 2, "rule_text": "Capture every Act and Section (e.g. 318(2)/318(3)/318(4)/319(2)/336(2)/336(3)/61(2) BNS, 2023 and 66C/66D IT Act, or general BNS/IPC sections) cleanly in normalized list format."},
    {"skill_key": "fir_analysis", "category": "CHECKPOINT", "priority": 3, "rule_text": "Extract all 5 mandatory opening particulars: P.O. (Place of Occurrence with direction/distance from PS), D.O. (Date/Period of Occurrence), D.R. (Date & Time information received at PS), R.O. (Recording Officer / O.C.), and I.O. (Investigating Officer). Detect whether the FIR is a Suo-Moto complaint by a police officer."},
    {"skill_key": "fir_analysis", "category": "CHECKPOINT", "priority": 4, "rule_text": "Extract Complainant particulars (Name, Father's Name, Address, Mobile) and Accused details (Known names/addresses OR Unknown miscreants)."},
    {"skill_key": "fir_analysis", "category": "CHECKPOINT", "priority": 5, "rule_text": "Extract key investigation leads from Item 12 First Information Contents: NCRP Ack No., defrauded amount, ATM/transaction counts, victim & beneficiary Bank A/Cs, UPI IDs, suspect mobile numbers, IMEIs, or physical/witness clues for non-cyber cases."},
    {"skill_key": "fir_analysis", "category": "CHECKPOINT", "priority": 6, "rule_text": "Record Item 13 Action Taken: Officer-in-Charge name and directed Investigating Officer (I.O.) name & rank."},

    {"skill_key": "first_cd", "category": "FORMAT", "priority": 1, "rule_text": "Follow PRB Form No. 43 (Vide Rule 239) under Section 192 BNSS (or 172 CrPC): Header with PS, District, FIR No. (e.g. 13/2026 or 07/2026), FIR Date, Sections, Complainant, CD No: I, CD Date, and Arrested/Bail/At Large grid."},
    {"skill_key": "first_cd", "category": "PHRASING", "priority": 2, "rule_text": "Entry Sl No. I Synopsis must be 'Opening + Perusal of FIR + Gist of the Case'. Particulars must open with: 'This time opening the C.D. for the purpose of investigation.\\nPerused the formal FIR and after perusal the particulars of the offence stand as below-\\nP.O.- ...\\nD.O. - ...\\nD.R. - ...\\nR.O.- ...\\nI.O. – ...' followed by 'At the side noted time, after careful perusal of the FIR, the gist of the case stands as ...' and 'Based on the said written complaint, [PS] has registered case No- [FIR] dt- [Date] U/S- [Sections].'"},
    {"skill_key": "first_cd", "category": "FORMAT", "priority": 3, "rule_text": "Do NOT fabricate unperformed actions in CD No. I. Same-day actions (such as examining the complainant u/s 180 BNSS at a later hour or issuing notices) must appear as separate chronological entries (Sl No. II, III...) inside CD No. I before Closing."},
    {"skill_key": "first_cd", "category": "FORMAT", "priority": 4, "rule_text": "Final Entry must have Synopsis 'Closing' stating: 'At the side noted time closing the diary at [PS] pending further investigation.' followed by IO signature block."},

    {"skill_key": "subsequent_cd", "category": "FORMAT", "priority": 1, "rule_text": "Same-day actions stay inside the SAME CD No., appending new rows before Closing and advancing Sl No. (II, III, IV ... XV) sorted by hours of entry. New-day investigation creates the NEXT CD No. (II, III ... XXV), keeps FIR No. and FIR Date identical, and resets Sl No. back to I."},
    {"skill_key": "subsequent_cd", "category": "PHRASING", "priority": 2, "rule_text": "For every new day's CD (CD No. II onwards), Entry Sl No. I must have Synopsis 'RI' (or 'RI+') with exact opening wording: 'In this Case CD No -[PREV_ROMAN] dtd-[PREV_DATE] duly submitted by me. By this time resume further investigation of this case.'"},
    {"skill_key": "subsequent_cd", "category": "PHRASING", "priority": 3, "rule_text": "When ingesting Sec. 94 BNSS bank/telecom notices, SP CDR/IMEI prayers, court petitions, or court orders (single or bulk), create one dedicated chronological Sl No. row per notice/action citing DR No., date, recipient bank/authority, email/mode, ATM IDs/accounts/mobile numbers, NCRP numbers, and end with 'Copy of the ... is attached herewith this CD.'"},
    {"skill_key": "subsequent_cd", "category": "CHECKPOINT", "priority": 4, "rule_text": "Update top header snapshots whenever custody status changes (P.C. / J.C. / Interim Bail / At Large) or new sections (e.g. 317(4) BNS) are added by Ld. Court order."},
    {"skill_key": "subsequent_cd", "category": "FORMAT", "priority": 5, "rule_text": "Close every day's diary with final Sl No. 'Closing' at the closing time at PS pending further investigation."},

    {"skill_key": "seizure_and_cd", "category": "LEGAL", "priority": 1, "rule_text": "Prepare Seizure List under Section 105 / 106 BNSS (or 102 CrPC) citing Case No., Date, Time, Place of Seizure, and full particulars of person from whom seized."},
    {"skill_key": "seizure_and_cd", "category": "FORMAT", "priority": 2, "rule_text": "Describe every seized item specifically: mobile phones with color, make, model, dual IMEI, connected SIM/mobile number, lock/password state; bank passbooks/cheque books/ATM cards with Bank name & A/C or Card No.; documents with ID numbers and PS Property Regd (PR) No."},
    {"skill_key": "seizure_and_cd", "category": "CHECKPOINT", "priority": 3, "rule_text": "Include independent seizure witnesses (Name, Father's Name, Address, Mobile) and videography/e-Sakshya reference where applicable."},
    {"skill_key": "seizure_and_cd", "category": "PHRASING", "priority": 4, "rule_text": "In the corresponding Case Diary entry, explicitly list the seized exhibits, PR No., packing/sealing details, witness names, and conclude with 'Copy of the Seizure List is attached herewith this CD.'"},

    {"skill_key": "statement_and_cd", "category": "FORMAT", "priority": 1, "rule_text": "Header format: 'Statement of [Rank/Name], [Father/Address/Details] recorded u/s 180 BNSS in C/W- [PS] Case No. [No./Year], dt. [Date] u/s [Sections].'"},
    {"skill_key": "statement_and_cd", "category": "CHECKPOINT", "priority": 2, "rule_text": "Preserve the witness/accused narrative cleanly (supporting English, Bengali, or Hindi script) without altering factual numbers, dates, or names."},
    {"skill_key": "statement_and_cd", "category": "FORMAT", "priority": 3, "rule_text": "Footer must include 'Recorded by me', Officer Name & Rank, 'Camp at [Location]', and 'Date: [DD.MM.YYYY]'."},
    {"skill_key": "statement_and_cd", "category": "PHRASING", "priority": 4, "rule_text": "In the corresponding CD entry, summarize key disclosures (accounts, associates, mobile numbers, modus operandi) and state 'Copy of the recorded statement u/s 180 BNSS is attached herewith this CD.'"},

    {"skill_key": "nil_progress_cd", "category": "CHECKPOINT", "priority": 1, "rule_text": "Even when no recovery, arrest, or new lead is found, maintain statutory continuity by recording exact steps taken, places visited, and persons contacted."},
    {"skill_key": "nil_progress_cd", "category": "PHRASING", "priority": 2, "rule_text": "For nil-result raids/searches: specify location raided, verification with local PS/witnesses, fact that suspect was found absent/absconding with nothing incriminating recovered, and source deployment."},
    {"skill_key": "nil_progress_cd", "category": "PHRASING", "priority": 3, "rule_text": "For pending replies (Bank KYC, CDR/IPDR, CFDEEL Forensic Lab): record reminder memos sent, Case Token/Memo references, and note awaiting report before closing pending further investigation."},

    {"skill_key": "chargesheet", "category": "FORMAT", "priority": 1, "rule_text": "Follow W.B.P Form No. 39 (Under Section 193 B.N.S.S) with all 17 numbered columns addressed to the Ld. CJM Court."},
    {"skill_key": "chargesheet", "category": "FORMAT", "priority": 2, "rule_text": "Column 11 must tabulate every seized property with SL No., Property Description, Estimated Value, PS Property Regd No., From whom/where seized, and Disposal."},
    {"skill_key": "chargesheet", "category": "FORMAT", "priority": 3, "rule_text": "Column 12 must profile each chargesheeted accused (A, B, C...) with full identity, present/permanent address, arrest date, court forward date, bail/custody status, and specific sections proved."},
    {"skill_key": "chargesheet", "category": "FORMAT", "priority": 4, "rule_text": "Column 14 must list all prosecution witnesses (Complainant, Private/Mule Witnesses, Seizure Witnesses, Bank/Telecom Nodal Documentary Witnesses, and I.O.s) with type of evidence."},
    {"skill_key": "chargesheet", "category": "FORMAT", "priority": 5, "rule_text": "Column 17 (Brief Facts) must organize: (1) FIR Gist, (2) Money Trail (Layer 1/2/3), (3) Witness & Digital Evidence Correlation, (4) Raids & Arrests, (5) Modus Operandi, (6) Accused-wise Evidence Matrix, and (7) Concluding Prayer reserving Supplementary Chargesheet u/s 193(9) BNSS."},
]


SEED_EXAMPLES: List[Dict] = [
    {
        "skill_key": "fir_analysis",
        "title": "I.I.F.-I Cyber Fraud FIR Pattern (Synthesized)",
        "source_filename": "seed_iif1_fir.pdf",
        "raw_input": (
            "District: Jhargram P D | P.S.: CYBER CRIME | Year: 2026 | FIR No.: 0009 | Date and Time of FIR: 19/05/2026 17:05 hrs\n"
            "Acts & Sections: IT Act 2008 Sec 66D; BNS 2023 Sec 318(4), 319(2), 61(2)\n"
            "GDE Entry No: 0021 dtd 19/05/2026 | PO: Cyber space | Complainant: Arindam Roy, S/o Late Subhash Roy, Vill-Samplepur, Jhargram, Mob: 9000011122\n"
            "Item 12 Contents: Written complaint received alleging cheating of Rs. 12,40,000/- on pretext of online trading between 01.03.2026 and 10.05.2026 from SBI A/C 30000001234. NCRP Ack No. 33205260099999.\n"
            "Item 13 Action Taken: Directed SI Anirban Sen to take up investigation. OC: Insp. T. K. Dawn."
        ),
        "ideal_output": json.dumps({
            "crime_number": "09/26",
            "fir_number": "0009/2026",
            "fir_date": "19/05/2026",
            "fir_time": "17:05 hrs",
            "police_station": "CYBER CRIME P.S",
            "district": "Jhargram P D",
            "gde_reference": "GDE No. 0021 dtd 19/05/2026",
            "offense_sections": ["318(4) BNS", "319(2) BNS", "61(2) BNS", "66D IT Act"],
            "complainant_name": "Arindam Roy",
            "complainant_father": "Late Subhash Roy",
            "complainant_phone": "9000011122",
            "place_of_occurrence": "Cyber space",
            "financial_artifacts": {
                "defrauded_amount": "Rs. 12,40,000/-",
                "ncrp_ack_no": "33205260099999",
                "victim_accounts": ["SBI A/C 30000001234"],
            },
            "io_name": "SI Anirban Sen",
            "oc_name": "Insp. T. K. Dawn",
        }, indent=2),
    },
    {
        "skill_key": "first_cd",
        "title": "PRB Form 43 - First Case Diary (Opening + Perusal + Gist + Same-Day Statement + Closing)",
        "source_filename": "seed_cd1_prb43.docx",
        "raw_input": "FIR No. 09/26 dtd 19.05.2026 u/s 318(4)/319(2)/61(2) BNS & 66D IT Act. PO: Cyber Space (South, 12 Km from PS), DO: 01.03.2026 to 10.05.2026, DR: 19.05.2026 at 17:00 hrs, RO: Insp. T. K. Rao, IO: SI Anirban Sen. Same day examined complainant at 18:10 hrs u/s 180 BNSS.",
        "ideal_output": json.dumps({
            "cd_number_roman": "I",
            "entries": [
                {
                    "sl_no": "I",
                    "time": "17:05 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Opening + Perusal of FIR + Gist of the Case",
                    "particulars": "This time opening the C.D. for the purpose of investigation.\nPerused the formal FIR and after perusal the particulars of the offence stand as below-\nP.O.- Cyber Space (South, 12 Km from PS)\nD.O. - 01.03.2026 to 10.05.2026\nD.R. - 19.05.2026 at 17:00 hrs\nR.O.- Insp. T. K. Rao\nI.O. – SI Anirban Sen\nAt the side noted time, after careful perusal of the FIR, the gist of the case stands as the complainant Arindam Roy (Mob: 9000011122) reported fraudulent debit of Rs. 12,40,000/- on the pretext of online stock trading (NCRP Ack No. 33205260099999).\nBased on the said written complaint, Cyber Crime PS has registered case No- 09/2026 dt- 19.05.2026 U/S- 318(4)/319(2)/61(2) BNS / 66D IT Act.",
                },
                {
                    "sl_no": "II",
                    "time": "18:10 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Recorded statement of Arindam Roy",
                    "particulars": "By this time examined the complainant Arindam Roy and recorded his statement u/s 180 BNSS. He corroborated the facts of the FIR and produced bank transaction statements. Copy of his recorded statement is attached herewith this CD.",
                },
                {
                    "sl_no": "III",
                    "time": "19:30 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Closing",
                    "particulars": "At the side noted time closing the diary at CYBER CRIME P.S pending further investigation.",
                },
            ],
        }, indent=2),
    },
    {
        "skill_key": "subsequent_cd",
        "title": "PRB Form 43 - New Day CD with RI, Multiple Sec. 94 BNSS Bank Notices & Closing",
        "source_filename": "seed_cd2_notices_prb43.docx",
        "raw_input": "Previous CD No: I dtd 19.08.2026. On 20.08.2026 at 19:42 hrs & 20:49 hrs issued emailed notices u/s 94 BNSS vide DR No. 935/26 and 948/26 to Bank Nodal Officers for ATM CCTV footage, EJ logs, and card KYC.",
        "ideal_output": json.dumps({
            "cd_number_roman": "II",
            "entries": [
                {
                    "sl_no": "I",
                    "time": "19:00 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "RI",
                    "particulars": "In this Case CD No -I dtd-19.08.2026 duly submitted by me. By this time resume further investigation of this case.",
                },
                {
                    "sl_no": "II",
                    "time": "19:42 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Issued notice u/s 94 BNSS to Sample Bank",
                    "particulars": "At the side noted time I issued a notice u/s 94 BNSS to the Nodal Officer / Authorised Officer, Sample Bank vide DR No. 935/26 dated 20.08.2026 via official email requesting production of ATM withdrawal transaction details, card particulars, KYC, EJ logs, and CCTV footage. Copy of the emailed notice is attached herewith this CD.",
                },
                {
                    "sl_no": "III",
                    "time": "23:30 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Closing",
                    "particulars": "At the side noted time closing the diary at CYBER CRIME P.S pending further investigation.",
                },
            ],
        }, indent=2),
    },
    {
        "skill_key": "seizure_and_cd",
        "title": "Seizure List u/s 105/106 BNSS & Matching Seizure CD",
        "source_filename": "seed_seizure_cd.docx",
        "raw_input": "Seized 1 Redmi phone (IMEI 868700000000101), 1 HDFC Passbook A/C 50100000009999, 1 Debit Card from accused at Patna on 15.07.2026 in presence of two witnesses. PR No. 34/26.",
        "ideal_output": json.dumps({
            "seizure_list_summary": "Seized 03 items u/s 105 BNSS vide PR Regd No. 34/26 in presence of independent witnesses with e-Sakshya videography.",
            "cd_entry_synopsis": "Conducted search & seized digital/documentary exhibits u/s 105 BNSS",
            "cd_entry_particulars": "By this time, conducted a lawful search at the residence of the accused in presence of independent seizure witnesses and seized (1) One Redmi smartphone bearing IMEI 868700000000101, (2) One HDFC Bank passbook A/C 50100000009999, and (3) One Debit Card, duly packed, sealed, and labelled under PS Property Regd No. 34/26. Copy of the Seizure List is attached herewith this CD.",
        }, indent=2),
    },
    {
        "skill_key": "statement_and_cd",
        "title": "Statement u/s 180 BNSS (English/Bengali) & Matching CD",
        "source_filename": "seed_stmt_180.pdf",
        "raw_input": "Recorded statement of witness Subhas Das u/s 180 BNSS regarding loss of his mobile phone and misuse of his PNB mule account.",
        "ideal_output": json.dumps({
            "statement_header": "Statement of Subhas Das, S/o Late Pran Krishna Das, recorded u/s 180 BNSS in C/W- Cyber Crime PS Case No. 09/26, dt. 19.05.2026 u/s 318(4)/319(2)/61(2) BNS & 66D IT Act.",
            "statement_footer": "Recorded by me\nSI Anirban Sen\nCamp at Cyber Crime P.S, Jhargram\nDate: 25.07.2026",
            "cd_entry_synopsis": "Recorded statement of witness u/s 180 BNSS",
            "cd_entry_particulars": "At the side noted time examined the witness Subhas Das and recorded his statement u/s 180 BNSS. He disclosed that his mobile was lost and bank account details were misused without his consent by the accused syndicate. Copy of the recorded statement u/s 180 BNSS is attached herewith this CD.",
        }, indent=2),
    },
    {
        "skill_key": "nil_progress_cd",
        "title": "Nil-Finding Raid & Pending Forensic Reply Continuity CD",
        "source_filename": "seed_nil_cd.docx",
        "raw_input": "Conducted raid to apprehend absconding accused at Durgapur; house found locked, nothing incriminating recovered. Also sent reminder to CFDEEL for lab report.",
        "ideal_output": json.dumps({
            "entries": [
                {
                    "sl_no": "I",
                    "time": "09:30 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "RI",
                    "particulars": "In this Case CD No -XIV dtd-25.07.2026 duly submitted by me. By this time resume further investigation of this case.",
                },
                {
                    "sl_no": "II",
                    "time": "14:15 hrs",
                    "place": "Durgapur / Camp",
                    "synopsis": "Conducted raid for absconding accused (Nil recovery)",
                    "particulars": "By this time conducted a raid at the suspected hideout of absconding accused with assistance of local PS. On arrival, the premises was found locked and local enquiry revealed the suspect had left days earlier. No incriminating article was found or seized at the spot. Local sources were engaged for fresh intelligence.",
                },
                {
                    "sl_no": "III",
                    "time": "17:00 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Issued reminder & awaiting CFDEEL/Bank replies",
                    "particulars": "At the side noted time checked pending requisitions u/s 94 BNSS and issued reminder to CFDEEL / bank nodal officers. Replies are still awaited.",
                },
                {
                    "sl_no": "IV",
                    "time": "18:00 hrs",
                    "place": "CYBER CRIME P.S",
                    "synopsis": "Closing",
                    "particulars": "At the side noted time closing the diary at CYBER CRIME P.S pending further investigation.",
                },
            ],
        }, indent=2),
    },
    {
        "skill_key": "chargesheet",
        "title": "W.B.P Form No. 39 Chargesheet u/s 193 BNSS Structure",
        "source_filename": "seed_chargesheet_wbp39.docx",
        "raw_input": "Compile complete W.B.P Form No. 39 Chargesheet against arrested accused persons with money trail, seized items, witness list, and accused-wise evidence.",
        "ideal_output": json.dumps({
            "court_name": "IN THE COURT OF Ld. CJM, Jhargram",
            "final_report_type": "Charge Sheeted",
            "col_17_sections": [
                "Brief fact of this case",
                "Money Trail & Beneficiary Account Analysis (Layer 1-3)",
                "Witness Examination & Digital Evidence Correlation",
                "Raids & Arrests",
                "Modus Operandi (Reconstructed from Evidence)",
                "Evidences against specific individual accused persons (Documentary, Material, PWs)",
                "Concluding Prayer & Reservation for Supplementary Chargesheet",
            ],
        }, indent=2),
    },
]


DEFAULT_SETTINGS = {
    "ollama_host": settings.OLLAMA_HOST,
    "ollama_model": settings.OLLAMA_MODEL,
    "ollama_vision_model": settings.OLLAMA_VISION_MODEL,
    "default_legal_code": settings.DEFAULT_LEGAL_CODE,
    "default_police_station": "CYBER CRIME P.S",
    "default_district": "JHARGRAM P D",
    "default_io_name": "SI Investigation Officer",
}


async def seed_initial_knowledge(db: AsyncSession) -> None:
    """Idempotently seed default settings, 7-skill rules, and anonymized exemplars."""
    dirty = False
    existing_keys = set((await db.execute(select(AppSetting.key))).scalars().all())
    for k, v in DEFAULT_SETTINGS.items():
        if k not in existing_keys:
            db.add(AppSetting(key=k, value=v))
            dirty = True

    rule_count = (await db.execute(select(LearnedRule.rule_id).limit(1))).first()
    if not rule_count:
        for r in SEED_RULES:
            db.add(LearnedRule(**r, is_active=True))
        dirty = True

    ex_count = (await db.execute(select(TrainingExample.example_id).limit(1))).first()
    if not ex_count:
        for ex in SEED_EXAMPLES:
            db.add(
                TrainingExample(
                    skill_key=ex["skill_key"],
                    title=ex["title"],
                    source_filename=ex["source_filename"],
                    raw_input=ex["raw_input"],
                    ideal_output=ex["ideal_output"],
                    extracted_patterns={"seeded": True},
                    is_active=True,
                    is_seed=True,
                )
            )
        dirty = True

    if dirty:
        await db.commit()

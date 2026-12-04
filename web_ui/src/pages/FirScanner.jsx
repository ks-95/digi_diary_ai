import React, { useState } from "react";
import { UploadCloud, Sparkles, CheckCircle2, FileText, AlertCircle, ArrowRight } from "lucide-react";
import { api } from "../api";
import AgentTraceBadge from "../components/AgentTraceBadge";

export default function FirScanner({ defaultSettings, user, onCaseCreated }) {
  const [file, setFile] = useState(null);
  const [rawText, setRawText] = useState("");
  const [scanning, setScanning] = useState(false);
  const [lodging, setLodging] = useState(false);
  const [error, setError] = useState("");
  const [trace, setTrace] = useState(null);
  const [keyPoints, setKeyPoints] = useState([]);
  const [autoDraftCd1, setAutoDraftCd1] = useState(true);

  const [form, setForm] = useState({
    crime_number: "",
    fir_number: "",
    fir_reg_no: "",
    fir_date: "",
    fir_time: "12:00 hrs",
    police_station: user?.station || defaultSettings?.default_police_station || "CYBER CRIME P.S",
    district: defaultSettings?.default_district || "JHARGRAM P D",
    legal_code: defaultSettings?.default_legal_code || "BNSS_2023",
    gde_reference: "",
    place_of_occurrence: "Cyber space",
    date_of_occurrence: "",
    date_of_report: "",
    reporting_officer: "",
    is_suo_moto: false,
    complainant_name: "",
    complainant_father: "",
    complainant_phone: "",
    complainant_address: "",
    offense_sections_str: "318(4) BNS, 319(2) BNS, 61(2) BNS, 66D IT Act",
    ncrp_ack_no: "",
    defrauded_amount: "",
    victim_accounts_str: "",
    suspect_mobiles_str: "",
    complaint_summary: "",
    io_name: user?.name || defaultSettings?.default_io_name || "SI Investigation Officer",
    oc_name: "",
  });

  const handleScan = async (e) => {
    e.preventDefault();
    if (!file && !rawText.trim()) {
      setError("Please upload an FIR PDF/Image/TXT or paste FIR text first.");
      return;
    }
    setError("");
    setScanning(true);
    try {
      const fd = new FormData();
      if (file) fd.append("file", file);
      if (rawText.trim()) fd.append("raw_text", rawText);

      const res = await api.scanFir(fd);
      const ex = res.extracted || {};
      const fin = ex.financial_artifacts || {};
      const fp = ex.fir_particulars || {};
      setTrace(res.agent_trace);
      setKeyPoints(ex.key_points || []);
      setForm((prev) => ({
        ...prev,
        crime_number: ex.crime_number || prev.crime_number,
        fir_number: ex.fir_number || prev.fir_number,
        fir_reg_no: ex.fir_reg_no || "",
        fir_date: ex.fir_date || prev.fir_date,
        fir_time: ex.fir_time || prev.fir_time,
        police_station: ex.police_station || prev.police_station,
        district: ex.district || prev.district,
        legal_code: ex.legal_code || prev.legal_code,
        gde_reference: ex.gde_reference || "",
        place_of_occurrence: ex.place_of_occurrence || prev.place_of_occurrence,
        date_of_occurrence: fp.date_of_occurrence || prev.date_of_occurrence,
        date_of_report: fp.date_of_report || prev.date_of_report,
        reporting_officer: fp.reporting_officer || ex.oc_name || prev.reporting_officer,
        is_suo_moto: Boolean(fp.is_suo_moto),
        complainant_name: ex.complainant_name || "",
        complainant_father: ex.complainant_father || ex.complainant_father_name || "",
        complainant_phone: ex.complainant_phone || "",
        complainant_address: ex.complainant_address || "",
        offense_sections_str: (ex.offense_sections || []).join(", ") || prev.offense_sections_str,
        ncrp_ack_no: fin.ncrp_ack_no || "",
        defrauded_amount: fin.defrauded_amount || "",
        victim_accounts_str: (fin.victim_accounts || []).join(", "),
        suspect_mobiles_str: (fin.suspect_mobiles || []).join(", "),
        complaint_summary: ex.complaint_summary || ex.fir_gist || "",
        io_name: ex.io_name || prev.io_name,
        oc_name: ex.oc_name || "",
      }));
    } catch (err) {
      setError(err.message);
    } finally {
      setScanning(false);
    }
  };

  const handleLodge = async (e) => {
    e.preventDefault();
    if (!form.crime_number.trim() || !form.fir_number.trim() || !form.complainant_name.trim()) {
      setError("Crime Number, FIR Number, and Complainant Name are required.");
      return;
    }
    setError("");
    setLodging(true);
    try {
      const res = await api.createCase({
        crime_number: form.crime_number.trim(),
        fir_number: form.fir_number.trim(),
        fir_reg_no: form.fir_reg_no || null,
        fir_date: form.fir_date || null,
        fir_time: form.fir_time || null,
        police_station: form.police_station,
        district: form.district,
        legal_code: form.legal_code,
        gde_reference: form.gde_reference || null,
        place_of_occurrence: form.place_of_occurrence || null,
        complainant_name: form.complainant_name.trim(),
        complainant_father: form.complainant_father || null,
        complainant_phone: form.complainant_phone || null,
        complainant_address: form.complainant_address || null,
        offense_sections: form.offense_sections_str.split(",").map((s) => s.trim()).filter(Boolean),
        accused_profiles: [{ name: "Unknown miscreants", status: "AT_LARGE", sections: [] }],
        financial_artifacts: {
          ncrp_ack_no: form.ncrp_ack_no || null,
          defrauded_amount: form.defrauded_amount || null,
          victim_accounts: form.victim_accounts_str.split(",").map((s) => s.trim()).filter(Boolean),
          suspect_mobiles: form.suspect_mobiles_str.split(",").map((s) => s.trim()).filter(Boolean),
          beneficiary_accounts: [],
          suspect_imeis: [],
        },
        complaint_summary: form.complaint_summary,
        io_name: form.io_name,
        oc_name: form.reporting_officer || form.oc_name || null,
        fir_particulars: {
          date_of_occurrence: form.date_of_occurrence || null,
          date_of_report: form.date_of_report || null,
          reporting_officer: form.reporting_officer || form.oc_name || null,
          is_suo_moto: form.is_suo_moto,
        },
        auto_draft_first_cd: autoDraftCd1,
      });
      onCaseCreated(res.case.case_id);
    } catch (err) {
      setError(err.message);
    } finally {
      setLodging(false);
    }
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Skill #1 & #2 — FIR Intake & Auto-Draft CD No. I</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Upload an FIR PDF (I.I.F.-I or scanned complaint) or paste text. The Agent extracts key investigation points and drafts the First Case Diary.
        </p>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleScan} className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-sm space-y-4">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 hover:border-blue-500 rounded-2xl p-6 cursor-pointer bg-slate-50/70 hover:bg-blue-50/30 transition">
            <UploadCloud className="w-9 h-9 text-blue-600 mb-2" />
            <span className="text-sm font-semibold text-slate-800">
              {file ? file.name : "Drop or Click to Upload FIR (PDF / Image / TXT / DOCX)"}
            </span>
            <span className="text-xs text-slate-500 mt-1">Supports NCRB I.I.F.-I PDFs & scanned FIRs</span>
            <input type="file" accept=".pdf,.png,.jpg,.jpeg,.txt,.docx" className="hidden" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </label>
          <div className="flex flex-col">
            <label className="text-xs font-semibold text-slate-600 mb-1.5">Or Paste FIR Text Directly</label>
            <textarea rows={5} value={rawText} onChange={(e) => setRawText(e.target.value)} placeholder="Paste I.I.F.-I text or written complaint here..." className="w-full flex-1 rounded-xl border border-slate-200 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/30" />
          </div>
        </div>
        <div className="flex items-center justify-between pt-1">
          <span className="text-xs text-slate-500">Agent recalls learned FIR extraction rules before parsing.</span>
          <button type="submit" disabled={scanning} className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 shadow-sm transition disabled:opacity-60">
            <Sparkles className="w-4 h-4" />
            {scanning ? "Extracting FIR Key Points..." : "Analyze FIR with Agent"}
          </button>
        </div>
      </form>

      {trace && <AgentTraceBadge trace={trace} />}

      {keyPoints.length > 0 && (
        <div className="bg-blue-50/70 border border-blue-200 rounded-2xl p-4">
          <div className="text-xs font-bold uppercase tracking-wider text-blue-800 mb-2">Key Points Noted by Agent</div>
          <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs text-blue-950">
            {keyPoints.map((kp, i) => (
              <li key={i} className="flex items-start gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-blue-600 shrink-0 mt-0.5" />
                <span>{kp}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <form onSubmit={handleLodge} className="bg-white rounded-2xl border border-slate-200/80 p-6 shadow-sm space-y-5">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2">
            <FileText className="w-5 h-5 text-blue-600" />
            <h2 className="text-base font-semibold text-slate-900">Verify Extracted FIR Record & Lodge Case</h2>
          </div>
          <select value={form.legal_code} onChange={(e) => setForm({ ...form, legal_code: e.target.value })} className="text-xs font-semibold px-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50">
            <option value="BNSS_2023">BNSS 2023 / BNS</option>
            <option value="CRPC_1973">CrPC 1973 / IPC</option>
          </select>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Unique Crime / Case ID *</label>
            <input required value={form.crime_number} onChange={(e) => setForm({ ...form, crime_number: e.target.value })} placeholder="e.g. CYBER/09/2026" className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">FIR No. *</label>
            <input required value={form.fir_number} onChange={(e) => setForm({ ...form, fir_number: e.target.value })} placeholder="e.g. 09/26" className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">FIR Date & Time</label>
            <div className="flex gap-2">
              <input value={form.fir_date} onChange={(e) => setForm({ ...form, fir_date: e.target.value })} placeholder="DD/MM/YYYY" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
              <input value={form.fir_time} onChange={(e) => setForm({ ...form, fir_time: e.target.value })} placeholder="17:05 hrs" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Police Station</label>
            <input value={form.police_station} onChange={(e) => setForm({ ...form, police_station: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">District</label>
            <input value={form.district} onChange={(e) => setForm({ ...form, district: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">GDE Reference</label>
            <input value={form.gde_reference} onChange={(e) => setForm({ ...form, gde_reference: e.target.value })} placeholder="GDE No. 0021" className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">P.O. (Place of Occurrence)</label>
            <input value={form.place_of_occurrence} onChange={(e) => setForm({ ...form, place_of_occurrence: e.target.value })} placeholder="Cyber Space / Spot" className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">D.O. (Date/Period of Occurrence)</label>
            <input value={form.date_of_occurrence} onChange={(e) => setForm({ ...form, date_of_occurrence: e.target.value })} placeholder="01.01.2026 to 19.08.2026" className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">D.R. & R.O. (Report Date & Recording Officer)</label>
            <div className="flex gap-2">
              <input value={form.date_of_report} onChange={(e) => setForm({ ...form, date_of_report: e.target.value })} placeholder="19.08.2026 at 10:40 hrs" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
              <input value={form.reporting_officer} onChange={(e) => setForm({ ...form, reporting_officer: e.target.value })} placeholder="R.O. / O.C. Name" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Complainant Name *</label>
            <input required value={form.complainant_name} onChange={(e) => setForm({ ...form, complainant_name: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Complainant Father's Name</label>
            <input value={form.complainant_father} onChange={(e) => setForm({ ...form, complainant_father: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Complainant Phone</label>
            <input value={form.complainant_phone} onChange={(e) => setForm({ ...form, complainant_phone: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Sections of Law (comma separated)</label>
            <input value={form.offense_sections_str} onChange={(e) => setForm({ ...form, offense_sections_str: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Investigating Officer (I.O.)</label>
            <input value={form.io_name} onChange={(e) => setForm({ ...form, io_name: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">NCRP Ack No. / Defrauded Amount</label>
            <div className="flex gap-2">
              <input value={form.ncrp_ack_no} onChange={(e) => setForm({ ...form, ncrp_ack_no: e.target.value })} placeholder="NCRP Ack No." className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
              <input value={form.defrauded_amount} onChange={(e) => setForm({ ...form, defrauded_amount: e.target.value })} placeholder="Rs. amount" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Victim Accounts / Suspect Mobiles</label>
            <div className="flex gap-2">
              <input value={form.victim_accounts_str} onChange={(e) => setForm({ ...form, victim_accounts_str: e.target.value })} placeholder="A/C numbers" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
              <input value={form.suspect_mobiles_str} onChange={(e) => setForm({ ...form, suspect_mobiles_str: e.target.value })} placeholder="Suspect mobiles" className="w-1/2 px-3 py-2 text-sm rounded-xl border border-slate-200" />
            </div>
          </div>
        </div>

        <div>
          <label className="block text-xs font-semibold text-slate-600 mb-1">FIR Contents / Gist (Item 12)</label>
          <textarea rows={4} value={form.complaint_summary} onChange={(e) => setForm({ ...form, complaint_summary: e.target.value })} placeholder="Brief factual contents of the FIR..." className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-2 border-t border-slate-100">
          <label className="inline-flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
            <input type="checkbox" checked={form.is_suo_moto} onChange={(e) => setForm({ ...form, is_suo_moto: e.target.checked })} className="rounded border-slate-300 text-indigo-600" />
            <span><strong>Suo-Moto FIR</strong> (lodged by Police Officer)</span>
          </label>
          <label className="inline-flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
            <input type="checkbox" checked={autoDraftCd1} onChange={(e) => setAutoDraftCd1(e.target.checked)} className="rounded border-slate-300 text-blue-600" />
            <span>Automatically draft <strong>Case Diary No. I (PRB Form 43)</strong> upon lodging</span>
          </label>
          <button type="submit" disabled={lodging} className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 shadow-sm transition disabled:opacity-60">
            <span>{lodging ? "Lodging Case..." : "Lodge Case & Auto-Draft CD No. I"}</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </form>
    </div>
  );
}

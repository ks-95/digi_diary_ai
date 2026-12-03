import React, { useState, useEffect } from "react";
import { FileCheck2, Sparkles, Download, Save, CheckCircle2, AlertCircle, Edit3 } from "lucide-react";
import { authDownloadUrl } from "../api";
import AgentTraceBadge from "./AgentTraceBadge";

export default function ChargesheetView({
  caseObj,
  readiness,
  chargesheet,
  trace,
  compiling,
  onCompile,
  onSave,
}) {
  const [cs, setCs] = useState(chargesheet || caseObj?.compiled_chargesheet || null);
  const [editingFacts, setEditingFacts] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setCs(chargesheet || caseObj?.compiled_chargesheet || null);
  }, [chargesheet, caseObj?.compiled_chargesheet]);

  const handleSave = async () => {
    if (!cs) return;
    setSaving(true);
    try {
      await onSave(cs);
      setEditingFacts(false);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <FileCheck2 className="w-5 h-5 text-emerald-600" />
              <h2 className="text-base font-semibold text-slate-900">
                W.B.P Form No. 39 — Final Report / Chargesheet Readiness
              </h2>
              <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800">
                {readiness?.readiness_pct ?? 0}%
              </span>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {(readiness?.checks || []).map((chk, i) => (
                <span
                  key={i}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium ${
                    chk.ok
                      ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                      : "bg-amber-50 text-amber-800 border border-amber-200"
                  }`}
                >
                  {chk.ok ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" /> : <AlertCircle className="w-3.5 h-3.5 text-amber-600" />}
                  {chk.label}
                </span>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              onClick={onCompile}
              disabled={compiling}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 shadow-sm transition disabled:opacity-60"
            >
              <Sparkles className="w-4 h-4" />
              {compiling ? "Compiling WBP Form 39..." : cs ? "Re-Compile with Agent" : "Compile Chargesheet with Agent"}
            </button>

            {cs && (
              <a
                href={authDownloadUrl(`/api/cases/${caseObj.case_id}/chargesheet/export`)}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-slate-900 text-white text-sm font-semibold hover:bg-slate-800 transition"
              >
                <Download className="w-4 h-4" />
                Download WBP-39 .docx
              </a>
            )}
          </div>
        </div>
      </div>

      {trace && <AgentTraceBadge trace={trace} />}

      {!cs ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-10 text-center">
          <FileCheck2 className="w-10 h-10 text-slate-300 mx-auto mb-2" />
          <p className="text-sm font-medium text-slate-700">No compiled Chargesheet yet</p>
          <p className="text-xs text-slate-500 mt-1">
            Click <strong>Compile Chargesheet with Agent</strong> above to synthesize FIR, Case Diaries, Seizure Lists, Statements, and Accused Profiles into W.B.P Form No. 39.
          </p>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-slate-300 legal-sheet p-6 font-serif text-slate-900 space-y-5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-300 pb-3 font-sans">
            <div className="text-xs text-slate-500">Preview & Editor — W.B.P Form No. 39 (Columns 1–17)</div>
            <div className="flex gap-2">
              {editingFacts ? (
                <button onClick={handleSave} disabled={saving} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-semibold">
                  <Save className="w-3.5 h-3.5" />
                  {saving ? "Saving..." : "Save Chargesheet Edits"}
                </button>
              ) : (
                <button onClick={() => setEditingFacts(true)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-50">
                  <Edit3 className="w-3.5 h-3.5" />
                  Edit Summary & Prayer
                </button>
              )}
            </div>
          </div>

          <div className="text-center space-y-1">
            <div className="text-sm font-bold uppercase">W.B.P Form No. 39 &nbsp; CHARGE SHEET / FINAL REPORT</div>
            <div className="font-semibold">{caseObj.legal_code === "CRPC_1973" ? "(Under section 173 Cr.P.C)" : "(Under section 193 B.N.S.S)"}</div>
            <div className="font-bold uppercase">{cs.court_name}</div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 border border-slate-300 p-3 rounded-lg bg-slate-50/40 leading-relaxed">
            <div><strong>1. Dist / P.S. / FIR:</strong> {cs.district} · {cs.police_station} · FIR {cs.fir_no} (dt. {cs.fir_date})</div>
            <div><strong>2 & 3. Chargesheet No. & Date:</strong> {cs.chargesheet_no} · {cs.chargesheet_date}</div>
            <div><strong>4. Acts & Sections:</strong> {(cs.acts_and_sections || []).map((a) => `${a.act}: ${a.sections}`).join(" | ")}</div>
            <div><strong>5–7. Final Report Type:</strong> {cs.final_report_type} ({cs.supplementary_or_original})</div>
            <div><strong>8. I.O.(s):</strong> {cs.io_names}</div>
            <div><strong>9–10. Complainant & Notice Date:</strong> {cs.complainant_name} · Informed on {cs.complainant_informed_date}</div>
          </div>

          <div>
            <div className="font-bold mb-1.5">11. Detail of properties/Articles/Document recovered/Seized:</div>
            <div className="overflow-x-auto border border-slate-300 rounded-lg">
              <table className="w-full text-left border-collapse">
                <thead className="bg-slate-100 border-b border-slate-300">
                  <tr>
                    <th className="p-2 border-r border-slate-300">SL</th>
                    <th className="p-2 border-r border-slate-300">Property Description</th>
                    <th className="p-2 border-r border-slate-300">Est. Value</th>
                    <th className="p-2 border-r border-slate-300">PR Regd No.</th>
                    <th className="p-2 border-r border-slate-300">Seized From / Place</th>
                    <th className="p-2">Disposal</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {(cs.seized_properties || []).length === 0 ? (
                    <tr><td colSpan={6} className="p-2.5 text-center text-slate-500">NIL / No physical seizure recorded</td></tr>
                  ) : (
                    cs.seized_properties.map((p, i) => (
                      <tr key={i}>
                        <td className="p-2 border-r border-slate-200">{p.sl_no}</td>
                        <td className="p-2 border-r border-slate-200">{p.description}</td>
                        <td className="p-2 border-r border-slate-200">{p.estimated_value}</td>
                        <td className="p-2 border-r border-slate-200">{p.ps_property_regd_no}</td>
                        <td className="p-2 border-r border-slate-200">{p.seized_from}</td>
                        <td className="p-2">{p.disposal}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <div className="font-bold mb-1.5">12. Particulars of accused persons charge sheeted ({cs.num_accused_chargesheeted}):</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {(cs.accused_chargesheeted || []).length === 0 ? (
                <div className="p-3 border border-slate-200 rounded-lg text-slate-500">No arrested/chargesheeted accused yet.</div>
              ) : (
                cs.accused_chargesheeted.map((acc, idx) => (
                  <div key={idx} className="p-3 border border-slate-300 rounded-lg bg-slate-50/40 space-y-1">
                    <div className="font-bold">({String.fromCharCode(65 + idx)}) {acc.name}</div>
                    <div>Father/Husband: {acc.father_name || "—"} · Age: {acc.age || "—"}</div>
                    <div>Address: {acc.address || "—"}</div>
                    <div>Status: <strong>{acc.status}</strong> · Sections: {(acc.sections || []).join(", ")}</div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div>
            <div className="font-bold mb-1.5">14. Particulars of witnesses to be examined ({(cs.witnesses || []).length}):</div>
            <div className="overflow-x-auto border border-slate-300 rounded-lg">
              <table className="w-full text-left border-collapse">
                <thead className="bg-slate-100 border-b border-slate-300">
                  <tr>
                    <th className="p-2 border-r border-slate-300">SL</th>
                    <th className="p-2 border-r border-slate-300">Name & Father's Name</th>
                    <th className="p-2 border-r border-slate-300">Address / Phone</th>
                    <th className="p-2">Type of Evidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {(cs.witnesses || []).map((w, i) => (
                    <tr key={i}>
                      <td className="p-2 border-r border-slate-200">{w.sl_no}</td>
                      <td className="p-2 border-r border-slate-200 font-semibold">{w.name} {w.father_name ? `(S/O ${w.father_name})` : ""}</td>
                      <td className="p-2 border-r border-slate-200">{[w.address, w.phone].filter(Boolean).join(" · ") || "—"}</td>
                      <td className="p-2">{w.evidence_type}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="space-y-3 border-t border-slate-300 pt-4">
            <div className="font-bold text-sm">17. Brief fact of this case:</div>
            {editingFacts ? (
              <textarea rows={5} value={cs.brief_facts || ""} onChange={(e) => setCs({ ...cs, brief_facts: e.target.value })} className="w-full font-sans border border-blue-300 rounded-lg p-2.5 text-xs" />
            ) : (
              <p className="leading-relaxed whitespace-pre-wrap">{cs.brief_facts}</p>
            )}
            <div>
              <div className="font-bold">Concluding Prayer:</div>
              {editingFacts ? (
                <textarea rows={4} value={cs.concluding_prayer || ""} onChange={(e) => setCs({ ...cs, concluding_prayer: e.target.value })} className="w-full font-sans border border-blue-300 rounded-lg p-2.5 text-xs mt-1" />
              ) : (
                <p className="leading-relaxed mt-1">{cs.concluding_prayer}</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

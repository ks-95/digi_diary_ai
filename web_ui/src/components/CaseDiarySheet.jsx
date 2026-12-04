import React, { useState, useEffect } from "react";
import {
  Download,
  Lock,
  Unlock,
  Edit3,
  Save,
  BrainCircuit,
  ShieldCheck,
  Check,
  Plus,
  Trash2,
} from "lucide-react";

const toRoman = (num) => {
  const map = [
    [100, "C"], [90, "XC"], [50, "L"], [40, "XL"],
    [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"],
  ];
  let n = Math.max(1, num);
  let out = "";
  for (const [val, sym] of map) {
    while (n >= val) {
      out += sym;
      n -= val;
    }
  }
  return out;
};
import { authDownloadUrl } from "../api";
import AgentTraceBadge from "./AgentTraceBadge";

export default function CaseDiarySheet({
  caseObj,
  diary,
  onSaveEdits,
  onToggleLock,
  onTrainFromCd,
}) {
  const [editing, setEditing] = useState(false);
  const [entries, setEntries] = useState(diary?.entries || []);
  const [saving, setSaving] = useState(false);
  const [trainedDone, setTrainedDone] = useState(diary?.is_trained || false);

  useEffect(() => {
    setEntries(diary?.entries || []);
    setEditing(false);
    setTrainedDone(diary?.is_trained || false);
  }, [diary?.diary_id]);

  if (!diary) return null;

  const isCrpc = caseObj?.legal_code === "CRPC_1973";
  const bannerLaw = isCrpc ? "UNDER SECTION 172 Cr.P.C" : "UNDER SECTION 192 B.N.S.S";

  const handleEntryChange = (idx, field, val) => {
    setEntries((prev) =>
      prev.map((row, i) => (i === idx ? { ...row, [field]: val } : row))
    );
  };

  const renumberEntries = (list) =>
    list.map((row, i) => ({ ...row, sl_no: toRoman(i + 1) }));

  const handleAddMiddleRow = () => {
    setEntries((prev) => {
      const closeIdx = prev.findIndex(
        (r) => (r.synopsis || "").trim().toLowerCase() === "closing"
      );
      const newRow = {
        sl_no: "II",
        time: "14:00 hrs",
        place: diary.place_of_entry || caseObj?.police_station || "",
        synopsis: "Investigation entry",
        particulars: "By this time ",
      };
      const updated =
        closeIdx >= 0
          ? [...prev.slice(0, closeIdx), newRow, ...prev.slice(closeIdx)]
          : [...prev, newRow];
      return renumberEntries(updated);
    });
  };

  const handleDeleteRow = (idx) => {
    setEntries((prev) => renumberEntries(prev.filter((_, i) => i !== idx)));
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const normalized = renumberEntries(entries);
      const summary = normalized
        .filter((e) => !["ri", "ri+", "closing"].includes((e.synopsis || "").toLowerCase()))
        .map((e) => e.particulars)
        .join(" ")
        .slice(0, 1500);
      await onSaveEdits(diary.diary_id, {
        entries: normalized,
        investigation_summary: summary || diary.investigation_summary,
      });
      setEditing(false);
    } finally {
      setSaving(false);
    }
  };

  const handleTrain = async () => {
    await onTrainFromCd(diary);
    setTrainedDone(true);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 bg-white rounded-2xl border border-slate-200 px-4 py-3 shadow-sm">
        <div className="flex items-center gap-2 text-xs">
          <span className="px-2.5 py-1 rounded-lg bg-navy-900 text-white font-bold">
            CD No. {diary.cd_number_roman}
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-medium">
            {(diary.cd_type || "SUBSEQUENT_CD").replaceAll("_", " ")}
          </span>
          <span className="inline-flex items-center gap-1 text-emerald-700 font-mono text-[11px]">
            <ShieldCheck className="w-3.5 h-3.5" />
            {diary.entry_hash?.slice(0, 12)}...
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleTrain}
            disabled={trainedDone}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition ${
              trainedDone
                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                : "bg-indigo-50 text-indigo-700 border border-indigo-200 hover:bg-indigo-100"
            }`}
          >
            {trainedDone ? <Check className="w-3.5 h-3.5" /> : <BrainCircuit className="w-3.5 h-3.5" />}
            {trainedDone ? "Added to Agent Training" : "Approve & Train Agent"}
          </button>

          {!diary.is_locked && (
            editing ? (
              <>
                <button
                  onClick={handleAddMiddleRow}
                  type="button"
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-slate-100 text-slate-800 text-xs font-semibold hover:bg-slate-200"
                >
                  <Plus className="w-3.5 h-3.5" />
                  Add Row
                </button>
                <button
                  onClick={handleSave}
                  disabled={saving}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700"
                >
                  <Save className="w-3.5 h-3.5" />
                  {saving ? "Saving..." : "Save Edits"}
                </button>
              </>
            ) : (
              <button
                onClick={() => setEditing(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-slate-700 text-xs font-semibold hover:bg-slate-50"
              >
                <Edit3 className="w-3.5 h-3.5" />
                Edit Rows
              </button>
            )
          )}

          <button
            onClick={() => onToggleLock(diary.diary_id, !diary.is_locked)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-slate-700 text-xs font-semibold hover:bg-slate-50"
          >
            {diary.is_locked ? <Unlock className="w-3.5 h-3.5" /> : <Lock className="w-3.5 h-3.5" />}
            {diary.is_locked ? "Unlock" : "Lock CD"}
          </button>

          <a
            href={authDownloadUrl(`/api/cases/${caseObj.case_id}/diaries/${diary.diary_id}/export`)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800"
          >
            <Download className="w-3.5 h-3.5" />
            Export .docx
          </a>
        </div>
      </div>

      <AgentTraceBadge trace={diary.agent_trace} />

      <div className="bg-white rounded-xl border border-slate-300 legal-sheet overflow-hidden font-serif text-slate-900">
        <div className="border-b border-slate-800 bg-slate-50/70 px-4 py-3 text-center">
          <div className="text-sm font-bold tracking-wide uppercase">
            CASE DIARY {bannerLaw}
          </div>
          <div className="text-xs font-semibold text-slate-700">
            (PRB Form No. 43 – Vide Rule 239)
          </div>
        </div>

        <div className="grid grid-cols-2 border-b border-slate-800 text-xs">
          <div className="px-3.5 py-2 border-r border-slate-800 font-bold">
            {caseObj.police_station}
          </div>
          <div className="px-3.5 py-2 font-bold">
            DISTRICT: {caseObj.district}
          </div>
        </div>
        <div className="grid grid-cols-12 border-b border-slate-800 text-xs">
          <div className="col-span-4 px-3.5 py-2 border-r border-slate-800 font-semibold">
            FIR No. {caseObj.fir_number}
          </div>
          <div className="col-span-3 px-3.5 py-2 border-r border-slate-800 font-semibold">
            Date: {caseObj.fir_date || "—"}
          </div>
          <div className="col-span-5 px-3.5 py-2 font-semibold">
            Section: {(diary.sections_snapshot || caseObj.offense_sections || []).join(" / ")}
          </div>
        </div>
        <div className="px-3.5 py-2 border-b border-slate-800 text-xs font-semibold">
          Name of the complainant: {caseObj.complainant_name}
        </div>
        <div className="grid grid-cols-2 border-b border-slate-800 text-xs">
          <div className="px-3.5 py-2 border-r border-slate-800 font-bold text-sm">
            CD No: {diary.cd_number_roman}
          </div>
          <div className="px-3.5 py-2 font-bold text-sm">
            Date: {diary.entry_date}
          </div>
        </div>
        <div className="grid grid-cols-3 border-b border-slate-800 text-[11px] bg-slate-50/40">
          <div className="px-3.5 py-2 border-r border-slate-800">
            <div className="font-bold text-slate-700">Arrested and sent up</div>
            <div className="mt-0.5">{diary.arrested_accused || "NIL"}</div>
          </div>
          <div className="px-3.5 py-2 border-r border-slate-800">
            <div className="font-bold text-slate-700">Released on bail</div>
            <div className="mt-0.5">{diary.bailed_accused || "NIL"}</div>
          </div>
          <div className="px-3.5 py-2">
            <div className="font-bold text-slate-700">At Large</div>
            <div className="mt-0.5">{diary.at_large_accused || "NIL"}</div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-800 bg-slate-100/80 font-bold">
                <th className="px-3 py-2 border-r border-slate-800 w-28">Sl No. & hours</th>
                <th className="px-3 py-2 border-r border-slate-800 w-36">Place of entry</th>
                <th className="px-3 py-2 border-r border-slate-800 w-44">Synopsis</th>
                <th className="px-3 py-2">PARTICULARS OF ENQUIRY</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {entries.map((row, idx) => (
                <tr key={idx} className="align-top">
                  <td className="px-3 py-2.5 border-r border-slate-800 font-semibold">
                    <div className="flex items-center justify-between gap-1">
                      <span>{row.sl_no}</span>
                      {editing && idx > 0 && (row.synopsis || "").trim().toLowerCase() !== "closing" && (
                        <button
                          type="button"
                          onClick={() => handleDeleteRow(idx)}
                          title="Remove row"
                          className="text-red-500 hover:text-red-700"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                    {editing ? (
                      <input
                        value={row.time}
                        onChange={(e) => handleEntryChange(idx, "time", e.target.value)}
                        className="mt-1 w-full font-sans text-xs border border-blue-300 rounded px-1.5 py-0.5"
                      />
                    ) : (
                      <div className="text-[11px] text-slate-600">{row.time}</div>
                    )}
                  </td>
                  <td className="px-3 py-2.5 border-r border-slate-800">
                    {editing ? (
                      <input
                        value={row.place}
                        onChange={(e) => handleEntryChange(idx, "place", e.target.value)}
                        className="w-full font-sans text-xs border border-blue-300 rounded px-1.5 py-0.5"
                      />
                    ) : (
                      row.place
                    )}
                  </td>
                  <td className="px-3 py-2.5 border-r border-slate-800 font-semibold">
                    {editing ? (
                      <textarea
                        rows={2}
                        value={row.synopsis}
                        onChange={(e) => handleEntryChange(idx, "synopsis", e.target.value)}
                        className="w-full font-sans text-xs border border-blue-300 rounded px-1.5 py-1"
                      />
                    ) : (
                      row.synopsis
                    )}
                  </td>
                  <td className="px-3 py-2.5 leading-relaxed whitespace-pre-wrap">
                    {editing ? (
                      <textarea
                        rows={4}
                        value={row.particulars}
                        onChange={(e) => handleEntryChange(idx, "particulars", e.target.value)}
                        className="w-full font-sans text-xs border border-blue-300 rounded px-2 py-1"
                      />
                    ) : (
                      row.particulars
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="border-t border-slate-800 px-5 py-4 flex flex-col sm:flex-row sm:items-end justify-between gap-4 bg-slate-50/40 text-xs">
          <div>
            {diary.attachments?.length > 0 && (
              <div>
                <span className="font-bold">Attachments: </span>
                <span>{diary.attachments.join(" | ")}</span>
              </div>
            )}
          </div>
          <div className="text-right font-semibold">
            <div>Submitted</div>
            <div className="mt-3 text-slate-400">..................................</div>
            <div>(Signature of the I.O.)</div>
            <div className="font-bold mt-0.5">{caseObj.io_name}</div>
            <div>{caseObj.police_station}, {caseObj.district}</div>
          </div>
        </div>
      </div>
    </div>
  );
}

import React, { useEffect, useState } from "react";
import {
  ArrowLeft,
  BookOpen,
  Download,
  FileCheck2,
  Mic,
  PackageCheck,
  Plus,
  ShieldAlert,
  Sparkles,
  UserPlus,
  FilePlus2,
  PauseCircle,
  UploadCloud,
} from "lucide-react";
import { api, authDownloadUrl } from "../api";
import CaseDiarySheet from "../components/CaseDiarySheet";
import ChargesheetView from "../components/ChargesheetView";
import AgentTraceBadge from "../components/AgentTraceBadge";

export default function CaseWorkspace({ caseId, onBack, onGlobalRefresh }) {
  const [caseObj, setCaseObj] = useState(null);
  const [diaries, setDiaries] = useState([]);
  const [seizures, setSeizures] = useState([]);
  const [statements, setStatements] = useState([]);
  const [readiness, setReadiness] = useState(null);
  const [activeTab, setActiveTab] = useState("diaries");
  const [selectedDiaryId, setSelectedDiaryId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [bannerMsg, setBannerMsg] = useState("");

  const [showNextCdModal, setShowNextCdModal] = useState(false);
  const [nextCdNotes, setNextCdNotes] = useState("");
  const [nextCdFile, setNextCdFile] = useState(null);
  const [nextCdDate, setNextCdDate] = useState("");
  const [draftingCd, setDraftingCd] = useState(false);

  const [showNilModal, setShowNilModal] = useState(false);
  const [nilScenario, setNilScenario] = useState("AWAITING_REPORTS");
  const [nilDetails, setNilDetails] = useState("");

  const [newSection, setNewSection] = useState("");
  const [newAccused, setNewAccused] = useState({ name: "", father_name: "", age: "", address: "", status: "ARRESTED_PC" });

  const [szForm, setSzForm] = useState({
    place_of_seizure: "",
    seized_from_name: "",
    pr_reg_no: "",
    videography_ref: "",
    also_draft_cd: true,
    items: [{ sl_no: 1, description: "", imei_or_id: "", estimated_value: "NA" }],
    witnesses: [{ name: "", address: "" }],
  });
  const [savingSz, setSavingSz] = useState(false);
  const [szTrace, setSzTrace] = useState(null);

  const [stForm, setStForm] = useState({
    person_name: "",
    person_role: "WITNESS",
    father_name: "",
    language: "en",
    camp_location: "",
    raw_notes: "",
    also_draft_cd: true,
  });
  const [savingSt, setSavingSt] = useState(false);
  const [stTrace, setStTrace] = useState(null);

  const [compilingCs, setCompilingCs] = useState(false);
  const [csTrace, setCsTrace] = useState(null);

  const loadWorkspace = async (keepSelected = true) => {
    setLoading(true);
    try {
      const [c, dList, szList, stList, rdy] = await Promise.all([
        api.getCase(caseId),
        api.listDiaries(caseId),
        api.listSeizures(caseId),
        api.listStatements(caseId),
        api.getChargesheetReadiness(caseId),
      ]);
      setCaseObj(c);
      setDiaries(dList);
      setSeizures(szList);
      setStatements(stList);
      setReadiness(rdy);
      if (dList.length > 0 && (!keepSelected || !dList.some((d) => d.diary_id === selectedDiaryId))) {
        setSelectedDiaryId(dList[dList.length - 1].diary_id);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadWorkspace(false);
  }, [caseId]);

  const notify = (msg) => {
    setBannerMsg(msg);
    setTimeout(() => setBannerMsg(""), 5000);
  };

  const handleGenerateFirstCd = async () => {
    setDraftingCd(true);
    try {
      const created = await api.generateFirstCd(caseId, { extra_notes: "" });
      await loadWorkspace(false);
      setSelectedDiaryId(created.diary_id);
      notify("Drafted Case Diary No. I from FIR.");
      if (onGlobalRefresh) onGlobalRefresh();
    } finally {
      setDraftingCd(false);
    }
  };

  const handleGenerateNextCd = async (e) => {
    e.preventDefault();
    setDraftingCd(true);
    try {
      const fd = new FormData();
      fd.append("raw_notes", nextCdNotes);
      if (nextCdDate) fd.append("entry_date", nextCdDate);
      if (nextCdFile) fd.append("file", nextCdFile);
      const created = await api.generateNextCd(caseId, fd);
      setShowNextCdModal(false);
      setNextCdNotes("");
      setNextCdFile(null);
      setNextCdDate("");
      await loadWorkspace(false);
      setSelectedDiaryId(created.diary_id);
      notify(`Drafted Case Diary No. ${created.cd_number_roman} linked to prior CD.`);
      if (onGlobalRefresh) onGlobalRefresh();
    } finally {
      setDraftingCd(false);
    }
  };

  const handleGenerateNilCd = async (e) => {
    e.preventDefault();
    setDraftingCd(true);
    try {
      const created = await api.generateNilCd(caseId, { nil_scenario: nilScenario, custom_details: nilDetails });
      setShowNilModal(false);
      setNilDetails("");
      await loadWorkspace(false);
      setSelectedDiaryId(created.diary_id);
      notify(`Drafted Nil / Continuity Case Diary No. ${created.cd_number_roman}.`);
      if (onGlobalRefresh) onGlobalRefresh();
    } finally {
      setDraftingCd(false);
    }
  };

  const handleSaveDiaryEdits = async (diaryId, payload) => {
    await api.updateDiary(caseId, diaryId, payload);
    await loadWorkspace(true);
    notify("Saved Case Diary edits & updated SHA-256 hash.");
  };

  const handleToggleLock = async (diaryId, locked) => {
    await api.updateDiary(caseId, diaryId, { is_locked: locked });
    await loadWorkspace(true);
  };

  const handleTrainFromCd = async (diary) => {
    const skillKey = diary.cd_number_int === 1 ? "first_cd" : diary.cd_type === "NIL_PROGRESS_CD" ? "nil_progress_cd" : "subsequent_cd";
    await api.learnFromDraft({
      skill_key: skillKey,
      title: `Approved CD ${diary.cd_number_roman} (${caseObj.fir_number})`,
      input_summary: `Case ${caseObj.fir_number} | ${diary.action_taken}`,
      approved_output: JSON.stringify({ cd_number_roman: diary.cd_number_roman, entries: diary.entries }, null, 2),
      diary_id: diary.diary_id,
    });
    await loadWorkspace(true);
    notify(`CD No. ${diary.cd_number_roman} added to Agent Training Studio.`);
    if (onGlobalRefresh) onGlobalRefresh();
  };

  const handleAddSection = async () => {
    if (!newSection.trim()) return;
    const updated = Array.from(new Set([...(caseObj.added_sections || []), newSection.trim()]));
    await api.updateCase(caseId, { added_sections: updated });
    setNewSection("");
    await loadWorkspace(true);
    notify(`Added section ${newSection.trim()}.`);
  };

  const handleAddAccused = async (e) => {
    e.preventDefault();
    if (!newAccused.name.trim()) return;
    const filtered = (caseObj.accused_profiles || []).filter((a) => !a.name.toLowerCase().includes("unknown"));
    const updated = [...filtered, { ...newAccused, sections: [...(caseObj.offense_sections || []), ...(caseObj.added_sections || [])] }];
    await api.updateCase(caseId, { accused_profiles: updated });
    setNewAccused({ name: "", father_name: "", age: "", address: "", status: "ARRESTED_PC" });
    await loadWorkspace(true);
    notify("Accused profile updated.");
  };

  const handleChangeAccusedStatus = async (idx, status) => {
    const updated = (caseObj.accused_profiles || []).map((a, i) => (i === idx ? { ...a, status } : a));
    await api.updateCase(caseId, { accused_profiles: updated });
    await loadWorkspace(true);
  };

  const handleCreateSeizure = async (e) => {
    e.preventDefault();
    setSavingSz(true);
    try {
      const res = await api.generateSeizure(caseId, szForm);
      setSzTrace(res.agent_trace);
      setSzForm({
        place_of_seizure: "",
        seized_from_name: "",
        pr_reg_no: "",
        videography_ref: "",
        also_draft_cd: true,
        items: [{ sl_no: 1, description: "", imei_or_id: "", estimated_value: "NA" }],
        witnesses: [{ name: "", address: "" }],
      });
      await loadWorkspace(true);
      notify(res.linked_cd_roman ? `Seizure List created & CD No. ${res.linked_cd_roman} drafted.` : "Seizure List created.");
      if (onGlobalRefresh) onGlobalRefresh();
    } finally {
      setSavingSz(false);
    }
  };

  const handleCreateStatement = async (e) => {
    e.preventDefault();
    setSavingSt(true);
    try {
      const res = await api.generateStatement(caseId, stForm);
      setStTrace(res.agent_trace);
      setStForm({ person_name: "", person_role: "WITNESS", father_name: "", language: "en", camp_location: "", raw_notes: "", also_draft_cd: true });
      await loadWorkspace(true);
      notify(res.linked_cd_roman ? `Statement recorded & CD No. ${res.linked_cd_roman} drafted.` : "Statement recorded.");
      if (onGlobalRefresh) onGlobalRefresh();
    } finally {
      setSavingSt(false);
    }
  };

  const handleCompileCs = async () => {
    setCompilingCs(true);
    try {
      const res = await api.compileChargesheet(caseId);
      setCsTrace(res.agent_trace);
      await loadWorkspace(true);
      notify("W.B.P Form No. 39 Chargesheet compiled by Agent.");
      if (onGlobalRefresh) onGlobalRefresh();
    } finally {
      setCompilingCs(false);
    }
  };

  const handleSaveCs = async (csData) => {
    await api.saveChargesheet(caseId, csData);
    await loadWorkspace(true);
    notify("Chargesheet edits saved.");
  };

  if (loading && !caseObj) return <div className="py-16 text-center text-sm text-slate-500">Loading Case Workspace...</div>;
  if (!caseObj) return null;

  const activeDiary = diaries.find((d) => d.diary_id === selectedDiaryId) || diaries[diaries.length - 1];
  const allSections = Array.from(new Set([...(caseObj.offense_sections || []), ...(caseObj.added_sections || [])]));
  const tabs = [
    { id: "overview", label: "Case State & Accused", icon: ShieldAlert },
    { id: "diaries", label: `Case Diaries (${diaries.length})`, icon: BookOpen },
    { id: "seizures", label: `Seizure Lists (${seizures.length})`, icon: PackageCheck },
    { id: "statements", label: `Statements u/s 180 (${statements.length})`, icon: Mic },
    { id: "chargesheet", label: "Chargesheet (WBP-39)", icon: FileCheck2 },
  ];

  return (
    <div className="space-y-5">
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1.5">
            <button onClick={onBack} className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-blue-600">
              <ArrowLeft className="w-3.5 h-3.5" /> Back to Case Command
            </button>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl font-bold text-slate-900">{caseObj.police_station} · FIR {caseObj.fir_number}</h1>
              <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-100 text-blue-800">
                {caseObj.legal_code === "CRPC_1973" ? "CrPC / IPC" : "BNSS 2023 / BNS"}
              </span>
              <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-700">{caseObj.crime_number}</span>
            </div>
            <div className="text-xs text-slate-500 flex flex-wrap gap-x-4 gap-y-1">
              <span>Complainant: <strong>{caseObj.complainant_name}</strong></span>
              <span>I.O.: <strong>{caseObj.io_name}</strong></span>
              <span>FIR Date: <strong>{caseObj.fir_date || "—"}</strong></span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {diaries.length > 0 && (
              <a href={authDownloadUrl(`/api/cases/${caseId}/diaries/export-all`)} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50">
                <Download className="w-3.5 h-3.5" /> Export Full CD Book (.docx)
              </a>
            )}
            <button onClick={() => setActiveTab("chargesheet")} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700">
              <FileCheck2 className="w-3.5 h-3.5" /> Chargesheet ({readiness?.readiness_pct ?? 0}%)
            </button>
          </div>
        </div>

        <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-semibold text-slate-500 mr-1">Sections:</span>
          {allSections.map((s, idx) => (
            <span key={idx} className="px-2.5 py-0.5 rounded-lg bg-slate-100 text-slate-800 text-xs font-medium">{s}</span>
          ))}
        </div>

        <div className="mt-4 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3">
          {tabs.map((t) => {
            const Icon = t.icon;
            return (
              <button key={t.id} onClick={() => setActiveTab(t.id)} className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold transition ${activeTab === t.id ? "bg-navy-900 text-white shadow-sm" : "text-slate-600 hover:bg-slate-100"}`}>
                <Icon className="w-3.5 h-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>
      </div>

      {bannerMsg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold">{bannerMsg}</div>}

      {activeTab === "overview" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-6 space-y-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
              <h3 className="text-sm font-bold text-slate-900">FIR Gist & Key Artifacts</h3>
              <p className="text-xs text-slate-700 leading-relaxed whitespace-pre-wrap">{caseObj.complaint_summary || "No FIR gist recorded."}</p>
              <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 text-xs">
                <div><span className="text-slate-400">Defrauded Amount:</span><div className="font-semibold text-slate-800">{caseObj.financial_artifacts?.defrauded_amount || "—"}</div></div>
                <div><span className="text-slate-400">NCRP Ack No.:</span><div className="font-semibold text-slate-800">{caseObj.financial_artifacts?.ncrp_ack_no || "—"}</div></div>
              </div>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
              <h3 className="text-sm font-bold text-slate-900">Add Court-Approved Section</h3>
              <div className="flex gap-2">
                <input value={newSection} onChange={(e) => setNewSection(e.target.value)} placeholder="e.g. 317(4) BNS" className="flex-1 px-3 py-2 text-xs rounded-xl border border-slate-200" />
                <button onClick={handleAddSection} className="px-4 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700">Add Section</button>
              </div>
            </div>
          </div>
          <div className="lg:col-span-6">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
              <h3 className="text-sm font-bold text-slate-900">Accused Custody & Status Tracker</h3>
              <div className="space-y-2">
                {(caseObj.accused_profiles || []).map((acc, idx) => (
                  <div key={idx} className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <div className="font-bold text-slate-900">{acc.name}</div>
                      <div className="text-slate-500">{acc.father_name ? `S/O ${acc.father_name}` : ""} {acc.address ? `· ${acc.address}` : ""}</div>
                    </div>
                    <select value={acc.status || "AT_LARGE"} onChange={(e) => handleChangeAccusedStatus(idx, e.target.value)} className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-semibold text-xs">
                      <option value="AT_LARGE">At Large</option>
                      <option value="ARRESTED_PC">Arrested (P.C.)</option>
                      <option value="ARRESTED_JC">Arrested (J.C.)</option>
                      <option value="BAIL">Released on Bail</option>
                    </select>
                  </div>
                ))}
              </div>
              <form onSubmit={handleAddAccused} className="pt-3 border-t border-slate-100 space-y-2.5">
                <div className="text-xs font-semibold text-slate-700 flex items-center gap-1.5"><UserPlus className="w-3.5 h-3.5 text-blue-600" /> Add Identified / Arrested Accused</div>
                <div className="grid grid-cols-2 gap-2">
                  <input required value={newAccused.name} onChange={(e) => setNewAccused({ ...newAccused, name: e.target.value })} placeholder="Accused Full Name *" className="px-3 py-1.5 text-xs rounded-xl border border-slate-200" />
                  <input value={newAccused.father_name} onChange={(e) => setNewAccused({ ...newAccused, father_name: e.target.value })} placeholder="Father's Name" className="px-3 py-1.5 text-xs rounded-xl border border-slate-200" />
                  <input value={newAccused.age} onChange={(e) => setNewAccused({ ...newAccused, age: e.target.value })} placeholder="Age" className="px-3 py-1.5 text-xs rounded-xl border border-slate-200" />
                  <select value={newAccused.status} onChange={(e) => setNewAccused({ ...newAccused, status: e.target.value })} className="px-3 py-1.5 text-xs rounded-xl border border-slate-200 bg-white">
                    <option value="ARRESTED_PC">Arrested (P.C.)</option>
                    <option value="ARRESTED_JC">Arrested (J.C.)</option>
                    <option value="BAIL">Released on Bail</option>
                    <option value="AT_LARGE">At Large</option>
                  </select>
                  <input value={newAccused.address} onChange={(e) => setNewAccused({ ...newAccused, address: e.target.value })} placeholder="Full Address" className="col-span-2 px-3 py-1.5 text-xs rounded-xl border border-slate-200" />
                </div>
                <button type="submit" className="px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800">Save Accused Profile</button>
              </form>
            </div>
          </div>
        </div>
      )}

      {activeTab === "diaries" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-3 space-y-3">
            <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-2.5">
              {diaries.length === 0 ? (
                <button onClick={handleGenerateFirstCd} disabled={draftingCd} className="w-full inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700">
                  <Sparkles className="w-4 h-4" />
                  {draftingCd ? "Drafting..." : "Draft First CD (CD I)"}
                </button>
              ) : (
                <>
                  <button onClick={() => setShowNextCdModal(true)} className="w-full inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700">
                    <FilePlus2 className="w-4 h-4" /> Add Next CD (Doc / Notes)
                  </button>
                  <button onClick={() => setShowNilModal(true)} className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl border border-slate-200 bg-slate-50 text-slate-700 text-xs font-semibold hover:bg-slate-100">
                    <PauseCircle className="w-4 h-4 text-amber-600" /> Add Nil / Routine CD
                  </button>
                </>
              )}
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-3 shadow-sm space-y-1.5">
              <div className="px-2 py-1 text-[11px] font-bold uppercase tracking-wider text-slate-400">Chronological Ledger</div>
              {diaries.map((d) => (
                <button key={d.diary_id} onClick={() => setSelectedDiaryId(d.diary_id)} className={`w-full text-left px-3 py-2.5 rounded-xl transition ${activeDiary?.diary_id === d.diary_id ? "bg-blue-50 border border-blue-200 text-blue-950" : "hover:bg-slate-50 text-slate-700"}`}>
                  <div className="flex items-center justify-between text-xs font-bold">
                    <span>CD No. {d.cd_number_roman}</span>
                    <span className="text-[11px] font-normal text-slate-500">{d.entry_date}</span>
                  </div>
                  <div className="text-[11px] text-slate-500 mt-0.5 line-clamp-1">{d.action_taken}</div>
                </button>
              ))}
            </div>
          </div>
          <div className="lg:col-span-9">
            {activeDiary ? (
              <CaseDiarySheet caseObj={caseObj} diary={activeDiary} onSaveEdits={handleSaveDiaryEdits} onToggleLock={handleToggleLock} onTrainFromCd={handleTrainFromCd} />
            ) : (
              <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-12 text-center text-sm text-slate-500">Click <strong>Draft First CD (CD I)</strong> to generate CD No. I.</div>
            )}
          </div>
        </div>
      )}

      {activeTab === "seizures" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <form onSubmit={handleCreateSeizure} className="lg:col-span-6 bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
            <h3 className="text-base font-bold text-slate-900">Skill #4 — Create Seizure List & Auto-Draft Seizure CD</h3>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <input required value={szForm.seized_from_name} onChange={(e) => setSzForm({ ...szForm, seized_from_name: e.target.value })} placeholder="Seized From (Person Name) *" className="px-3 py-2 rounded-xl border border-slate-200" />
              <input required value={szForm.place_of_seizure} onChange={(e) => setSzForm({ ...szForm, place_of_seizure: e.target.value })} placeholder="Place of Seizure *" className="px-3 py-2 rounded-xl border border-slate-200" />
              <input value={szForm.pr_reg_no} onChange={(e) => setSzForm({ ...szForm, pr_reg_no: e.target.value })} placeholder="PR Regd No. (e.g. 34/26)" className="px-3 py-2 rounded-xl border border-slate-200" />
              <input value={szForm.videography_ref} onChange={(e) => setSzForm({ ...szForm, videography_ref: e.target.value })} placeholder="e-Sakshya Ref" className="px-3 py-2 rounded-xl border border-slate-200" />
            </div>
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                <span>Seized Articles</span>
                <button type="button" onClick={() => setSzForm({ ...szForm, items: [...szForm.items, { sl_no: szForm.items.length + 1, description: "", imei_or_id: "", estimated_value: "NA" }] })} className="text-blue-600 inline-flex items-center gap-1"><Plus className="w-3.5 h-3.5" /> Add Item</button>
              </div>
              {szForm.items.map((it, idx) => (
                <div key={idx} className="grid grid-cols-12 gap-2 text-xs">
                  <input required value={it.description} onChange={(e) => { const n = [...szForm.items]; n[idx].description = e.target.value; setSzForm({ ...szForm, items: n }); }} placeholder={`Item ${idx + 1}`} className="col-span-7 px-3 py-2 rounded-xl border border-slate-200" />
                  <input value={it.imei_or_id} onChange={(e) => { const n = [...szForm.items]; n[idx].imei_or_id = e.target.value; setSzForm({ ...szForm, items: n }); }} placeholder="IMEI / A/C No." className="col-span-5 px-3 py-2 rounded-xl border border-slate-200" />
                </div>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <input value={szForm.witnesses[0].name} onChange={(e) => { const w = [...szForm.witnesses]; w[0].name = e.target.value; setSzForm({ ...szForm, witnesses: w }); }} placeholder="Seizure Witness Name" className="px-3 py-2 rounded-xl border border-slate-200" />
              <input value={szForm.witnesses[0].address} onChange={(e) => { const w = [...szForm.witnesses]; w[0].address = e.target.value; setSzForm({ ...szForm, witnesses: w }); }} placeholder="Witness Address" className="px-3 py-2 rounded-xl border border-slate-200" />
            </div>
            <label className="inline-flex items-center gap-2 text-xs text-slate-700">
              <input type="checkbox" checked={szForm.also_draft_cd} onChange={(e) => setSzForm({ ...szForm, also_draft_cd: e.target.checked })} />
              <span>Also auto-draft & attach matching <strong>Seizure CD</strong></span>
            </label>
            <button type="submit" disabled={savingSz} className="w-full py-2.5 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700">{savingSz ? "Generating..." : "Create Seizure List & Draft CD"}</button>
            {szTrace && <AgentTraceBadge trace={szTrace} />}
          </form>

          <div className="lg:col-span-6 space-y-3">
            <h3 className="text-sm font-bold text-slate-900">Recorded Seizure Memos ({seizures.length})</h3>
            {seizures.map((sz) => (
              <div key={sz.seizure_id} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <div className="font-bold text-slate-900">PR No: {sz.pr_reg_no || "Pending"} · From: {sz.seized_from_name}</div>
                  <a href={authDownloadUrl(`/api/cases/${caseId}/seizures/${sz.seizure_id}/export`)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-900 text-white font-semibold"><Download className="w-3 h-3" /> .docx</a>
                </div>
                <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                  {(sz.items || []).map((it, i) => <li key={i}>{it.description} {it.imei_or_id ? `(${it.imei_or_id})` : ""}</li>)}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}

      {activeTab === "statements" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <form onSubmit={handleCreateStatement} className="lg:col-span-6 bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
            <h3 className="text-base font-bold text-slate-900">Skill #5 — Record Statement (u/s 180 BNSS) & Attach to CD</h3>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <input required value={stForm.person_name} onChange={(e) => setStForm({ ...stForm, person_name: e.target.value })} placeholder="Person Name *" className="px-3 py-2 rounded-xl border border-slate-200" />
              <select value={stForm.person_role} onChange={(e) => setStForm({ ...stForm, person_role: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-200 bg-white">
                <option value="WITNESS">Witness</option>
                <option value="COMPLAINANT">Complainant</option>
                <option value="VICTIM">Victim</option>
                <option value="ACCUSED">Accused (Disclosure)</option>
              </select>
              <input value={stForm.father_name} onChange={(e) => setStForm({ ...stForm, father_name: e.target.value })} placeholder="Father's Name" className="px-3 py-2 rounded-xl border border-slate-200" />
              <select value={stForm.language} onChange={(e) => setStForm({ ...stForm, language: e.target.value })} className="px-3 py-2 rounded-xl border border-slate-200 bg-white">
                <option value="en">English</option>
                <option value="bn">Bengali (বাংলা)</option>
                <option value="hi">Hindi (हिन्दी)</option>
              </select>
            </div>
            <textarea required rows={5} value={stForm.raw_notes} onChange={(e) => setStForm({ ...stForm, raw_notes: e.target.value })} placeholder="Enter statement text (English, Bengali বাংলা, or Hindi हिन्दी)..." className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200" />
            <label className="inline-flex items-center gap-2 text-xs text-slate-700">
              <input type="checkbox" checked={stForm.also_draft_cd} onChange={(e) => setStForm({ ...stForm, also_draft_cd: e.target.checked })} />
              <span>Also auto-draft & attach matching <strong>Statement CD</strong></span>
            </label>
            <button type="submit" disabled={savingSt} className="w-full py-2.5 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700">{savingSt ? "Formatting..." : "Record Statement & Draft CD"}</button>
            {stTrace && <AgentTraceBadge trace={stTrace} />}
          </form>

          <div className="lg:col-span-6 space-y-3">
            <h3 className="text-sm font-bold text-slate-900">Attached Statements ({statements.length})</h3>
            {statements.map((st) => (
              <div key={st.statement_id} className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <div className="font-bold text-slate-900">{st.person_name} ({st.person_role}) · {st.legal_section}</div>
                  <a href={authDownloadUrl(`/api/cases/${caseId}/statements/${st.statement_id}/export`)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-900 text-white font-semibold"><Download className="w-3 h-3" /> .docx</a>
                </div>
                <p className="p-2.5 rounded-xl bg-slate-50 text-slate-800 whitespace-pre-wrap leading-relaxed">{st.statement_text}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {activeTab === "chargesheet" && (
        <ChargesheetView caseObj={caseObj} readiness={readiness} trace={csTrace} compiling={compilingCs} onCompile={handleCompileCs} onSave={handleSaveCs} />
      )}

      {showNextCdModal && (
        <div className="fixed inset-0 bg-slate-950/50 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <form onSubmit={handleGenerateNextCd} className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
            <h3 className="text-base font-bold text-slate-900">Skill #3 — Add Next Case Diary (Auto CD No.)</h3>
            <label className="flex items-center gap-2 border-2 border-dashed border-slate-300 rounded-xl p-3 cursor-pointer text-xs text-slate-700 hover:border-blue-500">
              <UploadCloud className="w-5 h-5 text-blue-600" />
              <span>{nextCdFile ? nextCdFile.name : "Attach Investigation Document (PDF / DOCX / TXT / Image)"}</span>
              <input type="file" accept=".pdf,.docx,.txt,.png,.jpg,.jpeg" className="hidden" onChange={(e) => setNextCdFile(e.target.files?.[0] || null)} />
            </label>
            <input type="date" value={nextCdDate} onChange={(e) => setNextCdDate(e.target.value)} className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200" />
            <textarea rows={5} value={nextCdNotes} onChange={(e) => setNextCdNotes(e.target.value)} placeholder="Enter today's investigation steps, court orders, bank notices, or findings..." className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200" />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowNextCdModal(false)} className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold">Cancel</button>
              <button type="submit" disabled={draftingCd} className="px-4 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700">{draftingCd ? "Drafting..." : "Generate & Save CD"}</button>
            </div>
          </form>
        </div>
      )}

      {showNilModal && (
        <div className="fixed inset-0 bg-slate-950/50 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <form onSubmit={handleGenerateNilCd} className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
            <h3 className="text-base font-bold text-slate-900">Skill #6 — Nil-Finding / Routine Continuity CD</h3>
            <select value={nilScenario} onChange={(e) => setNilScenario(e.target.value)} className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white font-semibold">
              <option value="NIL_RAID">Raid Conducted — Suspect Absent / Nil Recovery</option>
              <option value="SOURCE_ENQUIRY_NIL">Local & Source Enquiry — No Actionable Lead Found</option>
              <option value="AWAITING_REPORTS">Awaiting Bank KYC / CDR / CFDEEL Forensic Reply</option>
              <option value="PERIODIC_REVIEW">Periodic Case Record Continuity Review</option>
            </select>
            <textarea rows={3} value={nilDetails} onChange={(e) => setNilDetails(e.target.value)} placeholder="Optional location visited, pending bank/lab memo ref..." className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200" />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowNilModal(false)} className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold">Cancel</button>
              <button type="submit" disabled={draftingCd} className="px-4 py-2 rounded-xl bg-amber-600 text-white text-xs font-semibold hover:bg-amber-700">{draftingCd ? "Drafting..." : "Draft Nil Continuity CD"}</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

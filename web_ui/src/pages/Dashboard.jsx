import React, { useState } from "react";
import {
  FolderOpen,
  FileText,
  FileCheck2,
  BrainCircuit,
  Plus,
  Search,
  Sparkles,
  ArrowRight,
  PackageCheck,
  Mic,
  RefreshCw,
} from "lucide-react";

export default function Dashboard({
  data,
  loading,
  onRefresh,
  onOpenCase,
  onNavigate,
  onCreateDemoCase,
}) {
  const [search, setSearch] = useState("");
  const [creatingDemo, setCreatingDemo] = useState(false);

  const cases = (data?.cases || []).filter((c) => {
    const q = search.toLowerCase();
    return (
      !q ||
      c.crime_number.toLowerCase().includes(q) ||
      c.fir_number.toLowerCase().includes(q) ||
      c.complainant_name.toLowerCase().includes(q) ||
      c.police_station.toLowerCase().includes(q)
    );
  });

  const skills = data?.training_overview?.skills || [];

  const handleDemo = async () => {
    setCreatingDemo(true);
    try {
      await onCreateDemoCase();
    } finally {
      setCreatingDemo(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Case Command Center</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Stateful 7-stage Case Diary Agent trained on PRB Form 43, Seizure Lists, Sec. 180 Statements & WBP Form 39.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white text-slate-700 text-sm font-medium hover:bg-slate-50 transition"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <button
            onClick={handleDemo}
            disabled={creatingDemo}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-indigo-200 bg-indigo-50 text-indigo-700 text-sm font-medium hover:bg-indigo-100 transition disabled:opacity-50"
          >
            <Sparkles className="w-4 h-4" />
            {creatingDemo ? "Creating Demo..." : "Load Demo Case"}
          </button>
          <button
            onClick={() => onNavigate("scan-fir")}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 shadow-sm transition"
          >
            <Plus className="w-4 h-4" />
            Scan & Lodge FIR
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Active Cases</span>
            <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center">
              <FolderOpen className="w-5 h-5" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-bold text-slate-900">{data?.active_cases ?? 0}</span>
            <span className="text-xs text-slate-500">of {data?.total_cases ?? 0} total</span>
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Case Diaries (CDs)</span>
            <div className="w-9 h-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
              <FileText className="w-5 h-5" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-bold text-slate-900">{data?.total_diaries ?? 0}</span>
            <span className="text-xs text-slate-500">PRB Form No. 43</span>
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Seizures & Statements</span>
            <div className="w-9 h-9 rounded-xl bg-amber-50 text-amber-600 flex items-center justify-center">
              <PackageCheck className="w-5 h-5" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-bold text-slate-900">
              {(data?.total_seizures ?? 0) + (data?.total_statements ?? 0)}
            </span>
            <span className="text-xs text-slate-500">
              {data?.total_seizures ?? 0} seizures · {data?.total_statements ?? 0} stmts
            </span>
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Agent Learned Rules</span>
            <div className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
              <BrainCircuit className="w-5 h-5" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-bold text-slate-900">{data?.training_overview?.total_rules ?? 0}</span>
            <span className="text-xs text-slate-500">{data?.training_overview?.total_examples ?? 0} exemplars</span>
          </div>
        </div>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200/80 p-5 shadow-sm">
        <div className="flex items-center justify-between mb-3.5">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">7-Stage Trained Agent Readiness</h2>
            <p className="text-xs text-slate-500">
              Click any skill to train the agent on your Police Station's FIR, CD, Seizure, Statement, or Chargesheet formats.
            </p>
          </div>
          <button
            onClick={() => onNavigate("training")}
            className="text-xs font-semibold text-blue-600 hover:text-blue-700 inline-flex items-center gap-1"
          >
            Open Training Studio <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5">
          {skills.map((sk) => (
            <button
              key={sk.key}
              onClick={() => onNavigate("training", sk.key)}
              className="text-left p-3 rounded-xl border border-slate-200/90 hover:border-blue-300 hover:bg-blue-50/40 transition group"
            >
              <div className="text-xs font-semibold text-slate-800 group-hover:text-blue-700 truncate">{sk.short}</div>
              <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
                <span>{sk.active_rules_count} rules</span>
                <span className="font-semibold text-emerald-700">{sk.readiness_pct}%</span>
              </div>
              <div className="mt-1.5 h-1.5 rounded-full bg-slate-100 overflow-hidden">
                <div className="h-full bg-gradient-to-r from-blue-500 to-emerald-500 rounded-full" style={{ width: `${sk.readiness_pct}%` }} />
              </div>
            </button>
          ))}
        </div>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <h2 className="text-base font-semibold text-slate-900">Investigation Case Register</h2>
          <div className="relative w-full sm:w-72">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search FIR No., Crime No., Complainant..."
              className="w-full pl-9 pr-3 py-1.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
            />
          </div>
        </div>

        {cases.length === 0 ? (
          <div className="py-14 px-6 text-center">
            <FileCheck2 className="w-10 h-10 text-slate-300 mx-auto mb-3" />
            <h3 className="text-sm font-semibold text-slate-800">No cases lodged under your officer account yet</h3>
            <p className="text-xs text-slate-500 mt-1 max-w-md mx-auto">
              Upload an F.I.R PDF/image to extract key points and auto-draft CD No. I, or load a synthetic demo case.
            </p>
            <div className="mt-4 flex justify-center gap-3">
              <button onClick={handleDemo} className="px-4 py-2 rounded-xl border border-indigo-200 bg-indigo-50 text-indigo-700 text-xs font-semibold hover:bg-indigo-100">
                Load Demo Case
              </button>
              <button onClick={() => onNavigate("scan-fir")} className="px-4 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700">
                Scan New FIR
              </button>
            </div>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-500 border-b border-slate-100">
                <tr>
                  <th className="px-5 py-3">FIR / Crime No.</th>
                  <th className="px-5 py-3">Complainant</th>
                  <th className="px-5 py-3">Sections</th>
                  <th className="px-5 py-3">Progress</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cases.map((c) => (
                  <tr key={c.case_id} onClick={() => onOpenCase(c.case_id)} className="hover:bg-blue-50/40 cursor-pointer transition">
                    <td className="px-5 py-3.5">
                      <div className="font-semibold text-slate-900">{c.fir_number}</div>
                      <div className="text-xs text-slate-500">{c.police_station} · {c.fir_date || "—"}</div>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-slate-800">{c.complainant_name}</div>
                      <div className="text-xs text-slate-500">I.O.: {c.io_name}</div>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="flex flex-wrap gap-1 max-w-xs">
                        {(c.offense_sections || []).slice(0, 3).map((s, idx) => (
                          <span key={idx} className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium">{s}</span>
                        ))}
                      </div>
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-2 text-xs text-slate-600">
                        <span className="px-2 py-0.5 rounded-md bg-indigo-50 text-indigo-700 font-semibold">{c.diary_count} CDs</span>
                        <span className="px-2 py-0.5 rounded-md bg-amber-50 text-amber-700 font-medium">{c.seizure_count} Seiz.</span>
                        <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-medium flex items-center gap-1"><Mic className="w-3 h-3" />{c.statement_count}</span>
                      </div>
                    </td>
                    <td className="px-5 py-3.5">
                      <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold ${c.has_chargesheet ? "bg-emerald-100 text-emerald-800" : "bg-blue-100 text-blue-800"}`}>
                        {c.has_chargesheet ? "Chargesheet Ready" : c.case_status}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600">
                        Open Workspace <ArrowRight className="w-3.5 h-3.5" />
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

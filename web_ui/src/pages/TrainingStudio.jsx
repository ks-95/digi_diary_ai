import React, { useEffect, useState } from "react";
import {
  BrainCircuit,
  UploadCloud,
  Plus,
  Trash2,
  Download,
  FlaskConical,
  CheckCircle2,
  ToggleLeft,
  ToggleRight,
  Sparkles,
} from "lucide-react";
import { api, authDownloadUrl } from "../api";

export default function TrainingStudio({ initialSkill = "fir_analysis" }) {
  const [overview, setOverview] = useState(null);
  const [selectedSkill, setSelectedSkill] = useState(initialSkill);
  const [rules, setRules] = useState([]);
  const [examples, setExamples] = useState([]);
  const [loading, setLoading] = useState(true);

  const [sampleTitle, setSampleTitle] = useState("");
  const [sampleFile, setSampleFile] = useState(null);
  const [sampleText, setSampleText] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState(null);

  const [newRuleCat, setNewRuleCat] = useState("FORMAT");
  const [newRuleText, setNewRuleText] = useState("");
  const [testInput, setTestInput] = useState("");
  const [testOutput, setTestOutput] = useState(null);
  const [testing, setTesting] = useState(false);

  const loadData = async (skill) => {
    setLoading(true);
    try {
      const [ov, rList, eList] = await Promise.all([
        api.getTrainingOverview(),
        api.listRules(skill),
        api.listExamples(skill),
      ]);
      setOverview(ov);
      setRules(rList);
      setExamples(eList);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setSelectedSkill(initialSkill);
  }, [initialSkill]);

  useEffect(() => {
    loadData(selectedSkill);
  }, [selectedSkill]);

  const handleUploadSample = async (e) => {
    e.preventDefault();
    if (!sampleFile && !sampleText.trim()) return;
    setUploading(true);
    setUploadResult(null);
    try {
      const fd = new FormData();
      fd.append("skill_key", selectedSkill);
      fd.append("title", sampleTitle.trim() || sampleFile?.name || "Custom Case Sample");
      if (sampleFile) fd.append("file", sampleFile);
      if (sampleText.trim()) fd.append("raw_text", sampleText.trim());
      const res = await api.uploadTrainingSample(fd);
      setUploadResult(res);
      setSampleTitle("");
      setSampleFile(null);
      setSampleText("");
      await loadData(selectedSkill);
    } catch (err) {
      setUploadResult({ success: false, error: err.message });
    } finally {
      setUploading(false);
    }
  };

  const handleAddRule = async (e) => {
    e.preventDefault();
    if (!newRuleText.trim()) return;
    await api.createRule({ skill_key: selectedSkill, category: newRuleCat, rule_text: newRuleText.trim(), priority: 5 });
    setNewRuleText("");
    await loadData(selectedSkill);
  };

  const handleToggleRule = async (rule) => {
    await api.updateRule(rule.rule_id, { is_active: !rule.is_active });
    await loadData(selectedSkill);
  };

  const handleDeleteRule = async (ruleId) => {
    await api.deleteRule(ruleId);
    await loadData(selectedSkill);
  };

  const handleDeleteExample = async (exId) => {
    await api.deleteExample(exId);
    await loadData(selectedSkill);
  };

  const handleRunTest = async () => {
    if (!testInput.trim()) return;
    setTesting(true);
    try {
      const res = await api.testSkill({ skill_key: selectedSkill, test_input: testInput });
      setTestOutput(res);
    } finally {
      setTesting(false);
    }
  };

  const activeMeta = (overview?.skills || []).find((s) => s.key === selectedSkill);

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2">
            <BrainCircuit className="w-6 h-6 text-indigo-600" />
            Agent Training Studio (7 Investigation Skills)
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Officers can train the agent directly on station-specific FIRs, CDs, Seizure Lists, Statements, and Chargesheets.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href={authDownloadUrl("/api/training/export-jsonl")} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50">
            <Download className="w-3.5 h-3.5" /> Export JSONL Dataset
          </a>
          <a href={authDownloadUrl("/api/training/export-modelfile")} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-navy-900 text-white text-xs font-semibold hover:bg-navy-800">
            <Download className="w-3.5 h-3.5" /> Download Ollama Modelfile
          </a>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {(overview?.skills || []).map((sk) => {
          const active = sk.key === selectedSkill;
          return (
            <button key={sk.key} onClick={() => setSelectedSkill(sk.key)} className={`text-left p-4 rounded-2xl border transition ${active ? "bg-blue-600 text-white border-blue-600 shadow-md" : "bg-white text-slate-800 border-slate-200 hover:border-blue-300"}`}>
              <div className="text-xs font-bold">{sk.name}</div>
              <div className={`text-[11px] mt-1 line-clamp-2 ${active ? "text-blue-100" : "text-slate-500"}`}>{sk.form_ref}</div>
              <div className="mt-3 flex items-center justify-between text-[11px] font-semibold">
                <span>{sk.active_rules_count} rules · {sk.examples_count} examples</span>
                <span>{sk.readiness_pct}%</span>
              </div>
            </button>
          );
        })}
      </div>

      {activeMeta && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 space-y-5">
            <form onSubmit={handleUploadSample} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
              <div>
                <h2 className="text-sm font-bold text-slate-900">Teach Skill: {activeMeta.short}</h2>
                <p className="text-xs text-slate-500 mt-0.5">{activeMeta.description}</p>
              </div>
              <input value={sampleTitle} onChange={(e) => setSampleTitle(e.target.value)} placeholder="Sample Title" className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
              <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 hover:border-indigo-500 rounded-xl p-4 cursor-pointer bg-slate-50/70">
                <UploadCloud className="w-7 h-7 text-indigo-600 mb-1" />
                <span className="text-xs font-semibold text-slate-700 text-center">{sampleFile ? sampleFile.name : "Upload Sample PDF / DOCX / TXT / Image"}</span>
                <input type="file" accept=".pdf,.docx,.txt,.md,.png,.jpg,.jpeg" className="hidden" onChange={(e) => setSampleFile(e.target.files?.[0] || null)} />
              </label>
              <textarea rows={4} value={sampleText} onChange={(e) => setSampleText(e.target.value)} placeholder="Or paste sample document text..." className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200" />
              <button type="submit" disabled={uploading} className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 disabled:opacity-60">
                <Sparkles className="w-4 h-4" />
                {uploading ? "Distilling Rules..." : "Extract Rules & Train Agent"}
              </button>
              {uploadResult && (
                <div className={`p-3 rounded-xl text-xs ${uploadResult.success ? "bg-emerald-50 border border-emerald-200 text-emerald-900" : "bg-red-50 border border-red-200 text-red-800"}`}>
                  {uploadResult.success ? (
                    <div className="space-y-1">
                      <div className="font-semibold flex items-center gap-1"><CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />{uploadResult.summary}</div>
                      {uploadResult.added_rules?.length > 0 && (
                        <ul className="list-disc pl-4 space-y-0.5">
                          {uploadResult.added_rules.map((r, i) => <li key={i}>[{r.category}] {r.rule_text}</li>)}
                        </ul>
                      )}
                    </div>
                  ) : <span>{uploadResult.error}</span>}
                </div>
              )}
            </form>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900"><FlaskConical className="w-4 h-4 text-blue-600" /> Live Skill Recall & Test Bench</div>
              <textarea rows={3} value={testInput} onChange={(e) => setTestInput(e.target.value)} placeholder="Paste a test snippet..." className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200" />
              <button onClick={handleRunTest} disabled={testing} className="px-4 py-2 rounded-xl bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800">{testing ? "Testing..." : "Test Skill Recall"}</button>
              {testOutput && <pre className="p-3 rounded-xl bg-slate-950 text-slate-100 text-[11px] overflow-x-auto max-h-56">{JSON.stringify(testOutput.output, null, 2)}</pre>}
            </div>
          </div>

          <div className="lg:col-span-7 space-y-5">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-slate-900">Learned Playbook Rules ({rules.length})</h2>
                <span className="text-xs text-slate-500">{loading ? "Loading..." : "Injected into every agent call"}</span>
              </div>
              <form onSubmit={handleAddRule} className="flex gap-2">
                <select value={newRuleCat} onChange={(e) => setNewRuleCat(e.target.value)} className="px-2.5 py-2 rounded-xl border border-slate-200 text-xs font-semibold bg-slate-50">
                  <option value="FORMAT">FORMAT</option>
                  <option value="PHRASING">PHRASING</option>
                  <option value="CHECKPOINT">CHECKPOINT</option>
                  <option value="LEGAL">LEGAL</option>
                </select>
                <input value={newRuleText} onChange={(e) => setNewRuleText(e.target.value)} placeholder="Add a custom instruction/rule..." className="flex-1 px-3 py-2 rounded-xl border border-slate-200 text-xs" />
                <button type="submit" className="inline-flex items-center gap-1 px-3.5 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700"><Plus className="w-3.5 h-3.5" /> Add Rule</button>
              </form>
              <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
                {rules.map((r) => (
                  <div key={r.rule_id} className={`p-3 rounded-xl border flex items-start justify-between gap-3 text-xs ${r.is_active ? "bg-slate-50/70 border-slate-200" : "bg-slate-100/50 border-slate-200 opacity-55"}`}>
                    <div className="space-y-1">
                      <span className="inline-block px-2 py-0.5 rounded-md bg-indigo-100 text-indigo-800 text-[10px] font-bold">{r.category}</span>
                      <p className="text-slate-800 leading-relaxed">{r.rule_text}</p>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button onClick={() => handleToggleRule(r)} className="text-slate-500 hover:text-blue-600">{r.is_active ? <ToggleRight className="w-5 h-5 text-emerald-600" /> : <ToggleLeft className="w-5 h-5" />}</button>
                      <button onClick={() => handleDeleteRule(r.rule_id)} className="text-slate-400 hover:text-red-600"><Trash2 className="w-4 h-4" /></button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900">Training Exemplars ({examples.length})</h2>
              <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                {examples.map((ex) => (
                  <div key={ex.example_id} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/50 text-xs space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <div className="font-semibold text-slate-900 flex items-center gap-2">
                        <span>{ex.title}</span>
                        <span className={`px-2 py-0.5 rounded-full text-[10px] ${ex.is_seed ? "bg-slate-200 text-slate-700" : "bg-emerald-100 text-emerald-800"}`}>
                          {ex.is_seed ? "Built-in WBP Seed" : "Officer Trained"}
                        </span>
                      </div>
                      {!ex.is_seed && <button onClick={() => handleDeleteExample(ex.example_id)} className="text-slate-400 hover:text-red-600"><Trash2 className="w-4 h-4" /></button>}
                    </div>
                    <div className="text-slate-600 line-clamp-2">{ex.raw_input}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

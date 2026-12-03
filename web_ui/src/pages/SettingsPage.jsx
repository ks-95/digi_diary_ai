import React, { useEffect, useState } from "react";
import {
  Cpu,
  RefreshCw,
  Save,
  CheckCircle2,
  AlertTriangle,
  KeyRound,
  Activity,
  Download,
} from "lucide-react";
import { api, authDownloadUrl } from "../api";

export default function SettingsPage({ onSettingsUpdated }) {
  const [form, setForm] = useState({
    ollama_host: "http://localhost:11434",
    ollama_model: "llama3.1:8b",
    ollama_vision_model: "minicpm-v:latest",
    default_legal_code: "BNSS_2023",
    default_police_station: "CYBER CRIME P.S",
    default_district: "JHARGRAM P D",
    default_io_name: "SI Investigation Officer",
  });
  const [ollamaStatus, setOllamaStatus] = useState(null);
  const [licenseStatus, setLicenseStatus] = useState(null);
  const [licenseInput, setLicenseInput] = useState("");
  const [licenseMsg, setLicenseMsg] = useState("");
  const [telemetry, setTelemetry] = useState(null);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");

  const loadAll = async () => {
    const [cfg, status, lic, tel] = await Promise.all([
      api.getSettings(),
      api.getOllamaStatus(),
      api.getLicenseStatus(),
      api.getTelemetrySummary(),
    ]);
    setForm((prev) => ({ ...prev, ...cfg }));
    setOllamaStatus(status);
    setLicenseStatus(lic);
    setTelemetry(tel);
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setSavedMsg("");
    try {
      await api.updateSettings(form);
      await loadAll();
      setSavedMsg("Settings saved.");
      if (onSettingsUpdated) onSettingsUpdated();
    } finally {
      setSaving(false);
    }
  };

  const handleActivateLicense = async (e) => {
    e.preventDefault();
    setLicenseMsg("");
    try {
      const res = await api.activateLicense(licenseInput);
      setLicenseMsg(`Activated for ${res.station_name} (${res.plan_tier}, valid until ${res.expires_at.slice(0, 10)})`);
      setLicenseInput("");
      await loadAll();
      if (onSettingsUpdated) onSettingsUpdated();
    } catch (err) {
      setLicenseMsg(`Error: ${err.message}`);
    }
  };

  const detectedModels = ollamaStatus?.models || [];

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
          Ollama, Offline Station Licensing & Performance Telemetry
        </h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Configure local AI, activate signed offline Police Station licenses, and inspect zero-PII operational telemetry.
        </p>
      </div>

      {/* Ollama Status */}
      <div className={`rounded-2xl border p-4 flex items-center justify-between gap-4 ${ollamaStatus?.online ? "bg-emerald-50 border-emerald-200 text-emerald-900" : "bg-amber-50 border-amber-200 text-amber-900"}`}>
        <div className="flex items-start gap-3">
          {ollamaStatus?.online ? <CheckCircle2 className="w-5 h-5 text-emerald-600 mt-0.5" /> : <AlertTriangle className="w-5 h-5 text-amber-600 mt-0.5" />}
          <div>
            <div className="text-sm font-bold">
              {ollamaStatus?.online ? `Local Ollama Online (${ollamaStatus.host})` : `Ollama Not Running at ${ollamaStatus?.host || form.ollama_host}`}
            </div>
            <div className="text-xs mt-0.5">
              {ollamaStatus?.online ? `Models: ${detectedModels.join(", ") || "None"}` : "Offline deterministic rule engine active. Start Ollama anytime for full local LLM generation."}
            </div>
          </div>
        </div>
        <button onClick={loadAll} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 shrink-0">
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      {/* Offline Station License Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <KeyRound className="w-4 h-4 text-indigo-600" />
            Subscription & Offline Station License
          </div>
          <span className={`px-2.5 py-0.5 rounded-full text-xs font-bold ${licenseStatus?.active ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"}`}>
            {licenseStatus?.active ? `Active · ${licenseStatus.plan_tier}` : licenseStatus?.billing_enforced ? "License Required" : "Unlocked / Trial Mode"}
          </span>
        </div>

        {licenseStatus?.active && (
          <div className="p-3 rounded-xl bg-emerald-50/70 border border-emerald-200 text-xs text-emerald-950 grid grid-cols-1 sm:grid-cols-3 gap-2">
            <div><strong>Station:</strong> {licenseStatus.station_name}</div>
            <div><strong>Max Officers:</strong> {licenseStatus.max_officers}</div>
            <div><strong>Expires:</strong> {licenseStatus.expires_at?.slice(0, 10)}</div>
          </div>
        )}

        <form onSubmit={handleActivateLicense} className="flex flex-col sm:flex-row gap-2">
          <input
            required
            value={licenseInput}
            onChange={(e) => setLicenseInput(e.target.value)}
            placeholder="Paste signed offline license key (DD-LIC-...)"
            className="flex-1 px-3.5 py-2 text-xs font-mono rounded-xl border border-slate-200"
          />
          <button type="submit" className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700">
            Activate Offline License
          </button>
        </form>
        {licenseMsg && <div className="text-xs font-medium text-indigo-700">{licenseMsg}</div>}
      </div>

      {/* Zero-PII Performance Monitoring (Data Engineering) */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Activity className="w-4 h-4 text-blue-600" />
            Zero-PII Performance Monitoring (Data Engineering)
          </div>
          <a href={authDownloadUrl("/api/admin/telemetry/export-csv")} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800">
            <Download className="w-3.5 h-3.5" /> Export Telemetry CSV
          </a>
        </div>
        <p className="text-xs text-slate-500">{telemetry?.pii_guarantee}</p>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
            <div className="text-slate-400">Agent Runs</div>
            <div className="text-xl font-bold text-slate-900 mt-1">{telemetry?.total_events ?? 0}</div>
          </div>
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
            <div className="text-slate-400">Avg Latency</div>
            <div className="text-xl font-bold text-slate-900 mt-1">{telemetry?.avg_latency_ms ?? 0} ms</div>
          </div>
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
            <div className="text-slate-400">Approved Feedback</div>
            <div className="text-xl font-bold text-emerald-700 mt-1">{telemetry?.approved_for_training_count ?? 0}</div>
          </div>
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
            <div className="text-slate-400">Rule Pack</div>
            <div className="text-sm font-bold text-slate-800 mt-1.5">{telemetry?.rule_pack_version || "wbp-bnss-2026.1"}</div>
          </div>
        </div>
      </div>

      {/* Ollama & Legal Settings */}
      <form onSubmit={handleSave} className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-5">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900 border-b border-slate-100 pb-3">
          <Cpu className="w-4 h-4 text-blue-600" />
          Local AI & Legal Defaults
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Ollama Host URL</label>
            <input value={form.ollama_host} onChange={(e) => setForm({ ...form, ollama_host: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Default Legal Framework</label>
            <select value={form.default_legal_code} onChange={(e) => setForm({ ...form, default_legal_code: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white">
              <option value="BNSS_2023">BNSS 2023 / BNS</option>
              <option value="CRPC_1973">CrPC 1973 / IPC</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Text Model</label>
            <input value={form.ollama_model} onChange={(e) => setForm({ ...form, ollama_model: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Vision OCR Model</label>
            <input value={form.ollama_vision_model} onChange={(e) => setForm({ ...form, ollama_vision_model: e.target.value })} className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200" />
          </div>
        </div>
        <div className="flex items-center justify-between pt-2 border-t border-slate-100">
          <span className="text-xs text-emerald-700 font-medium">{savedMsg}</span>
          <button type="submit" disabled={saving} className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700">
            <Save className="w-4 h-4" />
            {saving ? "Saving..." : "Save Settings"}
          </button>
        </div>
      </form>
    </div>
  );
}

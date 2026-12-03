import React, { useState } from "react";
import { Shield, Lock, Cloud, WifiOff, ArrowRight, AlertCircle } from "lucide-react";
import { api, setAuthSession } from "../api";

export default function AuthScreen({ sysInfo, onAuthenticated }) {
  const [mode, setMode] = useState("login"); // login | register
  const [mobile, setMobile] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [station, setStation] = useState("CYBER CRIME P.S, Jhargram");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const isOffline = sysInfo?.deployment_mode !== "DEMO_CLOUD";

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res =
        mode === "login"
          ? await api.login({ mobile_number: mobile.trim(), password })
          : await api.register({
              mobile_number: mobile.trim(),
              password,
              name: name.trim() || undefined,
              station: station.trim() || undefined,
            });
      setAuthSession(res.access_token, {
        user_id: res.user_id,
        mobile_number: res.mobile_number,
        name: res.name,
        station: res.station,
      });
      onAuthenticated();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-navy-950 flex items-center justify-center p-4 relative overflow-hidden">
      <div className="absolute inset-0 bg-gradient-to-br from-blue-900/20 via-navy-950 to-indigo-950/30 pointer-events-none" />
      <div className="w-full max-w-md bg-white rounded-3xl shadow-2xl border border-slate-200 p-8 relative z-10 space-y-6">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-blue-600 to-indigo-700 flex items-center justify-center shadow-lg">
              <Shield className="w-6 h-6 text-white" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Digital Diary AI</h1>
              <p className="text-xs text-slate-500">Trainable 7-Stage Case Diary Agent</p>
            </div>
          </div>
          <span
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold ${
              isOffline
                ? "bg-emerald-100 text-emerald-800"
                : "bg-blue-100 text-blue-800"
            }`}
          >
            {isOffline ? <WifiOff className="w-3 h-3" /> : <Cloud className="w-3 h-3" />}
            {isOffline ? "OFFLINE MODE" : "DEMO CLOUD"}
          </span>
        </div>

        <div className="flex bg-slate-100 p-1 rounded-xl text-xs font-semibold">
          <button
            type="button"
            onClick={() => setMode("login")}
            className={`flex-1 py-2 rounded-lg transition ${
              mode === "login" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500"
            }`}
          >
            Officer Sign In
          </button>
          <button
            type="button"
            onClick={() => setMode("register")}
            className={`flex-1 py-2 rounded-lg transition ${
              mode === "register" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500"
            }`}
          >
            Register Officer
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <>
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Officer Name & Rank
                </label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. SI Anirban Sen"
                  className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Police Station
                </label>
                <input
                  value={station}
                  onChange={(e) => setStation(e.target.value)}
                  placeholder="e.g. CYBER CRIME P.S, Jhargram"
                  className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                />
              </div>
            </>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              Official Mobile Number *
            </label>
            <input
              required
              value={mobile}
              onChange={(e) => setMobile(e.target.value)}
              placeholder="10-digit mobile number"
              className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              Password *
            </label>
            <input
              required
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter password"
              className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full inline-flex items-center justify-center gap-2 py-3 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 shadow-sm transition disabled:opacity-60"
          >
            <Lock className="w-4 h-4" />
            <span>
              {loading
                ? "Authenticating..."
                : mode === "login"
                ? "Sign In to Case Workspace"
                : "Create Officer Account"}
            </span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </form>

        <p className="text-[11px] text-center text-slate-400 leading-relaxed">
          {isOffline
            ? "Air-Gapped Station Security: All case files and AI processing stay strictly inside your Police Station network."
            : "Demo Cloud Environment: Do not upload confidential live case files during online demos."}
        </p>
      </div>
    </div>
  );
}

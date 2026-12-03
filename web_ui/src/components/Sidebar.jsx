import React from "react";
import {
  Shield,
  LayoutDashboard,
  FilePlus2,
  BrainCircuit,
  Settings,
  Cpu,
  Scale,
  LogOut,
  WifiOff,
  Cloud,
} from "lucide-react";

export default function Sidebar({
  activeView,
  onNavigate,
  ollamaStatus,
  legalCode,
  deploymentMode,
  user,
  onLogout,
}) {
  const navItems = [
    { id: "dashboard", label: "Case Command", icon: LayoutDashboard },
    { id: "scan-fir", label: "Scan & Lodge FIR", icon: FilePlus2 },
    { id: "training", label: "Agent Training Studio", icon: BrainCircuit },
    { id: "settings", label: "Ollama, License & Stats", icon: Settings },
  ];

  const isOnline = ollamaStatus?.online;
  const isOfflineMode = deploymentMode !== "DEMO_CLOUD";

  return (
    <aside className="w-64 shrink-0 bg-navy-950 text-slate-200 flex flex-col border-r border-slate-800/80 min-h-screen">
      <div className="px-5 py-5 border-b border-slate-800/80 flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-blue-900/40">
          <Shield className="w-5 h-5 text-white" />
        </div>
        <div className="min-w-0">
          <div className="font-semibold text-sm tracking-tight text-white truncate">
            Digital Diary AI
          </div>
          <div className="text-[11px] text-slate-400 truncate">
            {user?.name || user?.mobile_number || "Officer Session"}
          </div>
        </div>
      </div>

      <nav className="flex-1 px-3 py-4 space-y-1">
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = activeView === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onNavigate(item.id)}
              className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition-all ${
                active
                  ? "bg-blue-600 text-white shadow-md shadow-blue-950/60"
                  : "text-slate-300 hover:bg-slate-800/70 hover:text-white"
              }`}
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="p-3.5 space-y-2.5 border-t border-slate-800/80">
        <div className="px-3 py-2 rounded-xl bg-slate-900/90 border border-slate-800 flex items-center justify-between text-xs">
          <span className="text-slate-400 flex items-center gap-1.5">
            {isOfflineMode ? (
              <WifiOff className="w-3.5 h-3.5 text-emerald-400" />
            ) : (
              <Cloud className="w-3.5 h-3.5 text-blue-400" />
            )}
            Security Mode
          </span>
          <span
            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
              isOfflineMode
                ? "bg-emerald-500/20 text-emerald-300"
                : "bg-blue-500/20 text-blue-300"
            }`}
          >
            {isOfflineMode ? "OFFLINE" : "DEMO CLOUD"}
          </span>
        </div>

        <div className="px-3 py-2 rounded-xl bg-slate-900/90 border border-slate-800">
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-400 flex items-center gap-1.5">
              <Scale className="w-3.5 h-3.5 text-amber-400" />
              Framework
            </span>
            <span className="font-semibold text-amber-300">
              {legalCode === "CRPC_1973" ? "CrPC / IPC" : "BNSS 2023"}
            </span>
          </div>
        </div>

        <button
          onClick={() => onNavigate("settings")}
          className="w-full text-left px-3 py-2 rounded-xl bg-slate-900/90 border border-slate-800 hover:border-slate-700 transition"
        >
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-400 flex items-center gap-1.5">
              <Cpu className="w-3.5 h-3.5 text-blue-400" />
              Local Ollama
            </span>
            <span
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                isOnline
                  ? "bg-emerald-500/20 text-emerald-300"
                  : "bg-amber-500/15 text-amber-300"
              }`}
            >
              {isOnline ? "Online" : "Rule Engine"}
            </span>
          </div>
        </button>

        <button
          onClick={onLogout}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-xl border border-slate-800 text-xs font-semibold text-slate-300 hover:bg-slate-800 hover:text-white transition"
        >
          <LogOut className="w-3.5 h-3.5" />
          Sign Out
        </button>
      </div>
    </aside>
  );
}

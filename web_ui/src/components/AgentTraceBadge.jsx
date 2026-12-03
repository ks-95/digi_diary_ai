import React from "react";
import { Cpu, BookOpenCheck, CheckCircle2 } from "lucide-react";

export default function AgentTraceBadge({ trace }) {
  if (!trace || !trace.skill_key) return null;
  const isOllama = trace.execution_mode === "ollama";

  return (
    <div className="rounded-xl border border-slate-200 bg-gradient-to-r from-slate-50 to-blue-50/50 px-3.5 py-2.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium text-slate-700">
          <Cpu className="w-3.5 h-3.5 text-blue-600" />
          <span>Agent Trace:</span>
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
              isOllama
                ? "bg-emerald-100 text-emerald-800"
                : "bg-amber-100 text-amber-800"
            }`}
          >
            {isOllama ? `Ollama (${trace.model_used})` : `${trace.execution_mode || "Rule Engine"} (${trace.model_used || "deterministic"})`}
          </span>
        </div>
        <div className="flex items-center gap-3 text-slate-500">
          <span className="flex items-center gap-1">
            <BookOpenCheck className="w-3.5 h-3.5 text-indigo-500" />
            {trace.rules_applied ?? 0} rules applied
          </span>
          {trace.exemplars_recalled?.length > 0 && (
            <span className="hidden sm:inline text-slate-500">
              Exemplar: {trace.exemplars_recalled[0]}
            </span>
          )}
        </div>
      </div>
      {trace.steps?.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-2">
          {trace.steps.map((s, idx) => (
            <span
              key={idx}
              className="inline-flex items-center gap-1 text-[11px] text-slate-600 bg-white border border-slate-200 rounded-md px-2 py-0.5"
            >
              <CheckCircle2 className="w-3 h-3 text-emerald-500" />
              {s}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

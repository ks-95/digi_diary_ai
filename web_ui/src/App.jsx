import React, { Suspense, lazy, useEffect, useState } from "react";
import Sidebar from "./components/Sidebar";
import AuthScreen from "./pages/AuthScreen";
import Dashboard from "./pages/Dashboard";
import { api, clearAuthSession, getStoredToken, getStoredUser } from "./api";

const FirScanner = lazy(() => import("./pages/FirScanner"));
const CaseWorkspace = lazy(() => import("./pages/CaseWorkspace"));
const TrainingStudio = lazy(() => import("./pages/TrainingStudio"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));

export default function App() {
  const [sysInfo, setSysInfo] = useState({ deployment_mode: "STATION_OFFLINE", app_version: "2.0.0" });
  const [authed, setAuthed] = useState(Boolean(getStoredToken()));
  const [user, setUser] = useState(getStoredUser());
  const [view, setView] = useState("dashboard");
  const [activeCaseId, setActiveCaseId] = useState(null);
  const [trainingSkill, setTrainingSkill] = useState("fir_analysis");
  const [dashboardData, setDashboardData] = useState(null);
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(false);

  const handleLogout = () => {
    clearAuthSession();
    setAuthed(false);
    setUser(null);
    setDashboardData(null);
  };

  const refreshGlobal = async () => {
    if (!getStoredToken()) return;
    setLoading(true);
    try {
      const [me, dash, cfg] = await Promise.all([
        api.getMe(),
        api.getDashboard(),
        api.getSettings(),
      ]);
      setUser(me);
      setDashboardData(dash);
      setSettings(cfg);
    } catch (err) {
      if (err.status === 401) {
        handleLogout();
      } else if (err.status === 402) {
        setView("settings");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    api.getSystemVersion().then(setSysInfo).catch(() => {});
  }, []);

  useEffect(() => {
    if (authed) {
      refreshGlobal();
    }
  }, [authed]);

  if (!authed) {
    return (
      <AuthScreen
        sysInfo={sysInfo}
        onAuthenticated={() => {
          setUser(getStoredUser());
          setAuthed(true);
        }}
      />
    );
  }

  const handleCreateDemoCase = async () => {
    const suffix = Math.floor(100 + Math.random() * 899);
    const created = await api.createCase({
      crime_number: `CYBER/${suffix}/2026`,
      fir_number: `00${suffix}/2026`,
      fir_date: "19/05/2026",
      fir_time: "17:05 hrs",
      police_station: user?.station || "CYBER CRIME P.S",
      district: "JHARGRAM P D",
      legal_code: settings?.default_legal_code || "BNSS_2023",
      gde_reference: `GDE No. 00${suffix % 99} dtd 19/05/2026`,
      place_of_occurrence: "Cyber space",
      complainant_name: "Arindam Roy",
      complainant_father: "Late Subhash Roy",
      complainant_phone: "9000011122",
      complainant_address: "Samplepur, Jhargram, West Bengal",
      offense_sections: ["318(4) BNS", "319(2) BNS", "61(2) BNS", "66D IT Act"],
      accused_profiles: [{ name: "Unknown miscreants", status: "AT_LARGE", sections: [] }],
      financial_artifacts: {
        defrauded_amount: "Rs. 12,40,000/-",
        ncrp_ack_no: "33205260099999",
        victim_accounts: ["30000001234"],
        beneficiary_accounts: ["5955307509"],
        suspect_mobiles: ["9800011122"],
        suspect_imeis: [],
      },
      complaint_summary:
        "Written complaint received alleging fraudulent debit of Rs. 12,40,000/- on pretext of fake online trading investment. NCRP Ack No. 33205260099999.",
      io_name: user?.name || settings?.default_io_name || "SI Investigation Officer",
      oc_name: "Inspector-in-Charge",
      auto_draft_first_cd: true,
    });
    await refreshGlobal();
    setActiveCaseId(created.case.case_id);
    setView("case");
  };

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <Sidebar
        activeView={view === "case" ? "dashboard" : view}
        onNavigate={(target, skillKey = null) => {
          if (skillKey) setTrainingSkill(skillKey);
          setView(target);
        }}
        ollamaStatus={dashboardData?.ollama_status}
        legalCode={settings?.default_legal_code || "BNSS_2023"}
        deploymentMode={sysInfo?.deployment_mode}
        user={user}
        onLogout={handleLogout}
      />

      <main className="flex-1 min-w-0 p-6 lg:p-8 overflow-y-auto">
        <Suspense
          fallback={
            <div className="max-w-4xl mx-auto py-16 text-center text-sm text-slate-500">
              Loading module...
            </div>
          }
        >
          {view === "dashboard" && (
            <Dashboard
              data={dashboardData}
              loading={loading}
              onRefresh={refreshGlobal}
              onOpenCase={(id) => {
                setActiveCaseId(id);
                setView("case");
              }}
              onNavigate={(target, skillKey = null) => {
                if (skillKey) setTrainingSkill(skillKey);
                setView(target);
              }}
              onCreateDemoCase={handleCreateDemoCase}
            />
          )}
          {view === "scan-fir" && (
            <FirScanner
              defaultSettings={settings}
              user={user}
              onCaseCreated={(id) => {
                refreshGlobal();
                setActiveCaseId(id);
                setView("case");
              }}
            />
          )}
          {view === "case" && activeCaseId && (
            <CaseWorkspace
              caseId={activeCaseId}
              onBack={() => {
                refreshGlobal();
                setView("dashboard");
              }}
              onGlobalRefresh={refreshGlobal}
            />
          )}
          {view === "training" && <TrainingStudio initialSkill={trainingSkill} />}
          {view === "settings" && <SettingsPage onSettingsUpdated={refreshGlobal} />}
        </Suspense>
      </main>
    </div>
  );
}

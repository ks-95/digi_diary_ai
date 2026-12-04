export const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

function apiUrl(path) {
  if (!path) return API_BASE || "/";
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

const TOKEN_KEY = "dd_auth_token";
const USER_KEY = "dd_auth_user";

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function getStoredUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || "null");
  } catch {
    return null;
  }
}

export function setAuthSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearAuthSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function authDownloadUrl(path) {
  const token = getStoredToken();
  const sep = path.includes("?") ? "&" : "?";
  return apiUrl(`${path}${sep}token=${encodeURIComponent(token)}`);
}

async function request(path, options = {}) {
  const token = getStoredToken();
  const headers = { ...(options.headers || {}) };
  if (token && !headers.Authorization) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(apiUrl(path), { ...options, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") {
        msg = data.detail;
      } else if (data.detail?.message) {
        msg = data.detail.message;
      } else if (data.message) {
        msg = data.message;
      }
    } catch {
      msg = await res.text();
    }
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) return res.json();
  return res;
}

export const api = {
  getSystemVersion: () => request("/api/system/version"),
  login: (data) =>
    request("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  register: (data) =>
    request("/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  getMe: () => request("/auth/me"),

  getDashboard: () => request("/api/dashboard/stats"),
  getOllamaStatus: () => request("/api/ollama/status"),
  getSettings: () => request("/api/settings"),
  updateSettings: (data) =>
    request("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  getLicenseStatus: () => request("/billing/license/status"),
  activateLicense: (license_key) =>
    request("/billing/license/activate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ license_key }),
    }),
  getSubscriptionMe: () => request("/billing/me"),
  getTelemetrySummary: () => request("/api/admin/telemetry/summary"),
  generateStationLicense: (data, adminKey) =>
    request("/api/admin/license/generate", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(adminKey ? { "X-Admin-Key": adminKey } : {}),
      },
      body: JSON.stringify(data),
    }),

  scanFir: (formData) => request("/api/cases/scan-fir", { method: "POST", body: formData }),
  createCase: (data) =>
    request("/api/cases", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  getCase: (id) => request(`/api/cases/${id}`),
  updateCase: (id, data) =>
    request(`/api/cases/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  listDiaries: (caseId) => request(`/api/cases/${caseId}/diaries`),
  generateFirstCd: (caseId, data) =>
    request(`/api/cases/${caseId}/diaries/generate-first`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  generateNextCd: (caseId, formData) =>
    request(`/api/cases/${caseId}/diaries/generate-next`, { method: "POST", body: formData }),
  createManualDiary: (caseId, data) =>
    request(`/api/cases/${caseId}/diaries/manual`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  generateNilCd: (caseId, data) =>
    request(`/api/cases/${caseId}/diaries/generate-nil`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  updateDiary: (caseId, diaryId, data) =>
    request(`/api/cases/${caseId}/diaries/${diaryId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  listSeizures: (caseId) => request(`/api/cases/${caseId}/seizures`),
  generateSeizure: (caseId, data) =>
    request(`/api/cases/${caseId}/seizures/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  listStatements: (caseId) => request(`/api/cases/${caseId}/statements`),
  generateStatement: (caseId, data) =>
    request(`/api/cases/${caseId}/statements/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  getChargesheetReadiness: (caseId) => request(`/api/cases/${caseId}/chargesheet/readiness`),
  compileChargesheet: (caseId) =>
    request(`/api/cases/${caseId}/chargesheet/compile`, { method: "POST" }),
  saveChargesheet: (caseId, data) =>
    request(`/api/cases/${caseId}/chargesheet`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  getTrainingOverview: () => request("/api/training/overview"),
  uploadTrainingSample: (formData) =>
    request("/api/training/upload", { method: "POST", body: formData }),
  learnFromDraft: (data) =>
    request("/api/training/learn-from-draft", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  listRules: (skillKey) =>
    request(`/api/training/rules${skillKey ? `?skill_key=${skillKey}` : ""}`),
  createRule: (data) =>
    request("/api/training/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  updateRule: (ruleId, data) =>
    request(`/api/training/rules/${ruleId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  deleteRule: (ruleId) => request(`/api/training/rules/${ruleId}`, { method: "DELETE" }),
  listExamples: (skillKey) =>
    request(`/api/training/examples${skillKey ? `?skill_key=${skillKey}` : ""}`),
  deleteExample: (exId) => request(`/api/training/examples/${exId}`, { method: "DELETE" }),
  testSkill: (data) =>
    request("/api/training/test-skill", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
};

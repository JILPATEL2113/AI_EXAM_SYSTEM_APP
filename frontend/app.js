/* ExamAI — Vanilla JS Frontend SPA */
(() => {
  "use strict";

  const state = {
    token: localStorage.getItem("examai_token") || "",
    user: null,
    aiMode: "local_nlp",
    route: "dashboard",
    exams: [],
    builder: {
      title: "",
      subject: "Python",
      difficulty: "Intermediate",
      duration_minutes: 15,
      passing_score: 60,
      proctoring_enabled: true,
      is_published: true,
      source_text: "",
      source_filename: "",
      mcq_count: 4,
      short_count: 2,
      questions: [],
      engine: "",
    },
    activeAttempt: null, // { attemptId, exam, questions, index, answers, flagged, startedAt, remainingSec, timerId, integrity, eventCount, proctorCleanup }
  };

  // -------------------------------------------------------------------------
  // Utilities
  // -------------------------------------------------------------------------
  const $ = (sel) => document.querySelector(sel);
  const esc = (str) =>
    String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  function toast(message, kind = "info") {
    const stack = $("#toast-container");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, 3400);
  }

  function formatDuration(seconds) {
    const s = Math.max(0, Math.floor(seconds || 0));
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso.replace(" ", "T") + (iso.endsWith("Z") ? "" : "Z"));
    if (isNaN(d)) return iso;
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
    if (!(options.body instanceof FormData) && options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(path, { ...options, headers });
    let data = {};
    try {
      data = await res.json();
    } catch {
      data = {};
    }
    if (res.status === 401 && path !== "/api/auth/login") {
      signOut(false);
      throw new Error(data.detail || "Session expired. Please sign in again.");
    }
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  }

  async function downloadFile(path, fallbackName = "download") {
    try {
      const headers = {};
      if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
      const res = await fetch(path, { headers });
      if (res.status === 401) {
        signOut(false);
        throw new Error("Session expired. Please sign in again.");
      }
      if (!res.ok) {
        let msg = `Download failed (${res.status})`;
        try { const err = await res.json(); msg = err.detail || msg; } catch {}
        throw new Error(msg);
      }
      const disp = res.headers.get("Content-Disposition") || "";
      const match = disp.match(/filename="?([^";]+)"?/i);
      const filename = match ? match[1] : fallbackName;
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      toast(`Downloaded ${filename}`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function svgRing(pct, color = "var(--primary)", label = "Score") {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    const r = 42;
    const c = 2 * Math.PI * r;
    const offset = c - (clamped / 100) * c;
    return `
      <div class="ring-box">
        <svg class="ring-svg" width="104" height="104" viewBox="0 0 104 104">
          <circle cx="52" cy="52" r="${r}" fill="none" stroke="var(--surface-2)" stroke-width="10"/>
          <circle cx="52" cy="52" r="${r}" fill="none" stroke="${color}" stroke-width="10"
            stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${offset}"
            transform="rotate(-90 52 52)"/>
          <text x="52" y="58" text-anchor="middle">${Math.round(clamped)}%</text>
        </svg>
        <div class="ring-label">${esc(label)}</div>
      </div>`;
  }

  function barColor(pct) {
    if (pct >= 75) return "green";
    if (pct >= 50) return "amber";
    return "red";
  }

  function showModal(html) {
    const root = $("#modal-root");
    root.innerHTML = `<div class="modal-card">${html}</div>`;
    root.classList.remove("hidden");
  }

  function closeModal() {
    $("#modal-root").classList.add("hidden");
    $("#modal-root").innerHTML = "";
  }

  function updateAIBadge(mode) {
    state.aiMode = mode || "local_nlp";
    const pill = $("#ai-mode-badge");
    const txt = $("#ai-mode-text");
    if (!pill || !txt) return;
    if (state.aiMode === "gemini") {
      pill.classList.add("gemini");
      txt.textContent = "Gemini AI Connected";
    } else {
      pill.classList.remove("gemini");
      txt.textContent = "Local NLP Engine";
    }
  }

  // -------------------------------------------------------------------------
  // Theme
  // -------------------------------------------------------------------------
  function applyTheme(theme) {
    const dark = theme === "dark";
    document.body.classList.toggle("dark", dark);
    localStorage.setItem("examai_theme", dark ? "dark" : "light");
    const label = $("#theme-label");
    if (label) label.textContent = dark ? "Light" : "Dark";
  }

  // -------------------------------------------------------------------------
  // Auth
  // -------------------------------------------------------------------------
  function switchAuthTab(tab) {
    $("#tab-login").classList.toggle("active", tab === "login");
    $("#tab-register").classList.toggle("active", tab === "register");
    $("#login-form").classList.toggle("hidden", tab !== "login");
    $("#register-form").classList.toggle("hidden", tab !== "register");
    $("#auth-error").classList.add("hidden");
  }

  function showAuthError(msg) {
    const box = $("#auth-error");
    box.textContent = msg;
    box.classList.remove("hidden");
  }

  function enterApp(user, token, aiMode) {
    if (token) {
      state.token = token;
      localStorage.setItem("examai_token", token);
    }
    state.user = user;
    updateAIBadge(aiMode || state.aiMode);
    $("#auth-view").classList.add("hidden");
    $("#app-shell").classList.remove("hidden");

    $("#user-name").textContent = user.name;
    $("#user-email").textContent = user.email;
    $("#user-avatar").textContent = (user.name || "U").trim().charAt(0).toUpperCase();
    $("#sidebar-role-tag").textContent = user.role === "instructor" ? "Instructor Studio" : "Student Portal";

    renderNav();
    navigate("dashboard");
  }

  function signOut(notify = true) {
    cleanupProctoring();
    if (state.activeAttempt?.timerId) clearInterval(state.activeAttempt.timerId);
    state.activeAttempt = null;
    $("#exam-runner").classList.add("hidden");
    state.token = "";
    state.user = null;
    localStorage.removeItem("examai_token");
    $("#app-shell").classList.add("hidden");
    $("#auth-view").classList.remove("hidden");
    if (notify) toast("Signed out.");
  }

  async function doLogin(email, password) {
    $("#auth-error").classList.add("hidden");
    const btn = $("#login-submit");
    btn.disabled = true;
    try {
      const data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      const health = await api("/api/health").catch(() => ({ ai_mode: "local_nlp" }));
      enterApp(data.user, data.token, health.ai_mode);
      toast(`Welcome back, ${data.user.name}!`, "success");
    } catch (err) {
      showAuthError(err.message);
    } finally {
      btn.disabled = false;
    }
  }

  // -------------------------------------------------------------------------
  // Navigation
  // -------------------------------------------------------------------------
  const ICONS = {
    dashboard: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/></svg>`,
    exams: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 01-2 2H5a2 2 0 01-2-2V5a2 2 0 012-2h11"/></svg>`,
    builder: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2l2.4 7.4H22l-6.2 4.5 2.4 7.4L12 16.8l-6.2 4.5 2.4-7.4L2 9.4h7.6z"/></svg>`,
    results: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3v18h18"/><path d="M7 14l4-4 4 4 5-6"/></svg>`,
    users: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 00-3-3.87"/><path d="M16 3.13a4 4 0 010 7.75"/></svg>`,
    settings: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z"/></svg>`,
  };

  function getNavItems() {
    if (state.user?.role === "instructor") {
      return [
        { id: "dashboard", label: "Dashboard", icon: ICONS.dashboard },
        { id: "exams", label: "Manage Exams", icon: ICONS.exams },
        { id: "builder", label: "AI Exam Builder", icon: ICONS.builder },
        { id: "results", label: "Submissions", icon: ICONS.results },
        { id: "users", label: "Manage Users", icon: ICONS.users },
        { id: "settings", label: "AI Engine Settings", icon: ICONS.settings },
      ];
    }
    return [
      { id: "dashboard", label: "Dashboard", icon: ICONS.dashboard },
      { id: "exams", label: "Available Exams", icon: ICONS.exams },
      { id: "results", label: "My Results", icon: ICONS.results },
    ];
  }

  function renderNav() {
    const items = getNavItems();
    $("#nav-list").innerHTML = items
      .map(
        (it) =>
          `<button class="nav-item ${state.route === it.id ? "active" : ""}" data-nav="${it.id}">
            ${it.icon}<span>${esc(it.label)}</span>
          </button>`
      )
      .join("");

    $("#nav-list").querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#sidebar").classList.remove("open");
        navigate(btn.dataset.nav);
      });
    });
  }

  function setHeader(title, subtitle, actionsHtml = "") {
    $("#page-title").textContent = title;
    $("#page-subtitle").textContent = subtitle;
    $("#topbar-actions").innerHTML = actionsHtml;
  }

  async function navigate(route, payload = null) {
    const isInst = state.user?.role === "instructor";
    if (!isInst && ["builder", "users", "settings"].includes(route)) {
      route = "dashboard";
    }
    state.route = route;
    renderNav();
    const area = $("#content-area");
    area.innerHTML = `<div class="card"><div style="color:var(--text-soft)">Loading...</div></div>`;
    try {
      if (route === "dashboard") await renderDashboard();
      else if (route === "exams") await renderExams();
      else if (route === "builder") renderBuilder();
      else if (route === "results") await renderAttemptsList(payload);
      else if (route === "users") await renderUsers();
      else if (route === "report" && payload) await renderAttemptReport(payload);
      else if (route === "settings") await renderAISettings();
    } catch (err) {
      area.innerHTML = `<div class="card"><div class="inline-alert error">${esc(err.message)}</div></div>`;
    }
  }

  // -------------------------------------------------------------------------
  // View: Dashboard
  // -------------------------------------------------------------------------
  async function renderDashboard() {
    const isInst = state.user.role === "instructor";
    const data = await api("/api/analytics/overview");
    updateAIBadge(data.ai_mode);
    const k = data.kpis;

    setHeader(
      "Dashboard",
      isInst ? "Monitor exams, AI grading accuracy, and proctoring integrity" : "Track your exam progress, scores, and readiness",
      isInst
        ? `<button class="btn btn-primary btn-sm" id="dash-new-exam">+ AI Exam Builder</button>`
        : `<button class="btn btn-primary btn-sm" id="dash-browse-exams">Browse Exams</button>`
    );

    if (isInst) {
      $("#dash-new-exam")?.addEventListener("click", () => navigate("builder"));
      const perfBars = (data.exam_performance || [])
        .map((e) => {
          const score = Number(e.avg_score || 0);
          return `
            <div class="bar-item">
              <div class="bar-head">
                <span>${esc(e.title)} <span class="badge badge-neutral">${e.attempts} attempt${e.attempts === 1 ? "" : "s"}</span></span>
                <span>${score}% avg · ${e.avg_integrity}% integrity</span>
              </div>
              <div class="bar-track"><div class="bar-fill ${barColor(score)}" style="width:${score}%"></div></div>
            </div>`;
        })
        .join("");

      $("#content-area").innerHTML = `
        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">Total Exams</div>
            <div class="kpi-value">${k.total_exams}</div>
            <div class="kpi-sub">${k.total_students} registered students</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Submitted Attempts</div>
            <div class="kpi-value">${k.total_attempts}</div>
            <div class="kpi-sub">${k.pass_rate}% overall pass rate</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Average Score</div>
            <div class="kpi-value">${k.avg_score}%</div>
            <div class="kpi-sub">AI-graded MCQs & essays</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Avg Integrity</div>
            <div class="kpi-value">${k.avg_integrity}%</div>
            <div class="kpi-sub">${k.flagged_attempts} flagged attempt${k.flagged_attempts === 1 ? "" : "s"}</div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3 class="card-title">Exam Performance Overview</h3>
            <button class="btn btn-ghost btn-sm" id="dash-view-subs">View All Submissions</button>
          </div>
          ${perfBars ? `<div class="bar-list">${perfBars}</div>` : `<div class="empty-state">No exam data yet. Create an exam to begin.</div>`}
        </div>`;
      $("#dash-view-subs")?.addEventListener("click", () => navigate("results"));
    } else {
      $("#dash-browse-exams")?.addEventListener("click", () => navigate("exams"));
      const rows = (data.recent_results || [])
        .map(
          (r) => `
            <tr>
              <td><strong>${esc(r.title)}</strong><div style="font-size:12px;color:var(--text-soft)">${esc(r.subject)}</div></td>
              <td><strong>${r.percentage}%</strong></td>
              <td><span class="badge ${r.passed ? "badge-green" : "badge-red"}">${r.passed ? "Passed" : "Needs Review"}</span></td>
              <td><span class="badge ${r.integrity_score >= 85 ? "badge-green" : "badge-amber"}">${r.integrity_score}%</span></td>
              <td>${formatDate(r.submitted_at)}</td>
              <td style="white-space:nowrap">
                <button class="btn btn-ghost btn-xs" data-open-report="${r.id}">View Report</button>
                <button class="btn btn-primary btn-xs" data-dl-report="${r.id}">Download</button>
              </td>
            </tr>`
        )
        .join("");

      $("#content-area").innerHTML = `
        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">Available Exams</div>
            <div class="kpi-value">${k.available_exams}</div>
            <div class="kpi-sub">Ready to attempt anytime</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Completed</div>
            <div class="kpi-value">${k.completed_attempts}</div>
            <div class="kpi-sub">${k.pass_rate}% pass rate</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Average Score</div>
            <div class="kpi-value">${k.avg_score}%</div>
            <div class="kpi-sub">Best: ${k.best_score}%</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Avg Integrity</div>
            <div class="kpi-value">${k.avg_integrity}%</div>
            <div class="kpi-sub">Proctoring score average</div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3 class="card-title">Recent Results</h3>
            <button class="btn btn-ghost btn-sm" id="dash-take-exam">Take an Exam</button>
          </div>
          ${
            rows
              ? `<div class="table-wrap"><table class="data-table">
                  <thead><tr><th>Exam</th><th>Score</th><th>Status</th><th>Integrity</th><th>Submitted</th><th></th></tr></thead>
                  <tbody>${rows}</tbody>
                </table></div>`
              : `<div class="empty-state">
                  <div>You haven't completed any exams yet.</div>
                  <button class="btn btn-primary btn-sm" id="empty-start-btn">Explore Available Exams</button>
                </div>`
          }
        </div>`;
      $("#dash-take-exam")?.addEventListener("click", () => navigate("exams"));
      $("#empty-start-btn")?.addEventListener("click", () => navigate("exams"));
      $("#content-area").querySelectorAll("[data-open-report]").forEach((btn) => {
        btn.addEventListener("click", () => navigate("report", Number(btn.dataset.openReport)));
      });
      $("#content-area").querySelectorAll("[data-dl-report]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const rid = Number(btn.dataset.dlReport);
          downloadFile(`/api/attempts/${rid}/export?format=html`, `report_${rid}.html`);
        });
      });
    }
  }

  // -------------------------------------------------------------------------
  // View: Exams List
  // -------------------------------------------------------------------------
  async function renderExams() {
    const isInst = state.user.role === "instructor";
    const data = await api("/api/exams");
    state.exams = data.exams || [];

    setHeader(
      isInst ? "Manage Exams" : "Available Exams",
      isInst ? "Publish, toggle proctoring, preview, or delete exams" : "Select an exam to view rules and begin your timed session",
      isInst ? `<button class="btn btn-primary btn-sm" id="exams-new-btn">+ Create with AI</button>` : ""
    );
    $("#exams-new-btn")?.addEventListener("click", () => navigate("builder"));

    if (!state.exams.length) {
      $("#content-area").innerHTML = `<div class="card"><div class="empty-state">No exams found.</div></div>`;
      return;
    }

    const cards = state.exams
      .map((ex) => {
        const diffClass = ex.difficulty === "Beginner" ? "badge-green" : ex.difficulty === "Advanced" ? "badge-red" : "badge-amber";
        const statusBadge = isInst
          ? `<span class="badge ${ex.is_published ? "badge-green" : "badge-neutral"}">${ex.is_published ? "Published" : "Draft"}</span>`
          : ex.best_score != null
            ? `<span class="badge badge-indigo">Best: ${ex.best_score}%</span>`
            : `<span class="badge badge-neutral">Not Attempted</span>`;

        const actions = isInst
          ? `<button class="btn btn-primary btn-sm" data-start-exam="${ex.id}">Preview</button>
             <button class="btn btn-ghost btn-sm" data-dl-exam="${ex.id}">Download</button>
             <button class="btn btn-ghost btn-sm" data-toggle-pub="${ex.id}" data-pub="${ex.is_published ? 1 : 0}">${ex.is_published ? "Unpublish" : "Publish"}</button>
             <button class="btn btn-danger-outline btn-sm" data-del-exam="${ex.id}">Delete</button>`
          : `<button class="btn btn-primary btn-sm" data-start-exam="${ex.id}">${ex.my_attempts ? "Retake Exam" : "Start Exam"}</button>`;

        const extraStat = isInst
          ? `<span>${ex.attempt_count || 0} submissions${ex.avg_score != null ? ` · ${ex.avg_score}% avg` : ""}</span>`
          : `<span>Pass: ${ex.passing_score}%</span>`;

        return `
          <article class="exam-card">
            <div>
              <div class="exam-card-top">
                <span class="badge badge-indigo">${esc(ex.subject)}</span>
                <div style="display:flex;gap:6px;flex-wrap:wrap">
                  <span class="badge ${diffClass}">${esc(ex.difficulty)}</span>
                  ${statusBadge}
                </div>
              </div>
              <h3 class="exam-card-title">${esc(ex.title)}</h3>
              <p class="exam-card-desc">${esc(ex.description || "AI-evaluated assessment covering core concepts.")}</p>
            </div>
            <div>
              <div class="exam-meta-row">
                <span>${ex.question_count} questions (${ex.total_points} pts)</span>
                <span>${ex.duration_minutes} mins</span>
                <span>${ex.proctoring_enabled ? "Proctored" : "Open Book"}</span>
                ${extraStat}
              </div>
              <div class="exam-card-actions" style="margin-top:14px">${actions}</div>
            </div>
          </article>`;
      })
      .join("");

    $("#content-area").innerHTML = `<div class="exam-grid">${cards}</div>`;

    $("#content-area").querySelectorAll("[data-start-exam]").forEach((btn) => {
      btn.addEventListener("click", () => openStartModal(Number(btn.dataset.startExam)));
    });
    $("#content-area").querySelectorAll("[data-dl-exam]").forEach((btn) => {
      btn.addEventListener("click", () => openExamDownloadModal(Number(btn.dataset.dlExam)));
    });
    $("#content-area").querySelectorAll("[data-toggle-pub]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.togglePub);
        const currentlyPub = btn.dataset.pub === "1";
        try {
          await api(`/api/exams/${id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_published: !currentlyPub }),
          });
          toast(currentlyPub ? "Exam moved to draft." : "Exam published to students.", "success");
          renderExams();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
    $("#content-area").querySelectorAll("[data-del-exam]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.delExam);
        showModal(`
          <h3 class="card-title">Delete this exam?</h3>
          <p style="margin:0;color:var(--text-muted);font-size:14px">This permanently deletes the exam, its questions, and associated student attempts.</p>
          <div class="modal-actions">
            <button class="btn btn-ghost" id="m-cancel">Cancel</button>
            <button class="btn btn-danger-outline" id="m-confirm">Delete Exam</button>
          </div>
        `);
        $("#m-cancel").addEventListener("click", closeModal);
        $("#m-confirm").addEventListener("click", async () => {
          try {
            await api(`/api/exams/${id}`, { method: "DELETE" });
            closeModal();
            toast("Exam deleted.", "success");
            renderExams();
          } catch (err) {
            toast(err.message, "error");
          }
        });
      });
    });
  }

  function openExamDownloadModal(examId) {
    const ex = state.exams.find((e) => e.id === examId);
    if (!ex) return;
    const isInst = state.user.role === "instructor";
    showModal(`
      <h3 class="card-title">Download: ${esc(ex.title)}</h3>
      <p style="margin:0;color:var(--text-muted);font-size:14px">Choose a format. HTML files open in any browser with a built-in <strong>Print / Save as PDF</strong> button.</p>
      <div style="display:grid;gap:10px">
        <button class="btn btn-primary btn-block" id="dl-q-html">Question Paper (Printable HTML / PDF)</button>
        ${isInst ? `<button class="btn btn-ghost btn-block" id="dl-ak-html">Question Paper + Answer Key (HTML / PDF)</button>` : ""}
        <button class="btn btn-ghost btn-block" id="dl-q-json">Exam Data (JSON${isInst ? " with Answers" : ""})</button>
      </div>
      <div class="modal-actions">
        <button class="btn btn-ghost btn-sm" id="dl-close">Close</button>
      </div>
    `);
    $("#dl-close").addEventListener("click", closeModal);
    $("#dl-q-html").addEventListener("click", () => {
      closeModal();
      downloadFile(`/api/exams/${examId}/export?format=html&include_answers=false`, "question_paper.html");
    });
    $("#dl-ak-html")?.addEventListener("click", () => {
      closeModal();
      downloadFile(`/api/exams/${examId}/export?format=html&include_answers=true`, "answer_key.html");
    });
    $("#dl-q-json").addEventListener("click", () => {
      closeModal();
      downloadFile(`/api/exams/${examId}/export?format=json&include_answers=${isInst ? "true" : "false"}`, "exam.json");
    });
  }

  function openStartModal(examId) {
    const ex = state.exams.find((e) => e.id === examId);
    if (!ex) return;
    showModal(`
      <div>
        <span class="badge badge-indigo">${esc(ex.subject)}</span>
        <h3 style="margin:10px 0 6px;font-size:20px">${esc(ex.title)}</h3>
        <p style="margin:0;color:var(--text-muted);font-size:14px">${esc(ex.description)}</p>
      </div>
      <div class="form-grid-3" style="background:var(--surface-2);padding:12px;border-radius:10px;text-align:center">
        <div><strong style="display:block;font-size:18px">${ex.question_count}</strong><span style="font-size:12px;color:var(--text-soft)">Questions</span></div>
        <div><strong style="display:block;font-size:18px">${ex.duration_minutes}m</strong><span style="font-size:12px;color:var(--text-soft)">Duration</span></div>
        <div><strong style="display:block;font-size:18px">${ex.passing_score}%</strong><span style="font-size:12px;color:var(--text-soft)">Pass Score</span></div>
      </div>
      ${
        ex.proctoring_enabled
          ? `<div class="inline-alert info" style="margin:0">
              <strong>Proctoring Notice:</strong> This exam logs tab switches, window focus loss, copy/paste attempts,
              and fullscreen exits to calculate an Integrity Score. Stay on this tab until you submit.
            </div>`
          : `<div class="inline-alert success" style="margin:0">Open-book mode: proctoring alerts are disabled for this exam.</div>`
      }
      <div class="modal-actions">
        <button class="btn btn-ghost" id="start-cancel">Cancel</button>
        <button class="btn btn-primary" id="start-confirm">Begin Exam Now</button>
      </div>
    `);
    $("#start-cancel").addEventListener("click", closeModal);
    $("#start-confirm").addEventListener("click", async () => {
      const btn = $("#start-confirm");
      btn.disabled = true;
      btn.textContent = "Starting...";
      try {
        const res = await api(`/api/exams/${examId}/start`, { method: "POST" });
        closeModal();
        startExamRunner(res);
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Begin Exam Now";
      }
    });
  }

  // -------------------------------------------------------------------------
  // View: AI Exam Builder (Instructor)
  // -------------------------------------------------------------------------
  function renderBuilder() {
    const b = state.builder;
    setHeader(
      "AI Exam Builder",
      `Generate grounded MCQs and short-answer questions using ${state.aiMode === "gemini" ? "Gemini AI" : "Local NLP Engine"}`,
      `<button class="btn btn-ghost btn-sm" id="b-clear-btn">Reset Draft</button>`
    );

    const questionsHtml = b.questions
      .map((q, idx) => {
        const opts = q.question_type === "mcq"
          ? (q.options || ["", "", "", ""])
              .map(
                (opt, oi) => `
                  <input type="text" data-q-opt="${idx}:${oi}" value="${esc(opt)}" placeholder="Option ${oi + 1}" />`
              )
              .join("")
          : "";

        return `
          <div class="q-editor-card">
            <div class="q-editor-head">
              <div style="display:flex;gap:8px;align-items:center">
                <span class="badge badge-indigo">Q${idx + 1}</span>
                <span class="badge badge-neutral">${q.question_type === "mcq" ? "Multiple Choice" : "Short Answer"}</span>
                <span class="badge badge-amber">${q.points} pt${q.points === 1 ? "" : "s"}</span>
              </div>
              <button class="btn btn-danger-outline btn-xs" data-q-del="${idx}">Remove</button>
            </div>
            <div class="field">
              <label>Question Prompt</label>
              <textarea data-q-field="${idx}:prompt" rows="2">${esc(q.prompt)}</textarea>
            </div>
            ${
              q.question_type === "mcq"
                ? `<div class="field"><label>Options</label><div class="form-grid-2">${opts}</div></div>`
                : ""
            }
            <div class="form-grid-2">
              <div class="field">
                <label>${q.question_type === "mcq" ? "Correct Answer (exact option text)" : "Model / Reference Answer"}</label>
                <input type="text" data-q-field="${idx}:correct_answer" value="${esc(q.correct_answer)}" />
              </div>
              <div class="form-grid-2">
                <div class="field">
                  <label>Points</label>
                  <input type="number" min="1" max="20" data-q-field="${idx}:points" value="${q.points}" />
                </div>
                <div class="field">
                  <label>Topic</label>
                  <input type="text" data-q-field="${idx}:topic" value="${esc(q.topic || b.subject)}" />
                </div>
              </div>
            </div>
            ${
              q.question_type === "short_answer"
                ? `<div class="field">
                    <label>Grading Keywords (comma separated)</label>
                    <input type="text" data-q-kw="${idx}" value="${esc((q.keywords || []).join(", "))}" placeholder="e.g. immutable, hashable, memory" />
                  </div>`
                : ""
            }
            <div class="field">
              <label>Explanation (shown after grading)</label>
              <input type="text" data-q-field="${idx}:explanation" value="${esc(q.explanation || "")}" />
            </div>
          </div>`;
      })
      .join("");

    $("#content-area").innerHTML = `
      <div class="card" style="display:grid;gap:18px">
        <div class="card-head" style="margin:0">
          <h3 class="card-title">1. Generate Questions with AI</h3>
          <span class="badge ${state.aiMode === "gemini" ? "badge-indigo" : "badge-green"}">
            ${state.aiMode === "gemini" ? "Gemini AI Mode" : "Offline Local NLP Mode"}
          </span>
        </div>

        <div class="form-grid-3">
          <div class="field">
            <label for="b-subject">Topic / Subject</label>
            <input id="b-subject" type="text" value="${esc(b.subject)}" placeholder="e.g. Python, Machine Learning, SQL" />
          </div>
          <div class="field">
            <label for="b-diff">Difficulty</label>
            <select id="b-diff">
              <option ${b.difficulty === "Beginner" ? "selected" : ""}>Beginner</option>
              <option ${b.difficulty === "Intermediate" ? "selected" : ""}>Intermediate</option>
              <option ${b.difficulty === "Advanced" ? "selected" : ""}>Advanced</option>
            </select>
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label for="b-mcq">MCQs</label>
              <input id="b-mcq" type="number" min="0" max="15" value="${b.mcq_count}" />
            </div>
            <div class="field">
              <label for="b-short">Short Answer</label>
              <input id="b-short" type="number" min="0" max="8" value="${b.short_count}" />
            </div>
          </div>
        </div>

        <div class="upload-zone">
          <strong style="font-size:14px">Optional: Upload Study Material (.pdf, .docx, .txt, .md)</strong>
          <span class="field-hint">Questions will be grounded directly in your uploaded notes or pasted text below.</span>
          <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;justify-content:center;margin-top:4px">
            <input id="b-file" type="file" accept=".pdf,.docx,.txt,.md" style="font-size:13px" />
            ${b.source_filename ? `<span class="badge badge-green">Loaded: ${esc(b.source_filename)}</span>` : ""}
          </div>
        </div>

        <div class="field">
          <label for="b-notes">Source Notes (optional)</label>
          <textarea id="b-notes" rows="4" placeholder="Paste lecture notes, textbook excerpts, or key definitions here...">${esc(b.source_text)}</textarea>
        </div>

        <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
          <button class="btn btn-primary" id="b-generate-btn">Generate Questions with AI</button>
          <button class="btn btn-ghost" id="b-add-mcq">+ Add Blank MCQ</button>
          <button class="btn btn-ghost" id="b-add-short">+ Add Short Answer</button>
          ${b.engine ? `<span class="badge badge-neutral">Last generated via: ${esc(b.engine === "gemini" ? "Gemini AI" : "Local NLP")}</span>` : ""}
        </div>
      </div>

      <div class="card" style="display:grid;gap:16px">
        <div class="card-head" style="margin:0">
          <h3 class="card-title">2. Exam Settings & Publish</h3>
          <span class="badge badge-indigo">${b.questions.length} question${b.questions.length === 1 ? "" : "s"}</span>
        </div>

        <div class="form-grid-3">
          <div class="field">
            <label for="b-title">Exam Title</label>
            <input id="b-title" type="text" value="${esc(b.title)}" placeholder="e.g. Midterm: Python & Data Structures" />
          </div>
          <div class="field">
            <label for="b-duration">Duration (minutes)</label>
            <input id="b-duration" type="number" min="2" max="180" value="${b.duration_minutes}" />
          </div>
          <div class="field">
            <label for="b-pass">Passing Score (%)</label>
            <input id="b-pass" type="number" min="1" max="100" value="${b.passing_score}" />
          </div>
        </div>

        <div style="display:flex;gap:24px;flex-wrap:wrap">
          <label class="checkbox-line">
            <input type="checkbox" id="b-proctor" ${b.proctoring_enabled ? "checked" : ""} />
            Enable Proctoring Monitor
          </label>
          <label class="checkbox-line">
            <input type="checkbox" id="b-publish" ${b.is_published ? "checked" : ""} />
            Publish immediately to students
          </label>
        </div>

        <div class="divider"></div>

        ${questionsHtml || `<div class="empty-state">No questions yet. Click <strong>Generate Questions with AI</strong> or add questions manually.</div>`}

        <div style="display:flex;justify-content:flex-end;gap:10px;margin-top:6px">
          <button class="btn btn-primary" id="b-save-exam" ${b.questions.length ? "" : "disabled"}>Save Exam</button>
        </div>
      </div>`;

    // Bindings
    const syncMeta = () => {
      b.subject = $("#b-subject").value;
      b.difficulty = $("#b-diff").value;
      b.mcq_count = Number($("#b-mcq").value) || 0;
      b.short_count = Number($("#b-short").value) || 0;
      b.source_text = $("#b-notes").value;
      b.title = $("#b-title").value;
      b.duration_minutes = Number($("#b-duration").value) || 15;
      b.passing_score = Number($("#b-pass").value) || 60;
      b.proctoring_enabled = $("#b-proctor").checked;
      b.is_published = $("#b-publish").checked;
    };

    ["#b-subject", "#b-diff", "#b-mcq", "#b-short", "#b-notes", "#b-title", "#b-duration", "#b-pass", "#b-proctor", "#b-publish"].forEach((sel) => {
      $(sel)?.addEventListener("input", syncMeta);
      $(sel)?.addEventListener("change", syncMeta);
    });

    $("#b-clear-btn")?.addEventListener("click", () => {
      state.builder = {
        title: "", subject: "Python", difficulty: "Intermediate", duration_minutes: 15,
        passing_score: 60, proctoring_enabled: true, is_published: true,
        source_text: "", source_filename: "", mcq_count: 4, short_count: 2, questions: [], engine: "",
      };
      renderBuilder();
    });

    $("#b-file")?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const form = new FormData();
      form.append("file", file);
      try {
        toast(`Extracting text from ${file.name}...`);
        const res = await api("/api/ai/extract-document", { method: "POST", body: form });
        b.source_text = res.text;
        b.source_filename = `${res.filename} (${res.word_count} words)`;
        toast(`Extracted ${res.word_count} words from ${res.filename}.`, "success");
        renderBuilder();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#b-generate-btn")?.addEventListener("click", async () => {
      syncMeta();
      const btn = $("#b-generate-btn");
      btn.disabled = true;
      btn.textContent = "Generating...";
      try {
        const res = await api("/api/ai/generate-questions", {
          method: "POST",
          body: JSON.stringify({
            topic: b.subject || "General Knowledge",
            difficulty: b.difficulty,
            mcq_count: b.mcq_count,
            short_count: b.short_count,
            source_text: b.source_text,
          }),
        });
        b.questions = res.questions;
        b.engine = res.engine;
        if (!b.title.trim()) b.title = `${b.subject} — ${b.difficulty} Assessment`;
        toast(`Generated ${res.count} questions using ${res.engine === "gemini" ? "Gemini AI" : "Local NLP"}!`, "success");
        renderBuilder();
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Generate Questions with AI";
      }
    });

    $("#b-add-mcq")?.addEventListener("click", () => {
      syncMeta();
      b.questions.push({
        question_type: "mcq",
        prompt: "",
        options: ["Option A", "Option B", "Option C", "Option D"],
        correct_answer: "Option A",
        keywords: [],
        explanation: "",
        points: 1,
        difficulty: b.difficulty,
        topic: b.subject || "General",
      });
      renderBuilder();
    });

    $("#b-add-short")?.addEventListener("click", () => {
      syncMeta();
      b.questions.push({
        question_type: "short_answer",
        prompt: "",
        options: null,
        correct_answer: "",
        keywords: [],
        explanation: "",
        points: 4,
        difficulty: b.difficulty,
        topic: b.subject || "General",
      });
      renderBuilder();
    });

    $("#content-area").querySelectorAll("[data-q-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncMeta();
        b.questions.splice(Number(btn.dataset.qDel), 1);
        renderBuilder();
      });
    });

    $("#content-area").querySelectorAll("[data-q-field]").forEach((el) => {
      el.addEventListener("input", () => {
        const [i, field] = el.dataset.qField.split(":");
        b.questions[Number(i)][field] = field === "points" ? Math.max(1, Number(el.value) || 1) : el.value;
      });
    });

    $("#content-area").querySelectorAll("[data-q-opt]").forEach((el) => {
      el.addEventListener("input", () => {
        const [i, oi] = el.dataset.qOpt.split(":");
        b.questions[Number(i)].options[Number(oi)] = el.value;
      });
    });

    $("#content-area").querySelectorAll("[data-q-kw]").forEach((el) => {
      el.addEventListener("input", () => {
        b.questions[Number(el.dataset.qKw)].keywords = el.value
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
      });
    });

    $("#b-save-exam")?.addEventListener("click", async () => {
      syncMeta();
      if (!b.title.trim()) return toast("Please enter an exam title.", "warning");
      if (!b.questions.length) return toast("Add at least one question.", "warning");
      for (let i = 0; i < b.questions.length; i++) {
        if (!b.questions[i].prompt.trim() || !b.questions[i].correct_answer.trim()) {
          return toast(`Question ${i + 1} needs both a prompt and an answer.`, "warning");
        }
      }
      const btn = $("#b-save-exam");
      btn.disabled = true;
      btn.textContent = "Saving...";
      try {
        await api("/api/exams", {
          method: "POST",
          body: JSON.stringify({
            title: b.title.trim(),
            description: `AI-generated ${b.difficulty.toLowerCase()} exam on ${b.subject}.`,
            subject: b.subject.trim() || "General",
            difficulty: b.difficulty,
            duration_minutes: b.duration_minutes,
            passing_score: b.passing_score,
            proctoring_enabled: b.proctoring_enabled,
            is_published: b.is_published,
            questions: b.questions,
          }),
        });
        toast("Exam saved successfully!", "success");
        state.builder.questions = [];
        state.builder.title = "";
        navigate("exams");
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Save Exam";
      }
    });
  }

  // -------------------------------------------------------------------------
  // Live Exam Runner + Proctoring Monitor
  // -------------------------------------------------------------------------
  function startExamRunner({ attempt_id, exam, questions }) {
    const savedKey = `examai_draft_${attempt_id}`;
    const saved = (() => {
      try { return JSON.parse(localStorage.getItem(savedKey) || "{}"); } catch { return {}; }
    })();

    state.activeAttempt = {
      attemptId: attempt_id,
      exam,
      questions,
      index: 0,
      answers: saved.answers || {},
      flagged: new Set(saved.flagged || []),
      startedAt: Date.now(),
      remainingSec: (exam.duration_minutes || 15) * 60,
      timerId: null,
      integrity: 100,
      eventCount: 0,
      savedKey,
      submitting: false,
    };

    $("#runner-exam-title").textContent = exam.title;
    $("#exam-runner").classList.remove("hidden");
    updateIntegrityUI(100, 0);
    renderRunnerQuestion();
    renderPalette();
    startTimer();
    attachProctoring(exam.proctoring_enabled);
  }

  function persistDraft() {
    const a = state.activeAttempt;
    if (!a) return;
    localStorage.setItem(a.savedKey, JSON.stringify({ answers: a.answers, flagged: [...a.flagged] }));
  }

  function updateIntegrityUI(score, count) {
    const pill = $("#runner-integrity-pill");
    const txt = $("#runner-integrity-text");
    const status = $("#runner-proctor-status");
    const cnt = $("#runner-proctor-count");
    pill.classList.remove("warn", "alert");
    if (score < 70) pill.classList.add("alert");
    else if (score < 90) pill.classList.add("warn");
    txt.textContent = `Integrity ${score}%`;
    status.textContent = count === 0 ? "Active — session is clean" : "Caution — events recorded";
    status.className = `proctor-status ${count === 0 ? "clean" : "warn"}`;
    cnt.textContent = `${count} integrity event${count === 1 ? "" : "s"} logged`;
  }

  let proctorCleanup = null;
  function cleanupProctoring() {
    if (proctorCleanup) {
      proctorCleanup();
      proctorCleanup = null;
    }
  }

  function attachProctoring(enabled) {
    cleanupProctoring();
    const box = $("#runner-proctor-box");
    if (!enabled) {
      box.querySelector("#runner-proctor-status").textContent = "Disabled (open-book exam)";
      return;
    }

    let lastEventTs = 0;
    const logEvent = async (eventType, details) => {
      const a = state.activeAttempt;
      if (!a || a.submitting) return;
      const now = Date.now();
      if (now - lastEventTs < 900) return; // debounce paired blur+visibilitychange
      lastEventTs = now;
      try {
        const res = await api(`/api/attempts/${a.attemptId}/proctor-event`, {
          method: "POST",
          body: JSON.stringify({ event_type: eventType, details }),
        });
        if (!res.ignored) {
          a.integrity = res.integrity_score;
          a.eventCount = res.event_count;
          updateIntegrityUI(a.integrity, a.eventCount);
          toast(`Proctoring notice: ${eventType.replace("_", " ")} recorded (Integrity: ${a.integrity}%).`, "warning");
        }
      } catch {
        // non-blocking
      }
    };

    const onVisibility = () => {
      if (document.hidden) logEvent("tab_switch", "User switched browser tab or minimized window.");
    };
    const onBlur = () => {
      if (!document.hidden) logEvent("window_blur", "Exam window lost focus.");
    };
    const onCopy = (e) => {
      if (e.target.tagName !== "TEXTAREA") logEvent("copy_attempt", "Attempted to copy exam content.");
    };
    const onPaste = () => {
      logEvent("paste_attempt", "Paste action detected during exam.");
    };
    const onContext = (e) => {
      e.preventDefault();
      logEvent("context_menu", "Right-click context menu opened.");
    };
    const onKeyNav = (e) => {
      if (["TEXTAREA", "INPUT"].includes(document.activeElement?.tagName)) return;
      const a = state.activeAttempt;
      if (!a) return;
      if (e.key === "ArrowRight" && a.index < a.questions.length - 1) {
        a.index++;
        renderRunnerQuestion();
        renderPalette();
      } else if (e.key === "ArrowLeft" && a.index > 0) {
        a.index--;
        renderRunnerQuestion();
        renderPalette();
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", onBlur);
    document.addEventListener("copy", onCopy);
    document.addEventListener("paste", onPaste);
    document.addEventListener("contextmenu", onContext);
    document.addEventListener("keydown", onKeyNav);

    proctorCleanup = () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", onBlur);
      document.removeEventListener("copy", onCopy);
      document.removeEventListener("paste", onPaste);
      document.removeEventListener("contextmenu", onContext);
      document.removeEventListener("keydown", onKeyNav);
    };
  }

  function startTimer() {
    const a = state.activeAttempt;
    const tick = () => {
      if (!state.activeAttempt) return;
      const pill = $("#runner-timer");
      pill.textContent = formatDuration(a.remainingSec);
      pill.classList.toggle("warning", a.remainingSec <= 120 && a.remainingSec > 30);
      pill.classList.toggle("danger", a.remainingSec <= 30);
      if (a.remainingSec <= 0) {
        clearInterval(a.timerId);
        toast("Time is up! Submitting your exam automatically.", "warning");
        finalizeAttempt();
        return;
      }
      a.remainingSec -= 1;
    };
    tick();
    a.timerId = setInterval(tick, 1000);
  }

  function renderPalette() {
    const a = state.activeAttempt;
    if (!a) return;
    $("#question-palette").innerHTML = a.questions
      .map((q, i) => {
        const answered = Boolean((a.answers[q.id] || "").trim());
        const flagged = a.flagged.has(q.id);
        const cls = ["pal-btn"];
        if (answered) cls.push("answered");
        if (flagged) cls.push("flagged");
        if (i === a.index) cls.push("current");
        return `<button class="${cls.join(" ")}" data-jump="${i}">${i + 1}</button>`;
      })
      .join("");
    $("#question-palette").querySelectorAll("[data-jump]").forEach((btn) => {
      btn.addEventListener("click", () => {
        a.index = Number(btn.dataset.jump);
        renderRunnerQuestion();
        renderPalette();
      });
    });
  }

  function renderRunnerQuestion() {
    const a = state.activeAttempt;
    if (!a) return;
    const q = a.questions[a.index];
    const currentAns = a.answers[q.id] || "";
    $("#runner-progress-label").textContent = `Question ${a.index + 1} of ${a.questions.length}`;
    $("#runner-prev-btn").disabled = a.index === 0;
    $("#runner-next-btn").textContent = a.index === a.questions.length - 1 ? "Review & Submit" : "Next Question";
    $("#runner-flag-btn").textContent = a.flagged.has(q.id) ? "Remove Flag" : "Flag for Review";

    const letters = ["A", "B", "C", "D", "E", "F"];
    let inputHtml = "";
    if (q.question_type === "mcq") {
      inputHtml = `<div class="option-list">${(q.options || [])
        .map(
          (opt, oi) => `
            <button type="button" class="option-card ${currentAns === opt ? "selected" : ""}" data-opt="${esc(opt)}">
              <span class="option-key">${letters[oi] || oi + 1}</span>
              <span>${esc(opt)}</span>
            </button>`
        )
        .join("")}</div>`;
    } else {
      const wc = currentAns.trim() ? currentAns.trim().split(/\s+/).length : 0;
      inputHtml = `
        <div class="field">
          <textarea class="short-answer-input" id="runner-sa-input" placeholder="Write a clear, complete explanation covering the key concepts...">${esc(currentAns)}</textarea>
          <span class="field-hint" id="runner-wc">${wc} word${wc === 1 ? "" : "s"} · Graded semantically by AI against core concepts.</span>
        </div>`;
    }

    $("#question-stage").innerHTML = `
      <div class="q-meta">
        <span class="badge badge-indigo">${esc(q.topic)}</span>
        <span class="badge badge-neutral">${q.question_type === "mcq" ? "Multiple Choice" : "Short Answer (AI Graded)"}</span>
        <span class="badge badge-amber">${q.points} point${q.points === 1 ? "" : "s"}</span>
      </div>
      <h2 class="q-prompt">${esc(q.prompt)}</h2>
      ${inputHtml}
    `;

    if (q.question_type === "mcq") {
      $("#question-stage").querySelectorAll("[data-opt]").forEach((btn) => {
        btn.addEventListener("click", () => {
          a.answers[q.id] = btn.dataset.opt;
          persistDraft();
          renderRunnerQuestion();
          renderPalette();
        });
      });
    } else {
      const ta = $("#runner-sa-input");
      ta.addEventListener("input", () => {
        a.answers[q.id] = ta.value;
        persistDraft();
        const wc = ta.value.trim() ? ta.value.trim().split(/\s+/).length : 0;
        $("#runner-wc").textContent = `${wc} word${wc === 1 ? "" : "s"} · Graded semantically by AI against core concepts.`;
        renderPalette();
      });
    }
  }

  function confirmSubmitExam() {
    const a = state.activeAttempt;
    if (!a) return;
    const unanswered = a.questions.filter((q) => !(a.answers[q.id] || "").trim()).length;
    showModal(`
      <h3 class="card-title">Submit your exam?</h3>
      <p style="margin:0;color:var(--text-muted);font-size:14px">
        ${
          unanswered > 0
            ? `You have <strong>${unanswered}</strong> unanswered question${unanswered === 1 ? "" : "s"}. Are you sure you want to finish now?`
            : `All ${a.questions.length} questions have been answered. Ready for instant AI grading?`
        }
      </p>
      <div class="modal-actions">
        <button class="btn btn-ghost" id="sub-cancel">Keep Working</button>
        <button class="btn btn-primary" id="sub-confirm">Submit & Grade</button>
      </div>
    `);
    $("#sub-cancel").addEventListener("click", closeModal);
    $("#sub-confirm").addEventListener("click", () => {
      closeModal();
      finalizeAttempt();
    });
  }

  async function finalizeAttempt() {
    const a = state.activeAttempt;
    if (!a || a.submitting) return;
    a.submitting = true;
    cleanupProctoring();
    if (a.timerId) clearInterval(a.timerId);

    const submitTop = $("#runner-submit-top");
    submitTop.disabled = true;
    submitTop.textContent = "AI Grading...";

    const timeSpent = Math.round((Date.now() - a.startedAt) / 1000);
    const answers = a.questions.map((q) => ({
      question_id: q.id,
      response_text: a.answers[q.id] || "",
    }));

    try {
      const res = await api(`/api/attempts/${a.attemptId}/submit`, {
        method: "POST",
        body: JSON.stringify({ time_spent_seconds: timeSpent, answers }),
      });
      localStorage.removeItem(a.savedKey);
      const reportId = res.attempt.id;
      state.activeAttempt = null;
      $("#exam-runner").classList.add("hidden");
      submitTop.disabled = false;
      submitTop.textContent = "Submit Exam";
      toast("Exam graded by AI! Viewing your report.", "success");
      navigate("report", reportId);
    } catch (err) {
      a.submitting = false;
      submitTop.disabled = false;
      submitTop.textContent = "Submit Exam";
      toast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // View: Attempts List & Detailed AI Report
  // -------------------------------------------------------------------------
  async function renderAttemptsList(filter = null) {
    const isInst = state.user.role === "instructor";
    const studentId = isInst && filter?.studentId ? Number(filter.studentId) : null;
    const qs = studentId ? `?student_id=${studentId}` : "";
    const data = await api(`/api/attempts${qs}`);
    const list = data.attempts || [];

    const headerActions = [
      studentId ? `<button class="btn btn-ghost btn-sm" id="clear-student-filter">Show All Students</button>` : "",
      list.length ? `<button class="btn btn-primary btn-sm" id="exp-all-csv">Download CSV</button>` : "",
    ].filter(Boolean).join(" ");

    setHeader(
      isInst
        ? (studentId ? `Reports: ${filter.studentName || `Student #${studentId}`}` : "Student Submissions")
        : "My Results",
      isInst
        ? (studentId ? "Viewing all submitted exam reports for this student" : "Inspect AI-graded responses, proctoring logs, or override scores")
        : "Review your own exam feedback and download reports",
      headerActions
    );
    $("#clear-student-filter")?.addEventListener("click", () => navigate("results"));
    $("#exp-all-csv")?.addEventListener("click", () => {
      downloadFile(
        `/api/attempts/export/csv${qs}`,
        isInst ? (studentId ? `student_${studentId}_submissions.csv` : "all_submissions.csv") : "my_exam_results.csv"
      );
    });

    if (!list.length) {
      $("#content-area").innerHTML = `<div class="card"><div class="empty-state">No submitted exams yet.</div></div>`;
      return;
    }

    const rows = list
      .map(
        (att) => `
          <tr>
            <td><strong>${esc(att.exam_title)}</strong><div style="font-size:12px;color:var(--text-soft)">${esc(att.exam_subject)}</div></td>
            ${isInst ? `<td><div>${esc(att.student_name)}</div><div style="font-size:12px;color:var(--text-soft)">${esc(att.student_email)}</div></td>` : ""}
            <td><strong>${att.percentage}%</strong> <span style="font-size:12px;color:var(--text-soft)">(${att.score}/${att.max_score})</span></td>
            <td><span class="badge ${att.passed ? "badge-green" : "badge-red"}">${att.passed ? "Passed" : "Did Not Pass"}</span></td>
            <td><span class="badge ${att.integrity_score >= 85 ? "badge-green" : att.integrity_score >= 70 ? "badge-amber" : "badge-red"}">${att.integrity_score}% (${att.event_count || 0})</span></td>
            <td>${formatDuration(att.time_spent_seconds)}</td>
            <td>${formatDate(att.submitted_at)}</td>
            <td style="white-space:nowrap">
              <button class="btn btn-ghost btn-xs" data-view-rep="${att.id}">Open Report</button>
              <button class="btn btn-primary btn-xs" data-dl-rep="${att.id}">Download</button>
            </td>
          </tr>`
      )
      .join("");

    $("#content-area").innerHTML = `
      <div class="card">
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Exam</th>
                ${isInst ? "<th>Student</th>" : ""}
                <th>Score</th>
                <th>Status</th>
                <th>Integrity (Events)</th>
                <th>Time</th>
                <th>Submitted</th>
                <th></th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>`;

    $("#content-area").querySelectorAll("[data-view-rep]").forEach((btn) => {
      btn.addEventListener("click", () => navigate("report", Number(btn.dataset.viewRep)));
    });
    $("#content-area").querySelectorAll("[data-dl-rep]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rid = Number(btn.dataset.dlRep);
        downloadFile(`/api/attempts/${rid}/export?format=html`, `report_${rid}.html`);
      });
    });
  }

  async function renderAttemptReport(attemptId) {
    const isInst = state.user.role === "instructor";
    const data = await api(`/api/attempts/${attemptId}`);
    const att = data.attempt;

    setHeader(
      `Report: ${att.exam_title}`,
      `${att.student_name} · Submitted ${formatDate(att.submitted_at)} · Grading: ${att.grading_mode === "gemini" ? "Gemini AI" : "Local NLP Engine"}`,
      `<button class="btn btn-primary btn-sm" id="rep-dl-btn">Download Report</button>
       <button class="btn btn-ghost btn-sm" id="rep-back-btn">← Back</button>`
    );
    $("#rep-back-btn")?.addEventListener("click", () => navigate("results"));
    $("#rep-dl-btn")?.addEventListener("click", () => {
      showModal(`
        <h3 class="card-title">Download Attempt Report</h3>
        <p style="margin:0;color:var(--text-muted);font-size:14px">Select your preferred format for <strong>${esc(att.exam_title)}</strong>.</p>
        <div style="display:grid;gap:10px">
          <button class="btn btn-primary btn-block" id="rdl-html">Printable Report (HTML / Save as PDF)</button>
          <button class="btn btn-ghost btn-block" id="rdl-csv">Spreadsheet Breakdown (CSV)</button>
          <button class="btn btn-ghost btn-block" id="rdl-json">Full Report Data (JSON)</button>
        </div>
        <div class="modal-actions">
          <button class="btn btn-ghost btn-sm" id="rdl-close">Close</button>
        </div>
      `);
      $("#rdl-close").addEventListener("click", closeModal);
      $("#rdl-html").addEventListener("click", () => {
        closeModal();
        downloadFile(`/api/attempts/${att.id}/export?format=html`, `report_${att.id}.html`);
      });
      $("#rdl-csv").addEventListener("click", () => {
        closeModal();
        downloadFile(`/api/attempts/${att.id}/export?format=csv`, `report_${att.id}.csv`);
      });
      $("#rdl-json").addEventListener("click", () => {
        closeModal();
        downloadFile(`/api/attempts/${att.id}/export?format=json`, `report_${att.id}.json`);
      });
    });

    const topicBars = (att.topic_breakdown || [])
      .map(
        (t) => `
          <div class="bar-item">
            <div class="bar-head"><span>${esc(t.topic)}</span><span>${t.percentage}% (${t.awarded}/${t.max} pts)</span></div>
            <div class="bar-track"><div class="bar-fill ${barColor(t.percentage)}" style="width:${t.percentage}%"></div></div>
          </div>`
      )
      .join("");

    const reviewCards = (att.answers || [])
      .map((ans, idx) => {
        const ratio = ans.max_points > 0 ? ans.awarded_points / ans.max_points : 0;
        const cls = ratio >= 0.7 ? "correct" : ratio > 0 ? "partial" : "wrong";
        const matched = (ans.matched_keywords || []).map((k) => `<span class="badge badge-green">✓ ${esc(k)}</span>`).join("");
        const missed = (ans.missed_keywords || []).map((k) => `<span class="badge badge-red">× ${esc(k)}</span>`).join("");

        return `
          <div class="review-item ${cls}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
                <span class="badge badge-indigo">Q${idx + 1}</span>
                <span class="badge badge-neutral">${esc(ans.topic)}</span>
                <span class="badge badge-neutral">${ans.question_type === "mcq" ? "MCQ" : "Short Answer"}</span>
                ${ans.overridden ? `<span class="badge badge-amber">Instructor Adjusted</span>` : ""}
              </div>
              <div style="display:flex;gap:8px;align-items:center">
                <strong>${ans.awarded_points} / ${ans.max_points} pts</strong>
                ${isInst ? `<button class="btn btn-ghost btn-xs" data-override="${ans.id}" data-max="${ans.max_points}" data-pts="${ans.awarded_points}" data-fb="${esc(ans.feedback)}">Override</button>` : ""}
              </div>
            </div>

            <div style="font-weight:700;font-size:15px">${esc(ans.prompt)}</div>

            <div class="review-answer-box">
              <div style="font-size:11px;font-weight:700;color:var(--text-soft);text-transform:uppercase;margin-bottom:3px">Submitted Answer</div>
              ${ans.response_text ? esc(ans.response_text) : `<em style="color:var(--text-soft)">No answer provided</em>`}
            </div>

            <div class="review-answer-box" style="background:var(--primary-soft)">
              <div style="font-size:11px;font-weight:700;color:var(--primary-text);text-transform:uppercase;margin-bottom:3px">
                ${ans.question_type === "mcq" ? "Correct Answer" : "Reference / Model Answer"}
              </div>
              ${esc(ans.correct_answer)}
            </div>

            <div style="font-size:13px;color:var(--text-muted)"><strong>AI Feedback:</strong> ${esc(ans.feedback)}</div>
            ${
              ans.question_type === "short_answer" && (matched || missed)
                ? `<div class="kw-row">${matched}${missed}</div>`
                : ""
            }
          </div>`;
      })
      .join("");

    const eventRows = (att.proctoring_events || [])
      .map(
        (ev) => `
          <tr>
            <td><span class="badge ${ev.severity === "high" ? "badge-red" : "badge-amber"}">${esc(ev.event_type.replace("_", " "))}</span></td>
            <td>${esc(ev.details || "—")}</td>
            <td>${formatDate(ev.created_at)}</td>
          </tr>`
      )
      .join("");

    $("#content-area").innerHTML = `
      <div class="card">
        <div class="score-summary-grid">
          ${svgRing(att.percentage, att.passed ? "var(--success)" : "var(--danger)", "Final Score")}
          ${svgRing(att.integrity_score, att.integrity_score >= 85 ? "var(--success)" : att.integrity_score >= 70 ? "var(--warning)" : "var(--danger)", "Integrity")}
          <div style="display:grid;gap:10px">
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
              <span class="badge ${att.passed ? "badge-green" : "badge-red"}">${att.passed ? "PASSED" : "DID NOT PASS"}</span>
              <span class="badge badge-neutral">${att.score} / ${att.max_score} points</span>
              <span class="badge badge-neutral">Time: ${formatDuration(att.time_spent_seconds)}</span>
            </div>
            <p style="margin:0;color:var(--text-muted);font-size:14px">${esc(att.ai_summary)}</p>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h3 class="card-title">Topic Mastery Breakdown</h3></div>
        <div class="bar-list">${topicBars || "—"}</div>
      </div>

      <div class="card" style="display:grid;gap:14px">
        <div class="card-head" style="margin:0"><h3 class="card-title">Detailed Question Review & AI Feedback</h3></div>
        ${reviewCards}
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Proctoring Integrity Log</h3>
          <span class="badge ${att.proctoring_events.length ? "badge-amber" : "badge-green"}">
            ${att.proctoring_events.length} event${att.proctoring_events.length === 1 ? "" : "s"}
          </span>
        </div>
        ${
          eventRows
            ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Event</th><th>Details</th><th>Timestamp</th></tr></thead><tbody>${eventRows}</tbody></table></div>`
            : `<div style="color:var(--success);font-size:14px;font-weight:500">Clean exam session — no focus loss or clipboard violations recorded.</div>`
        }
      </div>`;

    $("#content-area").querySelectorAll("[data-override]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const answerId = Number(btn.dataset.override);
        const max = Number(btn.dataset.max);
        const pts = Number(btn.dataset.pts);
        const fb = btn.dataset.fb;
        showModal(`
          <h3 class="card-title">Override AI Grade</h3>
          <div class="field">
            <label>Awarded Points (0 to ${max})</label>
            <input id="ov-pts" type="number" step="0.5" min="0" max="${max}" value="${pts}" />
          </div>
          <div class="field">
            <label>Instructor Feedback</label>
            <textarea id="ov-fb" rows="3">${esc(fb)}</textarea>
          </div>
          <div class="modal-actions">
            <button class="btn btn-ghost" id="ov-cancel">Cancel</button>
            <button class="btn btn-primary" id="ov-save">Save Grade</button>
          </div>
        `);
        $("#ov-cancel").addEventListener("click", closeModal);
        $("#ov-save").addEventListener("click", async () => {
          try {
            await api(`/api/attempts/${attemptId}/answers/${answerId}`, {
              method: "PATCH",
              body: JSON.stringify({
                awarded_points: Number($("#ov-pts").value),
                feedback: $("#ov-fb").value,
              }),
            });
            closeModal();
            toast("Grade updated and attempt recalculated.", "success");
            renderAttemptReport(attemptId);
          } catch (err) {
            toast(err.message, "error");
          }
        });
      });
    });
  }

  // -------------------------------------------------------------------------
  // View: Manage Users (Instructor / Admin Only)
  // -------------------------------------------------------------------------
  async function renderUsers() {
    const data = await api("/api/users");
    const users = data.users || [];
    const studentCount = users.filter((u) => u.role === "student").length;
    const instructorCount = users.filter((u) => u.role === "instructor").length;

    setHeader(
      "Manage Users",
      `Only Admin / Instructor can view & manage accounts (${studentCount} student${studentCount === 1 ? "" : "s"}, ${instructorCount} admin/instructor)`
    );

    const rows = users
      .map((u) => {
        const isSelf = u.id === state.user.id;
        const avgText = u.avg_score != null ? `${u.avg_score}%` : "—";
        const reportsBtn = u.attempt_count > 0
          ? `<button class="btn btn-primary btn-xs" data-user-reports="${u.id}" data-user-name="${esc(u.name)}">View Reports</button>`
          : "";
        return `
          <tr>
            <td><strong>${esc(u.name)}</strong></td>
            <td>${esc(u.email)}</td>
            <td><span class="badge ${u.role === "instructor" ? "badge-indigo" : "badge-green"}">${u.role === "instructor" ? "Instructor / Admin" : "Student"}</span></td>
            <td>${u.attempt_count || 0}</td>
            <td><strong>${avgText}</strong></td>
            <td>${formatDate(u.last_submitted_at)}</td>
            <td style="white-space:nowrap">
              ${reportsBtn}
              ${isSelf ? `<span style="font-size:12px;color:var(--text-soft);margin-left:6px">You</span>` : `<button class="btn btn-danger-outline btn-xs" data-del-user="${u.id}" data-user-email="${esc(u.email)}">Delete</button>`}
            </td>
          </tr>`;
      })
      .join("");

    $("#content-area").innerHTML = `
      <div class="card" style="display:grid;gap:16px">
        <div class="card-head" style="margin:0">
          <h3 class="card-title">Add New User / Student</h3>
        </div>
        <form id="add-user-form" style="display:grid;gap:14px">
          <div class="form-grid-2">
            <div class="field">
              <label for="u-name">Full Name</label>
              <input id="u-name" type="text" placeholder="Student Name" required minlength="2" />
            </div>
            <div class="field">
              <label for="u-email">Email Address</label>
              <input id="u-email" type="email" placeholder="student@example.com" required />
            </div>
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label for="u-password">Password</label>
              <input id="u-password" type="password" placeholder="At least 6 characters" required minlength="6" />
            </div>
            <div class="field">
              <label for="u-role">Role</label>
              <select id="u-role">
                <option value="student">Student (Exam & Own Reports only)</option>
                <option value="instructor">Instructor / Admin (Full access)</option>
              </select>
            </div>
          </div>
          <div>
            <button type="submit" class="btn btn-primary" id="u-submit">Create User</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">All Accounts (${users.length})</h3>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>Name</th><th>Email</th><th>Role</th><th>Exams Done</th><th>Avg Score</th><th>Last Exam</th><th></th></tr>
            </thead>
            <tbody>${rows || `<tr><td colspan="7" style="color:var(--text-soft)">No users found.</td></tr>`}</tbody>
          </table>
        </div>
      </div>`;

    $("#content-area").querySelectorAll("[data-user-reports]").forEach((btn) => {
      btn.addEventListener("click", () => {
        navigate("results", {
          studentId: Number(btn.dataset.userReports),
          studentName: btn.dataset.userName,
        });
      });
    });

    $("#add-user-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("#u-submit");
      btn.disabled = true;
      try {
        await api("/api/users", {
          method: "POST",
          body: JSON.stringify({
            name: $("#u-name").value.trim(),
            email: $("#u-email").value.trim(),
            password: $("#u-password").value,
            role: $("#u-role").value,
          }),
        });
        toast("User account created.", "success");
        renderUsers();
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
      }
    });

    $("#content-area").querySelectorAll("[data-del-user]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const uid = Number(btn.dataset.delUser);
        const email = btn.dataset.userEmail;
        showModal(`
          <h3 class="card-title">Delete user ${esc(email)}?</h3>
          <p style="margin:0;color:var(--text-muted);font-size:14px">This permanently deletes the account and all of its exam attempts.</p>
          <div class="modal-actions">
            <button class="btn btn-ghost" id="du-cancel">Cancel</button>
            <button class="btn btn-danger-outline" id="du-confirm">Delete User</button>
          </div>
        `);
        $("#du-cancel").addEventListener("click", closeModal);
        $("#du-confirm").addEventListener("click", async () => {
          try {
            await api(`/api/users/${uid}`, { method: "DELETE" });
            closeModal();
            toast("User deleted.", "success");
            renderUsers();
          } catch (err) {
            toast(err.message, "error");
          }
        });
      });
    });
  }

  // -------------------------------------------------------------------------
  // View: AI Engine Settings (Instructor)
  // -------------------------------------------------------------------------
  async function renderAISettings() {
    const info = await api("/api/settings/ai");
    updateAIBadge(info.ai_mode);
    setHeader(
      "AI Engine Settings",
      "Optionally connect Google Gemini AI for LLM question generation and essay grading"
    );

    $("#content-area").innerHTML = `
      <div class="card" style="max-width:680px;display:grid;gap:18px">
        <div class="card-head" style="margin:0">
          <h3 class="card-title">Current Mode</h3>
          <span class="badge ${info.ai_mode === "gemini" ? "badge-indigo" : "badge-green"}">
            ${info.ai_mode === "gemini" ? `Gemini AI (${esc(info.gemini_model)})` : "Local NLP Engine (Offline)"}
          </span>
        </div>

        <p style="margin:0;color:var(--text-muted);font-size:14px">
          ExamAI works <strong>100% out of the box</strong> with no API key using scikit-learn TF-IDF cosine similarity
          and concept-coverage grading. Adding a Gemini API key upgrades both question synthesis and descriptive grading
          to live LLM reasoning.
        </p>

        <div class="field">
          <label for="ai-key">Gemini API Key ${info.has_key ? `(Saved: ${esc(info.masked_key)})` : ""}</label>
          <input id="ai-key" type="password" placeholder="${info.has_key ? "Leave blank to keep saved key, or paste a new key" : "AIza..."}" />
          <span class="field-hint">Stored in server memory for this session. For permanent config, set <code>GEMINI_API_KEY</code> in <code>.env</code>.</span>
        </div>

        <div class="field">
          <label for="ai-model">Gemini Model</label>
          <select id="ai-model">
            <option value="gemini-2.5-flash" ${info.gemini_model === "gemini-2.5-flash" ? "selected" : ""}>gemini-2.5-flash (Fast & recommended)</option>
            <option value="gemini-2.5-pro" ${info.gemini_model === "gemini-2.5-pro" ? "selected" : ""}>gemini-2.5-pro (Higher reasoning)</option>
            <option value="gemini-2.0-flash" ${info.gemini_model === "gemini-2.0-flash" ? "selected" : ""}>gemini-2.0-flash</option>
          </select>
        </div>

        <div style="display:flex;gap:10px;flex-wrap:wrap">
          <button class="btn btn-primary" id="ai-save-btn">Save AI Settings</button>
          <button class="btn btn-ghost" id="ai-test-btn">Test Connection</button>
          ${info.has_key ? `<button class="btn btn-danger-outline" id="ai-clear-btn">Use Offline Local NLP</button>` : ""}
        </div>

        <div id="ai-test-out" class="inline-alert info hidden"></div>
      </div>`;

    const showOut = (msg, kind) => {
      const box = $("#ai-test-out");
      box.className = `inline-alert ${kind}`;
      box.textContent = msg;
      box.classList.remove("hidden");
    };

    $("#ai-save-btn").addEventListener("click", async () => {
      const rawKey = $("#ai-key").value.trim();
      const model = $("#ai-model").value;
      try {
        const res = await api("/api/settings/ai", {
          method: "POST",
          body: JSON.stringify({
            gemini_api_key: rawKey || (info.has_key ? "__KEEP__" : ""),
            gemini_model: model,
          }),
        });
        updateAIBadge(res.ai_mode);
        toast(res.message, "success");
        renderAISettings();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#ai-clear-btn")?.addEventListener("click", async () => {
      try {
        const res = await api("/api/settings/ai", {
          method: "POST",
          body: JSON.stringify({ gemini_api_key: "", gemini_model: $("#ai-model").value }),
        });
        updateAIBadge(res.ai_mode);
        toast(res.message, "success");
        renderAISettings();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("#ai-test-btn").addEventListener("click", async () => {
      showOut("Testing connection...", "info");
      try {
        const res = await api("/api/settings/ai/test", { method: "POST" });
        showOut(res.message, res.ok ? "success" : "error");
      } catch (err) {
        showOut(err.message, "error");
      }
    });
  }

  // -------------------------------------------------------------------------
  // Init & Global Event Bindings
  // -------------------------------------------------------------------------
  function bindStaticEvents() {
    document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchAuthTab(btn.dataset.authTab));
    });

    $("#login-form").addEventListener("submit", (e) => {
      e.preventDefault();
      doLogin($("#login-email").value.trim(), $("#login-password").value);
    });

    $("#register-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#auth-error").classList.add("hidden");
      const btn = $("#reg-submit");
      btn.disabled = true;
      try {
        const data = await api("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({
            name: $("#reg-name").value.trim(),
            email: $("#reg-email").value.trim(),
            password: $("#reg-password").value,
          }),
        });
        const health = await api("/api/health").catch(() => ({ ai_mode: "local_nlp" }));
        enterApp(data.user, data.token, health.ai_mode);
        toast("Account created! Welcome to ExamAI.", "success");
      } catch (err) {
        showAuthError(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    $("#theme-toggle").addEventListener("click", () => {
      applyTheme(document.body.classList.contains("dark") ? "light" : "dark");
    });

    $("#logout-btn").addEventListener("click", () => signOut(true));
    $("#menu-btn").addEventListener("click", () => $("#sidebar").classList.toggle("open"));

    // Runner buttons
    $("#runner-prev-btn").addEventListener("click", () => {
      const a = state.activeAttempt;
      if (a && a.index > 0) {
        a.index--;
        renderRunnerQuestion();
        renderPalette();
      }
    });
    $("#runner-next-btn").addEventListener("click", () => {
      const a = state.activeAttempt;
      if (!a) return;
      if (a.index < a.questions.length - 1) {
        a.index++;
        renderRunnerQuestion();
        renderPalette();
      } else {
        confirmSubmitExam();
      }
    });
    $("#runner-flag-btn").addEventListener("click", () => {
      const a = state.activeAttempt;
      if (!a) return;
      const qid = a.questions[a.index].id;
      if (a.flagged.has(qid)) a.flagged.delete(qid);
      else a.flagged.add(qid);
      persistDraft();
      renderRunnerQuestion();
      renderPalette();
    });
    $("#runner-submit-top").addEventListener("click", confirmSubmitExam);
    $("#runner-exit-btn").addEventListener("click", () => {
      showModal(`
        <h3 class="card-title">Leave this exam?</h3>
        <p style="margin:0;color:var(--text-muted);font-size:14px">Your answers won't be graded unless you submit. Are you sure you want to exit?</p>
        <div class="modal-actions">
          <button class="btn btn-ghost" id="ex-cancel">Stay in Exam</button>
          <button class="btn btn-danger-outline" id="ex-confirm">Leave Without Submitting</button>
        </div>
      `);
      $("#ex-cancel").addEventListener("click", closeModal);
      $("#ex-confirm").addEventListener("click", () => {
        closeModal();
        cleanupProctoring();
        if (state.activeAttempt?.timerId) clearInterval(state.activeAttempt.timerId);
        state.activeAttempt = null;
        $("#exam-runner").classList.add("hidden");
        navigate("exams");
      });
    });

    $("#modal-root").addEventListener("click", (e) => {
      if (e.target.id === "modal-root") closeModal();
    });
  }

  async function boot() {
    applyTheme(localStorage.getItem("examai_theme") || "light");
    bindStaticEvents();
    if (state.token) {
      try {
        const res = await api("/api/auth/me");
        enterApp(res.user, state.token, res.ai_mode);
      } catch {
        signOut(false);
      }
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();

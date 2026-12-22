// Set API_BASE to your backend domain when hosting the frontend separately.
const API_BASE = "https://jntuh-results-portal.onrender.com";

let currentRoll = "";
let currentView = "academic";
let cachedViews = {};
let activePollTimer = null;
let activeSearchToken = 0;

const MAX_POLL_ATTEMPTS = 40; // ~32 seconds of fast polling after initial inline wait
const POLL_INTERVAL_MS = 800;

const searchSection = document.querySelector(".search-section");
const form = document.getElementById("searchForm");
const rollInput = document.getElementById("rollInput");
const submitBtn = document.getElementById("submitBtn");
const statusBanner = document.getElementById("statusBanner");
const resultSection = document.getElementById("resultSection");
const studentHeader = document.getElementById("studentHeader");
const resultBody = document.getElementById("resultBody");
const pills = document.querySelectorAll(".pill");
const printBtn = document.getElementById("printBtn");
const printTopBtn = document.getElementById("printTopBtn");

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

function showBanner(msg, loading = false) {
  statusBanner.innerHTML = loading
    ? `<span class="spinner" aria-hidden="true"></span><span>${escapeHtml(msg)}</span>`
    : `<span>${escapeHtml(msg)}</span>`;
  statusBanner.classList.remove("hidden");
}

function stopPolling() {
  if (activePollTimer) {
    clearTimeout(activePollTimer);
    activePollTimer = null;
  }
}

function hideBanner() {
  statusBanner.classList.add("hidden");
  statusBanner.innerHTML = "";
}

function gradeBadge(grade) {
  const isFail = ["F", "Ab", "-", "P"].includes(String(grade).trim());
  return `<span class="badge ${isFail ? "badge-fail" : "badge-ok"}">${escapeHtml(grade)}</span>`;
}

function handlePrint() {
  window.print();
}

printBtn.addEventListener("click", handlePrint);
printTopBtn.addEventListener("click", handlePrint);

pills.forEach((pill) => {
  pill.addEventListener("click", async () => {
    if (!currentRoll) return;
    stopPolling();
    activeSearchToken += 1;
    pills.forEach((p) => p.classList.remove("active"));
    pill.classList.add("active");
    currentView = pill.dataset.view;
    await loadView(currentRoll, currentView, 0, activeSearchToken);
  });
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const roll = rollInput.value.trim().toUpperCase();
  if (!/^[A-Z0-9]{10}$/.test(roll)) {
    stopPolling();
    showBanner("Please enter a valid 10-character alphanumeric hall ticket number.");
    return;
  }

  stopPolling();
  activeSearchToken += 1;
  const token = activeSearchToken;

  currentRoll = roll;
  currentView = "academic";
  cachedViews = {};
  pills.forEach((p) => p.classList.toggle("active", p.dataset.view === "academic"));

  submitBtn.disabled = true;
  submitBtn.textContent = "Fetching…";
  hideBanner();

  await loadView(roll, "academic", 0, token);
});

async function loadView(roll, view, attempt = 0, token = activeSearchToken) {
  if (token !== activeSearchToken) return;

  const cacheKey = `${roll}:${view}`;
  if (cachedViews[cacheKey]) {
    submitBtn.disabled = false;
    submitBtn.textContent = "Get Result";
    render(view, cachedViews[cacheKey]);
    return;
  }

  const endpointMap = {
    academic: `/api/getAcademicResult?rollNumber=${roll}`,
    all: `/api/getAllResult?rollNumber=${roll}`,
    backlogs: `/api/getBacklogs?rollNumber=${roll}`,
  };

  try {
    const res = await fetch(`${API_BASE}${endpointMap[view]}`);
    if (token !== activeSearchToken) return;
    const data = await res.json();

    if (res.status === 202) {
      resultSection.classList.add("hidden");
      if (attempt < MAX_POLL_ATTEMPTS) {
        const intervalMs = data.retryAfterMs || POLL_INTERVAL_MS;
        const elapsedSec = Math.max(1, Math.round(((attempt + 1) * intervalMs) / 1000));
        const message =
          attempt < 8
            ? `Fetching your results… (${elapsedSec}s)`
            : `Still checking all semesters for ${roll} — please keep this tab open (${elapsedSec}s)`;
        showBanner(message, true);
        activePollTimer = setTimeout(() => loadView(roll, view, attempt + 1, token), intervalMs);
        return;
      }
      submitBtn.disabled = false;
      submitBtn.textContent = "Get Result";
      showBanner("The university server is taking longer than usual. Please click Get Result to retry.");
      return;
    }

    submitBtn.disabled = false;
    submitBtn.textContent = "Get Result";

    if (!res.ok) {
      resultSection.classList.add("hidden");
      showBanner(data.message || data.detail || "Unable to fetch results right now. Please try again.");
      return;
    }

    cachedViews[cacheKey] = data;
    hideBanner();
    searchSection.classList.add("compact");
    resultSection.classList.remove("hidden");
    printTopBtn.classList.remove("hidden");
    render(view, data);
  } catch {
    if (token !== activeSearchToken) return;
    submitBtn.disabled = false;
    submitBtn.textContent = "Get Result";
    showBanner("Unable to reach the server. Please check your connection and try again.");
  }
}

function renderHeader(details, summary) {
  const cgpaText = summary ? summary.CGPA : "-";
  const creditsText = summary ? summary.credits : "-";
  const backlogsText = summary ? summary.backlogs : "-";
  const regBadge = details.regulation ? ` &bull; ${escapeHtml(details.regulation)}` : "";

  studentHeader.innerHTML = `
    <div class="card">
      <div class="profile-top">
        <h2>${escapeHtml(details.name)}</h2>
        <span style="font-weight:600;color:var(--primary)">${escapeHtml(details.rollNumber)}</span>
      </div>
      <p class="profile-meta">${escapeHtml(details.branch)} &bull; College Code: ${escapeHtml(details.collegeCode)}${regBadge}</p>
      <div class="summary-grid">
        <div class="stat"><small>CGPA</small><strong>${escapeHtml(cgpaText)}</strong></div>
        <div class="stat"><small>Credits</small><strong>${escapeHtml(creditsText)}</strong></div>
        <div class="stat"><small>Backlogs</small><strong>${escapeHtml(backlogsText)}</strong></div>
      </div>
    </div>`;
}

function renderSubjectTable(subjects) {
  const rows = subjects.map((s) => `
    <tr>
      <td><strong>${escapeHtml(s.subjectCode)}</strong></td>
      <td>${escapeHtml(s.subjectName)}</td>
      <td>${escapeHtml(s.internalMarks)}</td>
      <td>${escapeHtml(s.externalMarks)}</td>
      <td>${escapeHtml(s.totalMarks)}</td>
      <td>${gradeBadge(s.grades)}</td>
      <td>${escapeHtml(s.credits)}</td>
    </tr>`).join("");

  return `
    <table>
      <thead>
        <tr>
          <th>Code</th>
          <th>Subject</th>
          <th>Int</th>
          <th>Ext</th>
          <th>Total</th>
          <th>Grade</th>
          <th>Credits</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function render(view, data) {
  const summarySource = cachedViews[`${currentRoll}:academic`]?.results || null;

  if (view === "academic") {
    renderHeader(data.details, data.results);
    resultBody.innerHTML = data.results.semesters.map((sem) => `
      <div class="card">
        <div class="sem-header">
          <h3>Semester ${escapeHtml(sem.semester)}</h3>
          <span class="sem-stats">SGPA: <strong>${escapeHtml(sem.semesterSGPA)}</strong> &bull; Credits: ${escapeHtml(sem.semesterCredits)} &bull; Backlogs: ${escapeHtml(sem.backlogs)}</span>
        </div>
        ${renderSubjectTable(sem.subjects)}
      </div>`).join("");
    return;
  }

  if (view === "all") {
    renderHeader(data.details, summarySource);
    resultBody.innerHTML = data.results.map((sem) => {
      const blocks = sem.exams.map((exam) => `
        <p style="margin:12px 0 6px;font-size:13px;color:var(--muted)">
          Exam Code: <strong style="color:var(--text)">${escapeHtml(exam.examCode)}</strong>
        </p>
        ${renderSubjectTable(exam.subjects)}`).join("");
      return `<div class="card"><div class="sem-header"><h3>Semester ${escapeHtml(sem.semester)}</h3></div>${blocks}</div>`;
    }).join("");
    return;
  }

  if (view === "backlogs") {
    renderHeader(data.details, summarySource || {
      CGPA: "-", credits: "-", backlogs: data.results.totalBacklogs,
    });
    if (data.results.totalBacklogs === 0) {
      resultBody.innerHTML = `<div class="card" style="text-align:center"><span class="badge badge-ok" style="padding:6px 14px;font-size:13px">All clear &mdash; no pending backlogs</span></div>`;
      return;
    }
    resultBody.innerHTML = data.results.semesters.map((sem) => `
      <div class="card">
        <div class="sem-header">
          <h3>Semester ${escapeHtml(sem.semester)}</h3>
          <span class="sem-stats">${escapeHtml(sem.backlogs)} pending</span>
        </div>
        ${renderSubjectTable(sem.subjects)}
      </div>`).join("");
  }
}

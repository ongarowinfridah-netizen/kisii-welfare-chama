/* Kisii University Staff Welfare & Merry-Go-Round Chama - Frontend Logic */

const API_BASE =
  window.location.protocol === "file:" ||
  (window.location.port && window.location.port !== "5000")
    ? "http://127.0.0.1:5000/api"
    : "/api";

const BACKEND_ORIGIN = API_BASE === "/api" ? "" : "http://127.0.0.1:5000";

const WELFARE_RULES = {
  "Member Death": { amount: 50000, relationships: ["self"] },
  "Nuclear Family Death": { amount: 30000, relationships: ["spouse", "child", "parent"] },
  "Extended Family Death": {
    amount: 15000,
    relationships: ["sibling", "grandparent", "uncle", "aunt", "cousin", "in-law"],
  },
  "Member Serious Hospitalisation": { amount: 20000, relationships: ["self"] },
  "Nuclear Family Serious Hospitalisation": {
    amount: 12000,
    relationships: ["spouse", "child", "parent"],
  },
};

/* ---------------------------------------------------------------------------
 * Shared Helpers
 * ------------------------------------------------------------------------ */
function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatKES(amount) {
  return `KES ${Number(amount || 0).toLocaleString()}`;
}

function formatDate(isoStr) {
  if (!isoStr) return "—";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return escapeHtml(isoStr);
  return d.toLocaleDateString("en-KE", { year: "numeric", month: "short", day: "numeric" });
}

function statusBadge(status) {
  const s = (status || "Pending").toLowerCase();
  if (["active", "confirmed", "approved", "paid", "attending"].includes(s)) {
    return `<span class="badge badge-success">${escapeHtml(status)}</span>`;
  }
  if (["rejected", "apology"].includes(s)) {
    return `<span class="badge badge-danger">${escapeHtml(status)}</span>`;
  }
  return `<span class="badge badge-warning">${escapeHtml(status)}</span>`;
}

function showAlert(elementId, message, type = "success") {
  const el = document.getElementById(elementId);
  if (!el) return;
  el.textContent = message;
  el.className = `alert alert-${type}`;
  el.classList.remove("hidden");
  el.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function hideAlert(elementId) {
  const el = document.getElementById(elementId);
  if (el) el.classList.add("hidden");
}

function getToken() {
  return localStorage.getItem("chama_token");
}

function getStoredUser() {
  try {
    return JSON.parse(localStorage.getItem("chama_user") || "null");
  } catch {
    return null;
  }
}

function saveSession(token, user) {
  localStorage.setItem("chama_token", token);
  localStorage.setItem("chama_user", JSON.stringify(user));
}

function clearSession() {
  localStorage.removeItem("chama_token");
  localStorage.removeItem("chama_user");
}

async function apiFetch(path, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}) };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) {
      clearSession();
    }
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function setupTabs() {
  const tabButtons = document.querySelectorAll(".tab-btn");
  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-tab");
      tabButtons.forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const panel = document.getElementById(targetId);
      if (panel) panel.classList.add("active");
    });
  });
}

function setupLogout() {
  const btn = document.getElementById("logoutBtn");
  if (btn) {
    btn.addEventListener("click", () => {
      clearSession();
      window.location.href = "login.html";
    });
  }
}

/* ---------------------------------------------------------------------------
 * Page Initializers
 * ------------------------------------------------------------------------ */
document.addEventListener("DOMContentLoaded", () => {
  const page = document.body.getAttribute("data-page");
  if (page === "index") initIndexPage();
  if (page === "register") initRegisterPage();
  if (page === "login") initLoginPage();
  if (page === "dashboard") initDashboardPage();
  if (page === "admin") initAdminPage();
});

function initIndexPage() {
  const user = getStoredUser();
  const nav = document.getElementById("navLinks");
  if (user && getToken() && nav) {
    const dest = user.role === "admin" ? "admin.html" : "dashboard.html";
    const label = user.role === "admin" ? "Admin Panel" : "My Dashboard";
    nav.innerHTML = `
      <a href="index.html" class="active">Home</a>
      <a href="${dest}">${label}</a>
    `;
  }
}

/* ---------------------------------------------------------------------------
 * Registration Page
 * ------------------------------------------------------------------------ */
function initRegisterPage() {
  const form = document.getElementById("registerForm");
  if (!form) return;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert("registerAlert");

    const password = document.getElementById("password").value;
    const confirmPassword = document.getElementById("confirm_password").value;
    if (password !== confirmPassword) {
      showAlert("registerAlert", "Passwords do not match.", "error");
      return;
    }

    const payload = {
      full_name: document.getElementById("full_name").value.trim(),
      staff_id: document.getElementById("staff_id").value.trim(),
      department: document.getElementById("department").value.trim(),
      phone: document.getElementById("phone").value.trim(),
      email: document.getElementById("email").value.trim(),
      date_joined_university: document.getElementById("date_joined_university").value,
      next_of_kin: {
        name: document.getElementById("next_of_kin_name").value.trim(),
        relationship: document.getElementById("next_of_kin_relationship").value.trim(),
        phone: document.getElementById("next_of_kin_phone").value.trim(),
      },
      password,
      merry_go_round_opt_in: document.getElementById("merry_go_round_opt_in").checked,
      payment_method: document.getElementById("payment_method").value,
      transaction_code: document.getElementById("transaction_code").value.trim(),
    };

    try {
      const res = await apiFetch("/register", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      showAlert("registerAlert", res.message, "success");
      form.reset();
    } catch (err) {
      showAlert("registerAlert", err.message, "error");
    }
  });
}

/* ---------------------------------------------------------------------------
 * Login Page
 * ------------------------------------------------------------------------ */
function initLoginPage() {
  const form = document.getElementById("loginForm");
  if (!form) return;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideAlert("loginAlert");

    const identifier = document.getElementById("identifier").value.trim();
    const password = document.getElementById("password").value;

    try {
      const res = await apiFetch("/login", {
        method: "POST",
        body: JSON.stringify({ identifier, password }),
      });
      saveSession(res.token, res.user);
      window.location.href = res.user.role === "admin" ? "admin.html" : "dashboard.html";
    } catch (err) {
      showAlert("loginAlert", err.message, "error");
    }
  });
}

/* ---------------------------------------------------------------------------
 * Member Dashboard Page
 * ------------------------------------------------------------------------ */
let currentMember = null;

async function initDashboardPage() {
  if (!getToken()) {
    window.location.href = "login.html";
    return;
  }

  setupTabs();
  setupLogout();

  // Default contribution month to current YYYY-MM
  const now = new Date();
  const monthInput = document.getElementById("contribMonth");
  if (monthInput) {
    monthInput.value = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  }

  setupWelfareCalculator();
  setupMemberForms();

  await refreshDashboard();
}

async function refreshDashboard() {
  try {
    const [meData, paymentsData, mgrData, welfareData, meetingsData] = await Promise.all([
      apiFetch("/me"),
      apiFetch("/payments"),
      apiFetch("/merry-go-round"),
      apiFetch("/welfare"),
      apiFetch("/meetings"),
    ]);

    currentMember = meData.user;
    saveSession(getToken(), currentMember);

    renderMemberProfile(meData, meetingsData.meetings || []);
    renderMemberPayments(paymentsData.payments || []);
    renderMemberMgr(mgrData);
    renderMemberWelfare(welfareData.welfare_requests || []);
    renderMemberMeetings(meetingsData.meetings || []);
  } catch (err) {
    showAlert("dashboardAlert", err.message, "error");
    if (!getToken()) {
      setTimeout(() => (window.location.href = "login.html"), 1200);
    }
  }
}

function renderMemberProfile(meData, meetings) {
  const user = meData.user;
  const stats = meData.stats || {};
  const regPay = meData.registration_payment;

  document.getElementById("welcomeName").textContent = `Welcome, ${user.full_name}`;
  document.getElementById("profileMeta").textContent =
    `${user.department} • Staff ID: ${user.staff_id} • Joined University: ${user.date_joined_university || "—"}`;

  const memberBadge = document.getElementById("memberBadge");
  memberBadge.textContent = user.member_number || "No. Pending";

  const statusBadgeEl = document.getElementById("accountStatusBadge");
  statusBadgeEl.textContent = user.status;
  statusBadgeEl.className = `badge ${user.status === "Active" ? "badge-success" : "badge-warning"}`;

  if (user.role === "admin") {
    document.getElementById("adminShortcut").classList.remove("hidden");
  }

  const pendingBanner = document.getElementById("pendingBanner");
  const isActive = user.status === "Active" || user.role === "admin";
  if (!isActive) {
    const payStatus = regPay ? `${regPay.status} (${regPay.method}: ${regPay.transaction_code})` : "Pending";
    pendingBanner.textContent =
      `Account Status: PENDING. Registration fee (KES 2,000) status: ${payStatus}. ` +
      `Contributions, Welfare applications, Merry-Go-Round, and Meeting RSVPs unlock automatically once Admin approves your account and confirms payment.`;
    pendingBanner.classList.remove("hidden");
  } else {
    pendingBanner.classList.add("hidden");
  }

  document.getElementById("submitContribBtn").disabled = !isActive;
  document.getElementById("submitWelfareBtn").disabled = !isActive;
  document.getElementById("toggleMgrBtn").disabled = !isActive;

  document.getElementById("kpiWelfareTotal").textContent = formatKES(stats.total_welfare_contributed);
  document.getElementById("kpiWelfareMonths").textContent = `${stats.welfare_months_count || 0} confirmed months`;
  document.getElementById("kpiMgrTotal").textContent = formatKES(stats.total_mgr_contributed);
  document.getElementById("kpiMgrStatus").textContent = user.merry_go_round_opt_in
    ? "Opted In (KES 1,000/mo)"
    : "Not opted in";
  document.getElementById("kpiClaimsCount").textContent = stats.welfare_requests_count || 0;

  const upcoming = meetings[0];
  document.getElementById("kpiNextMeeting").textContent = upcoming ? upcoming.date : "None scheduled";
}

function renderMemberPayments(payments) {
  const tbody = document.getElementById("myPaymentsBody");
  if (!payments.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">No payment records submitted yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = payments
    .map(
      (p) => `
      <tr>
        <td>${escapeHtml(p.type.replace("_", " ").toUpperCase())}</td>
        <td>${escapeHtml(p.month || "—")}</td>
        <td><strong>${formatKES(p.amount)}</strong></td>
        <td>${escapeHtml(p.method)}<br><small class="muted">${escapeHtml(p.transaction_code)}</small></td>
        <td>${statusBadge(p.status)}${p.admin_remarks ? `<br><small class="muted">${escapeHtml(p.admin_remarks)}</small>` : ""}</td>
      </tr>`
    )
    .join("");
}

function renderMemberMgr(mgr) {
  const optedIn = Boolean(currentMember && currentMember.merry_go_round_opt_in);
  const toggleBtn = document.getElementById("toggleMgrBtn");
  const desc = document.getElementById("mgrOptInDesc");

  toggleBtn.textContent = optedIn ? "Opt Out of Merry-Go-Round" : "Opt In to Merry-Go-Round";
  toggleBtn.className = optedIn ? "btn btn-outline" : "btn btn-primary";
  desc.textContent = optedIn
    ? "You are currently OPTED IN (KES 1,000/month). Your turn follows FIFO order by join date."
    : "Merry-Go-Round is optional (KES 1,000/month). Click Opt In to join the FIFO queue.";

  document.getElementById("mgrCycleNum").textContent = mgr.cycle_number || 1;
  const next = mgr.next_recipient;
  document.getElementById("mgrNextSummary").innerHTML = next
    ? `Next Payout Recipient: <strong>${escapeHtml(next.full_name)} (${escapeHtml(next.member_number || "Member")})</strong> &bull; Expected Monthly Pot: <strong>${formatKES(mgr.expected_pot)}</strong>`
    : "No active participants enrolled yet.";

  const queueBody = document.getElementById("mgrQueueBody");
  if (!mgr.queue || !mgr.queue.length) {
    queueBody.innerHTML = `<tr><td colspan="4" class="muted">Queue is empty.</td></tr>`;
  } else {
    queueBody.innerHTML = mgr.queue
      .map((q) => {
        let cycleTag = `<span class="badge badge-neutral">Queued</span>`;
        if (q.is_next) cycleTag = `<span class="badge badge-warning">Next Up</span>`;
        else if (q.paid_in_current_cycle) cycleTag = `<span class="badge badge-success">Paid This Cycle</span>`;
        return `
          <tr>
            <td>${q.position}</td>
            <td><strong>${escapeHtml(q.full_name)}</strong><br><small class="muted">${escapeHtml(q.member_number || "")}</small></td>
            <td>${formatDate(q.joined_at)}</td>
            <td>${cycleTag}</td>
          </tr>`;
      })
      .join("");
  }

  const payoutsBody = document.getElementById("mgrPayoutsBody");
  const history = mgr.payout_history || [];
  if (!history.length) {
    payoutsBody.innerHTML = `<tr><td colspan="5" class="muted">No payouts recorded yet.</td></tr>`;
  } else {
    payoutsBody.innerHTML = history
      .map(
        (h) => `
        <tr>
          <td>Cycle ${h.cycle_number}</td>
          <td>${escapeHtml(h.member_name)}<br><small class="muted">${escapeHtml(h.member_number || "")}</small></td>
          <td><strong>${formatKES(h.amount)}</strong></td>
          <td>${escapeHtml(h.method)}<br><small class="muted">${escapeHtml(h.transaction_code)}</small></td>
          <td>${formatDate(h.paid_at)}</td>
        </tr>`
      )
      .join("");
  }
}

function renderMemberWelfare(claims) {
  const tbody = document.getElementById("myWelfareBody");
  if (!claims.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="muted">No welfare claims submitted yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = claims
    .map((c) => {
      const proofLink = c.proof_url
        ? `<a href="${BACKEND_ORIGIN}${escapeHtml(c.proof_url)}" target="_blank">View File</a>`
        : escapeHtml(c.proof_reference || "—");
      return `
        <tr>
          <td><strong>${escapeHtml(c.benefit_type)}</strong><br><small class="muted">${escapeHtml(c.relationship)} (${escapeHtml(c.affected_person_name)})</small></td>
          <td><strong>${formatKES(c.amount)}</strong></td>
          <td>${proofLink}</td>
          <td>${statusBadge(c.status)}${c.admin_notes ? `<br><small class="muted">${escapeHtml(c.admin_notes)}</small>` : ""}</td>
        </tr>`;
    })
    .join("");
}

function renderMemberMeetings(meetings) {
  const container = document.getElementById("memberMeetingsList");
  if (!meetings.length) {
    container.innerHTML = `<p class="muted">No monthly meetings scheduled yet.</p>`;
    return;
  }

  const isActive = currentMember && (currentMember.status === "Active" || currentMember.role === "admin");

  container.innerHTML = meetings
    .map((m) => {
      const rsvp = m.my_rsvp;
      const rsvpHtml = rsvp
        ? `Your RSVP: ${statusBadge(rsvp.status)} ${rsvp.apology_reason ? `<small class="muted">(${escapeHtml(rsvp.apology_reason)})</small>` : ""}`
        : `<span class="muted">Not yet responded</span>`;

      const minutesHtml =
        m.minutes_text || m.minutes_file_url
          ? `<div class="minutes-box">
               <strong>Meeting Minutes:</strong>
               ${m.minutes_text ? `<p>${escapeHtml(m.minutes_text)}</p>` : ""}
               ${m.minutes_file_url ? `<a href="${BACKEND_ORIGIN}${escapeHtml(m.minutes_file_url)}" target="_blank" class="btn btn-sm btn-outline">Download Minutes File</a>` : ""}
             </div>`
          : `<div class="minutes-box muted">Minutes not uploaded yet.</div>`;

      return `
        <div class="meeting-card">
          <h4>${escapeHtml(m.title)}</h4>
          <div class="meeting-meta">
            <strong>Last Sunday:</strong> ${escapeHtml(m.date)} at ${escapeHtml(m.time)} (${escapeHtml(m.platform)})<br>
            <strong>Link:</strong> <a href="${escapeHtml(m.meeting_link)}" target="_blank" rel="noopener">Join Online Meeting</a><br>
            <strong>Attending:</strong> ${m.attending_count || 0} &bull; <strong>Apologies:</strong> ${m.apology_count || 0}
          </div>
          <p><strong>Agenda:</strong> ${escapeHtml(m.agenda)}</p>
          <p>${rsvpHtml}</p>
          <div class="action-stack">
            <button type="button" class="btn btn-sm btn-primary" ${isActive ? "" : "disabled"} onclick="rsvpMeeting('${m._id}', 'Attending')">Mark Attending</button>
            <button type="button" class="btn btn-sm btn-outline" ${isActive ? "" : "disabled"} onclick="sendMeetingApology('${m._id}')">Send Apology</button>
          </div>
          ${minutesHtml}
        </div>`;
    })
    .join("");
}

function setupWelfareCalculator() {
  const typeSelect = document.getElementById("welfareType");
  const relSelect = document.getElementById("welfareRelationship");
  const amountBox = document.getElementById("calculatedBenefitAmount");
  if (!typeSelect || !relSelect) return;

  typeSelect.addEventListener("change", () => {
    const rule = WELFARE_RULES[typeSelect.value];
    if (!rule) {
      relSelect.innerHTML = `<option value="">Select benefit type first</option>`;
      amountBox.textContent = "KES 0";
      return;
    }
    amountBox.textContent = formatKES(rule.amount);
    relSelect.innerHTML = rule.relationships
      .map((r) => `<option value="${r}">${r.charAt(0).toUpperCase() + r.slice(1)}</option>`)
      .join("");
  });
}

function setupMemberForms() {
  // Submit monthly contribution
  const contribForm = document.getElementById("contributionForm");
  if (contribForm) {
    contribForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      hideAlert("dashboardAlert");
      try {
        const res = await apiFetch("/contribute", {
          method: "POST",
          body: JSON.stringify({
            category: document.getElementById("contribCategory").value,
            month: document.getElementById("contribMonth").value,
            payment_method: document.getElementById("contribMethod").value,
            transaction_code: document.getElementById("contribCode").value.trim(),
          }),
        });
        showAlert("dashboardAlert", res.message, "success");
        document.getElementById("contribCode").value = "";
        await refreshDashboard();
      } catch (err) {
        showAlert("dashboardAlert", err.message, "error");
      }
    });
  }

  // Toggle MGR opt-in
  const toggleBtn = document.getElementById("toggleMgrBtn");
  if (toggleBtn) {
    toggleBtn.addEventListener("click", async () => {
      hideAlert("dashboardAlert");
      const wantOptIn = !(currentMember && currentMember.merry_go_round_opt_in);
      try {
        const res = await apiFetch("/merry-go-round/opt-in", {
          method: "POST",
          body: JSON.stringify({ opt_in: wantOptIn }),
        });
        showAlert("dashboardAlert", res.message, "success");
        await refreshDashboard();
      } catch (err) {
        showAlert("dashboardAlert", err.message, "error");
      }
    });
  }

  // Apply welfare benefit
  const welfareForm = document.getElementById("welfareForm");
  if (welfareForm) {
    welfareForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      hideAlert("dashboardAlert");

      const formData = new FormData();
      formData.append("benefit_type", document.getElementById("welfareType").value);
      formData.append("relationship", document.getElementById("welfareRelationship").value);
      formData.append("affected_person_name", document.getElementById("affectedPersonName").value.trim());
      formData.append("description", document.getElementById("welfareDescription").value.trim());
      formData.append("proof_reference", document.getElementById("proofReference").value.trim());

      const fileInput = document.getElementById("proofFile");
      if (fileInput.files.length > 0) {
        formData.append("proof_file", fileInput.files[0]);
      }

      try {
        const res = await apiFetch("/welfare/apply", {
          method: "POST",
          body: formData,
        });
        showAlert("dashboardAlert", res.message, "success");
        welfareForm.reset();
        document.getElementById("calculatedBenefitAmount").textContent = "KES 0";
        await refreshDashboard();
      } catch (err) {
        showAlert("dashboardAlert", err.message, "error");
      }
    });
  }
}

window.rsvpMeeting = async function (meetingId, status, apologyReason = "") {
  hideAlert("dashboardAlert");
  try {
    const res = await apiFetch(`/meetings/${meetingId}/rsvp`, {
      method: "POST",
      body: JSON.stringify({ status, apology_reason: apologyReason }),
    });
    showAlert("dashboardAlert", res.message, "success");
    await refreshDashboard();
  } catch (err) {
    showAlert("dashboardAlert", err.message, "error");
  }
};

window.sendMeetingApology = function (meetingId) {
  const reason = prompt("Please enter your apology reason for missing the Last-Sunday meeting:");
  if (reason && reason.trim()) {
    window.rsvpMeeting(meetingId, "Apology", reason.trim());
  }
};

/* ---------------------------------------------------------------------------
 * Admin Control Center Page
 * ------------------------------------------------------------------------ */
async function initAdminPage() {
  const user = getStoredUser();
  if (!getToken() || !user) {
    window.location.href = "login.html";
    return;
  }
  if (user.role !== "admin") {
    window.location.href = "dashboard.html";
    return;
  }

  setupTabs();
  setupLogout();
  setupAdminControls();
  await refreshAdminData();
}

function setupAdminControls() {
  const filter = document.getElementById("paymentStatusFilter");
  if (filter) {
    filter.addEventListener("change", refreshAdminPayments);
  }

  // Meeting auto Last-Sunday preview
  const yearEl = document.getElementById("meetingYear");
  const monthEl = document.getElementById("meetingMonth");
  const now = new Date();
  if (yearEl && monthEl) {
    yearEl.value = now.getFullYear();
    monthEl.value = now.getMonth() + 1;
    const updatePreview = async () => {
      try {
        const data = await apiFetch(
          `/meetings/last-sunday?year=${yearEl.value}&month=${monthEl.value}`
        );
        document.getElementById("autoLastSunday").textContent = data.date;
      } catch {
        document.getElementById("autoLastSunday").textContent = "—";
      }
    };
    yearEl.addEventListener("change", updatePreview);
    monthEl.addEventListener("change", updatePreview);
    updatePreview();
  }

  // Create Meeting Form
  const createMeetingForm = document.getElementById("createMeetingForm");
  if (createMeetingForm) {
    createMeetingForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      hideAlert("adminAlert");
      try {
        const res = await apiFetch("/admin/meetings", {
          method: "POST",
          body: JSON.stringify({
            year: Number(yearEl.value),
            month: Number(monthEl.value),
            title: document.getElementById("meetingTitle").value.trim(),
            time: document.getElementById("meetingTime").value,
            platform: document.getElementById("meetingPlatform").value,
            meeting_link: document.getElementById("meetingLink").value.trim(),
            agenda: document.getElementById("meetingAgenda").value.trim(),
          }),
        });
        showAlert("adminAlert", res.message, "success");
        document.getElementById("meetingTitle").value = "";
        document.getElementById("meetingLink").value = "";
        document.getElementById("meetingAgenda").value = "";
        await refreshAdminData();
      } catch (err) {
        showAlert("adminAlert", err.message, "error");
      }
    });
  }

  // Pay Next Merry-Go-Round Form
  const payNextForm = document.getElementById("payNextForm");
  if (payNextForm) {
    payNextForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      hideAlert("adminAlert");
      try {
        const res = await apiFetch("/admin/merry-go-round/pay-next", {
          method: "POST",
          body: JSON.stringify({
            method: document.getElementById("payNextMethod").value,
            transaction_code: document.getElementById("payNextCode").value.trim(),
            amount: Number(document.getElementById("payNextAmount").value),
            notes: document.getElementById("payNextNotes").value.trim(),
          }),
        });
        showAlert("adminAlert", res.message, "success");
        payNextForm.reset();
        await refreshAdminData();
      } catch (err) {
        showAlert("adminAlert", err.message, "error");
      }
    });
  }
}

async function refreshAdminData() {
  try {
    const [overview, membersData, welfareData, mgrData, meetingsData] = await Promise.all([
      apiFetch("/admin/overview"),
      apiFetch("/admin/members"),
      apiFetch("/admin/welfare"),
      apiFetch("/merry-go-round"),
      apiFetch("/meetings"),
    ]);

    renderAdminOverview(overview);
    renderAdminMembers(membersData.members || []);
    renderAdminWelfare(welfareData.welfare_requests || []);
    renderAdminMgr(mgrData);
    renderAdminMeetings(meetingsData.meetings || []);
    await refreshAdminPayments();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
}

async function refreshAdminPayments() {
  const filter = document.getElementById("paymentStatusFilter");
  const statusVal = filter ? filter.value : "All";
  const query = statusVal !== "All" ? `?status=${encodeURIComponent(statusVal)}` : "";
  const data = await apiFetch(`/admin/payments${query}`);
  renderAdminPayments(data.payments || []);
}

function renderAdminOverview(ov) {
  document.getElementById("admTotalMembers").textContent = ov.total_members || 0;
  document.getElementById("admMemberBreakdown").textContent =
    `${ov.active_members || 0} active / ${ov.pending_members || 0} pending`;
  document.getElementById("admPendingPayments").textContent = ov.pending_payments || 0;
  document.getElementById("admWelfareBalance").textContent = formatKES(ov.funds?.welfare_balance || 0);
  document.getElementById("admWelfareSub").textContent =
    `Reg+Welfare: ${formatKES((ov.funds?.registration_collected || 0) + (ov.funds?.welfare_collected || 0))}`;
  document.getElementById("admPendingWelfare").textContent = ov.pending_welfare || 0;
}

function renderAdminMembers(members) {
  const tbody = document.getElementById("admMembersBody");
  if (!members.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No staff members registered yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = members
    .map((m) => {
      const reg = m.registration_payment;
      const regText = reg
        ? `${statusBadge(reg.status)}<br><small class="muted">${escapeHtml(reg.method)}: ${escapeHtml(reg.transaction_code)}</small>`
        : `<span class="muted">No record</span>`;

      const nok = m.next_of_kin || {};
      const actions = [];
      if (!m.is_approved && m.status !== "Rejected") {
        actions.push(
          `<button type="button" class="btn btn-sm btn-primary" onclick="approveMember('${m._id}')">Approve Member</button>`
        );
      }
      if (reg && reg.status === "Pending") {
        actions.push(
          `<button type="button" class="btn btn-sm btn-outline" onclick="confirmPayment('${reg._id}')">Confirm Payment</button>`
        );
      }
      if (m.status === "Pending") {
        actions.push(
          `<button type="button" class="btn btn-sm btn-danger" onclick="rejectMember('${m._id}')">Reject</button>`
        );
      }

      return `
        <tr>
          <td><strong>${escapeHtml(m.member_number || "Pending")}</strong></td>
          <td>
            <strong>${escapeHtml(m.full_name)}</strong><br>
            <small class="muted">${escapeHtml(m.staff_id)} &bull; ${escapeHtml(m.department)}</small><br>
            <small class="muted">${escapeHtml(m.email)} &bull; ${escapeHtml(m.phone)}</small>
          </td>
          <td>
            Joined: ${escapeHtml(m.date_joined_university || "—")}<br>
            <small class="muted">NOK: ${escapeHtml(nok.name || "—")} (${escapeHtml(nok.relationship || "—")}) ${escapeHtml(nok.phone || "")}</small>
          </td>
          <td>${regText}</td>
          <td>${statusBadge(m.status)}<br><small class="muted">${m.is_approved ? "Approved" : "Not Approved"}</small></td>
          <td><div class="action-stack">${actions.join("") || '<span class="muted">Completed</span>'}</div></td>
        </tr>`;
    })
    .join("");
}

function renderAdminPayments(payments) {
  const tbody = document.getElementById("admPaymentsBody");
  if (!payments.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No matching payments found.</td></tr>`;
    return;
  }

  tbody.innerHTML = payments
    .map((p) => {
      const actions =
        p.status === "Pending"
          ? `<div class="action-stack">
               <button type="button" class="btn btn-sm btn-primary" onclick="confirmPayment('${p._id}')">Confirm</button>
               <button type="button" class="btn btn-sm btn-danger" onclick="rejectPayment('${p._id}')">Reject</button>
             </div>`
          : `<span class="muted">${escapeHtml(p.confirmed_by || "Reviewed")}</span>`;

      return `
        <tr>
          <td><strong>${escapeHtml(p.member_name)}</strong><br><small class="muted">${escapeHtml(p.member_number || p.staff_id || "")}</small></td>
          <td>${escapeHtml(p.description || p.type)}</td>
          <td><strong>${formatKES(p.amount)}</strong></td>
          <td>${escapeHtml(p.method)}<br><small class="muted">${escapeHtml(p.transaction_code)}</small></td>
          <td>${statusBadge(p.status)}</td>
          <td>${actions}</td>
        </tr>`;
    })
    .join("");
}

function renderAdminWelfare(claims) {
  const tbody = document.getElementById("admWelfareBody");
  if (!claims.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No welfare benefit applications yet.</td></tr>`;
    return;
  }

  tbody.innerHTML = claims
    .map((c) => {
      const proofHtml = c.proof_url
        ? `<a href="${BACKEND_ORIGIN}${escapeHtml(c.proof_url)}" target="_blank">Open Proof File</a>`
        : escapeHtml(c.proof_reference || "—");

      const actions =
        c.status === "Pending"
          ? `<div class="action-stack">
               <button type="button" class="btn btn-sm btn-primary" onclick="approveWelfare('${c._id}')">Approve</button>
               <button type="button" class="btn btn-sm btn-danger" onclick="rejectWelfare('${c._id}')">Reject</button>
             </div>`
          : `<span class="muted">${escapeHtml(c.reviewed_by || "Reviewed")}${c.payout_transaction_code ? `<br>${escapeHtml(c.payout_transaction_code)}` : ""}</span>`;

      return `
        <tr>
          <td><strong>${escapeHtml(c.member_name)}</strong><br><small class="muted">${escapeHtml(c.member_number || "")} &bull; ${escapeHtml(c.department || "")}</small></td>
          <td><strong>${escapeHtml(c.benefit_type)}</strong><br><small class="muted">Relation: ${escapeHtml(c.relationship)} (${escapeHtml(c.affected_person_name)})</small></td>
          <td><strong>${formatKES(c.amount)}</strong></td>
          <td>${escapeHtml(c.description || "—")}<br>${proofHtml}</td>
          <td>${statusBadge(c.status)}</td>
          <td>${actions}</td>
        </tr>`;
    })
    .join("");
}

function renderAdminMgr(mgr) {
  const nextBox = document.getElementById("admMgrNextCard");
  const next = mgr.next_recipient;
  const payBtn = document.getElementById("payNextBtn");
  const amtInput = document.getElementById("payNextAmount");

  if (next) {
    nextBox.innerHTML = `
      <strong>Cycle ${mgr.cycle_number} &mdash; Next Recipient in FIFO Queue:</strong><br>
      ${escapeHtml(next.full_name)} (<code>${escapeHtml(next.member_number || "Member")}</code>)<br>
      <small class="muted">Phone: ${escapeHtml(next.phone)} &bull; Joined MGR: ${formatDate(next.merry_go_round_joined_at || next.created_at)}</small><br>
      <strong>Expected Pot (${mgr.total_participants} participants &times; KES 1,000): ${formatKES(mgr.expected_pot)}</strong>
    `;
    amtInput.value = mgr.expected_pot;
    payBtn.disabled = false;
  } else {
    nextBox.innerHTML = `<span class="muted">No active members have opted in to Merry-Go-Round yet.</span>`;
    amtInput.value = "";
    payBtn.disabled = true;
  }

  const queueBody = document.getElementById("admMgrQueueBody");
  if (!mgr.queue || !mgr.queue.length) {
    queueBody.innerHTML = `<tr><td colspan="4" class="muted">No participants in queue.</td></tr>`;
  } else {
    queueBody.innerHTML = mgr.queue
      .map((q) => {
        let tag = `<span class="badge badge-neutral">Queued</span>`;
        if (q.is_next) tag = `<span class="badge badge-warning">Next Up</span>`;
        else if (q.paid_in_current_cycle) tag = `<span class="badge badge-success">Paid Cycle ${mgr.cycle_number}</span>`;
        return `
          <tr>
            <td>${q.position}</td>
            <td><strong>${escapeHtml(q.full_name)}</strong><br><small class="muted">${escapeHtml(q.member_number || "")}</small></td>
            <td>${formatDate(q.joined_at)}</td>
            <td>${tag}</td>
          </tr>`;
      })
      .join("");
  }

  const payoutsBody = document.getElementById("admMgrPayoutsBody");
  const history = mgr.payout_history || [];
  if (!history.length) {
    payoutsBody.innerHTML = `<tr><td colspan="6" class="muted">No payouts made yet.</td></tr>`;
  } else {
    payoutsBody.innerHTML = history
      .map(
        (h) => `
        <tr>
          <td>Cycle ${h.cycle_number}</td>
          <td><strong>${escapeHtml(h.member_name)}</strong> (${escapeHtml(h.member_number || "")})</td>
          <td><strong>${formatKES(h.amount)}</strong></td>
          <td>${escapeHtml(h.method)} &bull; <code>${escapeHtml(h.transaction_code)}</code></td>
          <td>${escapeHtml(h.paid_by || "Admin")}</td>
          <td>${formatDate(h.paid_at)}</td>
        </tr>`
      )
      .join("");
  }
}

function renderAdminMeetings(meetings) {
  const container = document.getElementById("admMeetingsList");
  if (!meetings.length) {
    container.innerHTML = `<p class="muted">No meetings scheduled yet.</p>`;
    return;
  }

  container.innerHTML = meetings
    .map((m) => {
      const attendance = m.attendance || [];
      const attendanceSummary = attendance.length
        ? attendance
            .map(
              (a) =>
                `<li>${escapeHtml(a.member_name)} (${escapeHtml(a.member_number || "")}): ${statusBadge(a.status)}${a.apology_reason ? ` - ${escapeHtml(a.apology_reason)}` : ""}</li>`
            )
            .join("")
        : `<li class="muted">No responses yet.</li>`;

      return `
        <div class="meeting-card">
          <h4>${escapeHtml(m.title)}</h4>
          <div class="meeting-meta">
            <strong>Last Sunday:</strong> ${escapeHtml(m.date)} at ${escapeHtml(m.time)} (${escapeHtml(m.platform)})<br>
            <a href="${escapeHtml(m.meeting_link)}" target="_blank">${escapeHtml(m.meeting_link)}</a>
          </div>
          <p><strong>Agenda:</strong> ${escapeHtml(m.agenda)}</p>
          <details>
            <summary>Attendance (${m.attending_count || 0}) &amp; Apologies (${m.apology_count || 0})</summary>
            <ul>${attendanceSummary}</ul>
          </details>
          <div class="minutes-box">
            ${m.minutes_text ? `<p><strong>Saved Minutes:</strong> ${escapeHtml(m.minutes_text)}</p>` : ""}
            ${m.minutes_file_url ? `<p><a href="${BACKEND_ORIGIN}${escapeHtml(m.minutes_file_url)}" target="_blank">Download Current Minutes File</a></p>` : ""}
            <form class="stack-form" onsubmit="uploadMeetingMinutes(event, '${m._id}')">
              <textarea name="minutes_text" rows="2" placeholder="Write or update meeting minutes summary...">${escapeHtml(m.minutes_text || "")}</textarea>
              <input type="file" name="minutes_file" accept=".pdf,.doc,.docx,.txt,.png,.jpg" />
              <button type="submit" class="btn btn-sm btn-primary">Upload Minutes</button>
            </form>
          </div>
        </div>`;
    })
    .join("");
}

/* Admin Action Handlers */
window.approveMember = async function (memberId) {
  hideAlert("adminAlert");
  try {
    const res = await apiFetch(`/admin/members/${memberId}/approve`, { method: "POST" });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

window.rejectMember = async function (memberId) {
  if (!confirm("Reject this member registration?")) return;
  hideAlert("adminAlert");
  try {
    const res = await apiFetch(`/admin/members/${memberId}/reject`, { method: "POST" });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

window.confirmPayment = async function (paymentId) {
  hideAlert("adminAlert");
  try {
    const res = await apiFetch(`/admin/payments/${paymentId}/confirm`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

window.rejectPayment = async function (paymentId) {
  const remarks = prompt("Enter reason for rejecting this payment:", "Transaction code not found.");
  if (remarks === null) return;
  hideAlert("adminAlert");
  try {
    const res = await apiFetch(`/admin/payments/${paymentId}/reject`, {
      method: "POST",
      body: JSON.stringify({ admin_remarks: remarks }),
    });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

window.approveWelfare = async function (requestId) {
  const payoutMethod = prompt("Optional disbursement method (M-Pesa or Bank Transfer), or leave blank:", "M-Pesa");
  if (payoutMethod === null) return;
  const payoutCode = prompt("Optional disbursement transaction code (leave blank if disbursing later):", "");
  if (payoutCode === null) return;
  const notes = prompt("Approval remarks (optional):", "Approved by Welfare Committee") || "";

  hideAlert("adminAlert");
  try {
    const res = await apiFetch(`/admin/welfare/${requestId}/approve`, {
      method: "POST",
      body: JSON.stringify({
        payout_method: payoutMethod.trim(),
        payout_transaction_code: payoutCode.trim(),
        admin_notes: notes.trim(),
      }),
    });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

window.rejectWelfare = async function (requestId) {
  const notes = prompt("Enter reason for rejecting this welfare claim:", "Insufficient supporting proof.");
  if (notes === null) return;
  hideAlert("adminAlert");
  try {
    const res = await apiFetch(`/admin/welfare/${requestId}/reject`, {
      method: "POST",
      body: JSON.stringify({ admin_notes: notes.trim() }),
    });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

window.uploadMeetingMinutes = async function (event, meetingId) {
  event.preventDefault();
  hideAlert("adminAlert");
  const form = event.target;
  const formData = new FormData(form);
  try {
    const res = await apiFetch(`/admin/meetings/${meetingId}/minutes`, {
      method: "POST",
      body: formData,
    });
    showAlert("adminAlert", res.message, "success");
    await refreshAdminData();
  } catch (err) {
    showAlert("adminAlert", err.message, "error");
  }
};

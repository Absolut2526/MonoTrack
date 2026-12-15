let currentDays = 30;
let allTransactions = [];

const fmtUah = (val) =>
  Number(val || 0).toLocaleString("uk-UA", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }) + " ₴";

function getKey() {
  return localStorage.getItem("monotrack_key") || "";
}

function showBanner(msg, isSuccess = false) {
  const el = document.getElementById("banner-msg");
  el.textContent = msg;
  el.classList.remove("hidden", "success");
  if (isSuccess) el.classList.add("success");
}

function hideBanner() {
  document.getElementById("banner-msg").classList.add("hidden");
}

function renderTransactions(list) {
  const container = document.getElementById("tx-list");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">Операцій за цей період немає.</div>`;
    return;
  }
  container.innerHTML = list
    .map((tx) => {
      const isNeg = tx.amount < 0;
      const sign = isNeg ? "" : "+";
      return `
        <div class="tx-item">
          <div class="tx-left">
            <div class="tx-emoji">${tx.emoji}</div>
            <div class="tx-info">
              <div class="tx-desc">${escapeHtml(tx.description)}</div>
              <div class="tx-meta">${tx.category} · ${tx.timeFormatted}</div>
            </div>
          </div>
          <div class="tx-amount ${isNeg ? "neg" : "pos"}">${sign}${fmtUah(tx.amountUah)}</div>
        </div>
      `;
    })
    .join("");
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function loadDashboard(force = false) {
  hideBanner();
  try {
    const res = await fetch(`/api/dashboard?days=${currentDays}&force=${force}`, {
      headers: { "X-Dashboard-Key": getKey() },
    });
    if (res.status === 401) {
      document.getElementById("auth-modal").classList.remove("hidden");
      return;
    }
    const data = await res.json();
    if (!res.ok) {
      showBanner(data.detail || "Помилка завантаження даних");
      return;
    }

    document.getElementById("owner-name").textContent = data.owner || "Monobank";
    const mainAcc = (data.accounts || [])[0];
    if (mainAcc) {
      document.getElementById("balance-val").textContent = fmtUah(mainAcc.balanceUah);
      const own = mainAcc.balanceUah - mainAcc.creditLimitUah;
      document.getElementById("own-funds-val").textContent = `Власні кошти: ${fmtUah(own)}`;
    }

    const s = data.summary;
    document.getElementById("spent-val").textContent = fmtUah(s.spentUah);
    document.getElementById("tx-count-val").textContent = `Операцій: ${s.txCount}`;
    document.getElementById("income-val").textContent = fmtUah(s.incomeUah);
    const divisor = Math.max(1, currentDays || 1);
    document.getElementById("avg-val").textContent = `У середньому/день: ${fmtUah(s.spentUah / divisor)}`;

    const jarsSec = document.getElementById("jars-section");
    if (data.jars && data.jars.length) {
      jarsSec.classList.remove("hidden");
      document.getElementById("jars-list").innerHTML = data.jars
        .map(
          (j) => `
          <div class="jar-item">
            <div class="jar-title">${escapeHtml(j.title)}</div>
            <div class="jar-bal">${fmtUah(j.balanceUah)}</div>
          </div>`
        )
        .join("");
    } else {
      jarsSec.classList.add("hidden");
    }

    const catEl = document.getElementById("categories-list");
    if (!s.categories.length) {
      catEl.innerHTML = `<div class="empty-state">Витрат за цей період немає.</div>`;
    } else {
      catEl.innerHTML = s.categories
        .map(
          (c) => `
          <div class="cat-row">
            <div class="cat-top">
              <span>${c.emoji} ${escapeHtml(c.category)}</span>
              <span><strong>${fmtUah(c.amountUah)}</strong> (${c.percent}%)</span>
            </div>
            <div class="cat-bar-bg">
              <div class="cat-bar-fill" style="width: ${Math.min(100, c.percent)}%"></div>
            </div>
          </div>`
        )
        .join("");
    }

    allTransactions = s.transactions || [];
    renderTransactions(allTransactions);
  } catch (err) {
    showBanner(`Помилка мережі: ${err.message}`);
  }
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    currentDays = Number(btn.dataset.days);
    loadDashboard();
  });
});

document.getElementById("refresh-btn").addEventListener("click", () => loadDashboard(true));

document.getElementById("search-input").addEventListener("input", (e) => {
  const q = e.target.value.trim().toLowerCase();
  const filtered = allTransactions.filter(
    (t) =>
      t.description.toLowerCase().includes(q) ||
      t.category.toLowerCase().includes(q)
  );
  renderTransactions(filtered);
});

document.getElementById("setup-webhooks-btn").addEventListener("click", async () => {
  try {
    const res = await fetch("/api/setup-webhooks", {
      method: "POST",
      headers: { "X-Dashboard-Key": getKey() },
    });
    const data = await res.json();
    if (!res.ok) {
      showBanner(data.detail || "Не вдалося налаштувати webhooks");
      return;
    }
    showBanner(`Webhooks активовано для ${data.baseUrl}`, true);
  } catch (err) {
    showBanner(`Помилка: ${err.message}`);
  }
});

document.getElementById("auth-submit").addEventListener("click", async () => {
  const key = document.getElementById("key-input").value.trim();
  localStorage.setItem("monotrack_key", key);
  document.getElementById("auth-modal").classList.add("hidden");
  await loadDashboard();
});

(async () => {
  const authRes = await fetch("/api/auth-required");
  const { required } = await authRes.json();
  if (required && !getKey()) {
    document.getElementById("auth-modal").classList.remove("hidden");
  } else {
    await loadDashboard();
  }
})();

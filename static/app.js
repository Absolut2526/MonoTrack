let currentDays = 30;
let cleanOnly = localStorage.getItem("monotrack_clean") !== "false";
let allTransactions = [];
let currentLimits = {};
let weekdayLabels = {
  mon: "Пн", tue: "Вт", wed: "Ср", thu: "Чт", fri: "Пт", sat: "Сб", sun: "Нд"
};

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
    const res = await fetch(`/api/dashboard?days=${currentDays}&clean=${cleanOnly}&force=${force}`, {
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
    const accs = data.accounts || [];
    const mainAcc = accs.find((a) => (a.type || "").toLowerCase() === "black") || accs[0];
    if (mainAcc) {
      document.getElementById("balance-val").textContent = fmtUah(mainAcc.balanceUah);
      const own = mainAcc.balanceUah - mainAcc.creditLimitUah;
      document.getElementById("own-funds-val").textContent = `Власні кошти: ${fmtUah(own)}`;
    }
    if (data.cashUah !== undefined) {
      document.getElementById("cash-val").textContent = fmtUah(data.cashUah);
    }

    const s = data.summary;
    document.getElementById("spent-val").textContent = fmtUah(s.spentUah);
    document.getElementById("tx-count-val").textContent = `Операцій: ${s.txCount}`;
    document.getElementById("income-val").textContent = fmtUah(s.incomeUah);
    const divisor = Math.max(1, currentDays || 1);
    document.getElementById("avg-val").textContent = `У середньому/день: ${fmtUah(s.spentUah / divisor)}`;

    const diffEl = document.getElementById("spent-diff");
    const cmp = s.comparison;
    if (cmp && cmp.diffPct !== null && cmp.diffPct !== undefined) {
      diffEl.classList.remove("hidden", "up", "down");
      const isUp = cmp.diffPct > 0;
      diffEl.classList.add(isUp ? "up" : "down");
      const arrow = isUp ? "📈" : "📉";
      const sign = isUp ? "+" : "";
      diffEl.textContent = `${arrow} ${sign}${cmp.diffPct}% vs ${cmp.label}`;
    } else {
      diffEl.classList.add("hidden");
    }

    // Budget plan
    if (data.budgetPlan) {
      const bp = data.budgetPlan;
      document.getElementById("budget-daily-val").textContent = `${fmtUah(bp.dailySafeUah)} / день`;
      document.getElementById("budget-days-val").textContent = `До ${bp.endLabel} (${bp.nextResetDate}): ${bp.daysLeft} дн. · витрачено ${fmtUah(bp.spentThisWeekUah)}`;
      document.getElementById("budget-avail-val").textContent = `Вільно: ${fmtUah(bp.availableUah)} (ціль залишку: ${fmtUah(bp.targetSaveUah)})`;
      document.getElementById("budget-end-select").value = bp.endWeekday || "fri";
      document.getElementById("budget-weekly-input").value = bp.weeklyAllowanceUah;
      document.getElementById("budget-save-input").value = bp.targetSaveUah;
    }

    // Subscriptions
    renderSubscriptions(s.subscriptions);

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

    // Daily limit today
    if (data.limits) currentLimits = data.limits;
    if (data.weekdayLabels) weekdayLabels = data.weekdayLabels;
    renderLimitsEditor();

    const t = s.today || { weekday: "mon", spentUah: 0, limitUah: 0 };
    document.getElementById("today-wd-label").textContent = weekdayLabels[t.weekday] || t.weekday;
    const lim = Number(t.limitUah || 0);
    const spentToday = Number(t.spentUah || 0);
    const pct = lim > 0 ? Math.round((spentToday / lim) * 100) : 0;
    const bar = document.getElementById("today-limit-bar");
    bar.style.width = `${Math.min(100, pct)}%`;
    bar.classList.remove("warn", "over");
    if (lim > 0 && spentToday > lim) bar.classList.add("over");
    else if (lim > 0 && pct >= 80) bar.classList.add("warn");

    document.getElementById("today-limit-pct").textContent = lim > 0 ? `${pct}%` : "Без ліміту";
    document.getElementById("today-limit-text").textContent =
      lim > 0
        ? `Витрачено ${fmtUah(spentToday)} з ${fmtUah(lim)}`
        : `Витрачено ${fmtUah(spentToday)} (ліміт не задано)`;

    // Daily chart
    renderDailyChart(s.daily || []);

    // Top merchants
    renderMerchants(s.merchants || []);
  } catch (err) {
    showBanner(`Помилка мережі: ${err.message}`);
  }
}

async function runAiAnalysis(question = "") {
  const outEl = document.getElementById("ai-output");
  const btn = document.getElementById("ai-analyze-btn");
  const askBtn = document.getElementById("ai-ask-btn");
  btn.disabled = true;
  askBtn.disabled = true;
  outEl.classList.remove("hidden");
  outEl.textContent = "⏳ Аналізую твої витрати...";

  try {
    const res = await fetch("/api/ai-analyze", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Dashboard-Key": getKey(),
      },
      body: JSON.stringify({ days: currentDays, clean: cleanOnly, question }),
    });
    const data = await res.json();
    if (!res.ok) {
      outEl.textContent = `⚠️ ${data.detail || "Помилка ШІ-аналізу"}`;
      return;
    }
    outEl.textContent = data.advice;
  } catch (err) {
    outEl.textContent = `⚠️ Помилка мережі: ${err.message}`;
  } finally {
    btn.disabled = false;
    askBtn.disabled = false;
  }
}

document.getElementById("ai-analyze-btn").addEventListener("click", () => runAiAnalysis(""));
document.getElementById("ai-ask-btn").addEventListener("click", () => {
  const q = document.getElementById("ai-question-input").value.trim();
  runAiAnalysis(q);
});
document.getElementById("ai-question-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    runAiAnalysis(e.target.value.trim());
  }
});

function renderSubscriptions(subs) {
  const listEl = document.getElementById("subs-list");
  const totalEl = document.getElementById("subs-total");
  if (!subs || !subs.items || !subs.items.length) {
    totalEl.textContent = "0 ₴/міс";
    listEl.innerHTML = `<div class="empty-state">Регулярних списань поки не знайдено.</div>`;
    return;
  }
  totalEl.textContent = `${fmtUah(subs.monthlyTotalUah)}/міс · ~${fmtUah(subs.yearlyTotalUah)}/рік`;
  listEl.innerHTML = subs.items
    .map(
      (item) => `
      <div class="sub-item">
        <div>
          <div class="tx-desc">${item.emoji} ${escapeHtml(item.name)}</div>
          <div class="tx-meta">Останнє: ${item.lastDate} (${item.count}x)</div>
        </div>
        <div class="tx-amount neg">${fmtUah(item.amountUah)}</div>
      </div>`
    )
    .join("");
}

document.getElementById("toggle-budget-btn").addEventListener("click", () => {
  document.getElementById("budget-editor").classList.toggle("hidden");
});

document.getElementById("save-budget-btn").addEventListener("click", async () => {
  const endWeekday = document.getElementById("budget-end-select").value || "fri";
  const weeklyAllowanceUah = Number(document.getElementById("budget-weekly-input").value || 0);
  const targetSaveUah = Number(document.getElementById("budget-save-input").value || 0);
  try {
    const res = await fetch("/api/budget", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Dashboard-Key": getKey(),
      },
      body: JSON.stringify({ allowanceWeekday: "mon", endWeekday, weeklyAllowanceUah, targetSaveUah }),
    });
    if (!res.ok) {
      showBanner("Не вдалося зберегти бюджет");
      return;
    }
    document.getElementById("budget-editor").classList.add("hidden");
    showBanner("Налаштування бюджету збережено!", true);
    await loadDashboard(false);
  } catch (err) {
    showBanner(`Помилка: ${err.message}`);
  }
});

function renderDailyChart(daily) {
  const el = document.getElementById("daily-chart");
  if (!daily.length) {
    el.innerHTML = `<div class="empty-state">Немає даних для графіка.</div>`;
    return;
  }
  const maxVal = Math.max(100, ...daily.map((d) => d.spentUah));
  el.innerHTML = daily
    .map((d) => {
      const h = Math.max(3, Math.round((d.spentUah / maxVal) * 100));
      const isOver = d.limitUah > 0 && d.spentUah > d.limitUah;
      const wd = weekdayLabels[d.weekday] || "";
      const title = `${d.label} (${wd}): ${fmtUah(d.spentUah)} / ліміт ${fmtUah(d.limitUah)}`;
      return `
        <div class="day-col" title="${title}">
          <div class="day-bar-wrap">
            <div class="day-bar ${isOver ? "over" : ""}" style="height: ${h}%"></div>
          </div>
          <div class="day-label">${d.label}</div>
        </div>
      `;
    })
    .join("");
}

function renderMerchants(merchants) {
  const el = document.getElementById("merchants-list");
  if (!merchants.length) {
    el.innerHTML = `<div class="empty-state">Покупок за цей період немає.</div>`;
    return;
  }
  const maxAmt = Math.max(1, merchants[0].amountUah);
  el.innerHTML = merchants
    .map((m) => {
      const pct = Math.round((m.amountUah / maxAmt) * 100);
      return `
        <div class="cat-row">
          <div class="cat-top">
            <span>${m.emoji} ${escapeHtml(m.name)} (${m.count}x)</span>
            <span><strong>${fmtUah(m.amountUah)}</strong></span>
          </div>
          <div class="cat-bar-bg">
            <div class="cat-bar-fill" style="width: ${pct}%"></div>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderLimitsEditor() {
  const keys = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
  document.getElementById("limits-inputs").innerHTML = keys
    .map(
      (k) => `
      <div class="limit-field">
        <label>${weekdayLabels[k] || k} (₴)</label>
        <input type="number" min="0" step="50" data-wd="${k}" value="${currentLimits[k] ?? 0}" />
      </div>
    `
    )
    .join("");
}

document.getElementById("toggle-limits-btn").addEventListener("click", () => {
  document.getElementById("limits-editor").classList.toggle("hidden");
});

document.getElementById("save-limits-btn").addEventListener("click", async () => {
  const updated = {};
  document.querySelectorAll("#limits-inputs input").forEach((inp) => {
    updated[inp.dataset.wd] = Number(inp.value || 0);
  });
  try {
    const res = await fetch("/api/limits", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Dashboard-Key": getKey(),
      },
      body: JSON.stringify({ limits: updated }),
    });
    if (!res.ok) {
      showBanner("Не вдалося зберегти ліміти");
      return;
    }
    document.getElementById("limits-editor").classList.add("hidden");
    showBanner("Ліміти по днях збережено!", true);
    await loadDashboard(false);
  } catch (err) {
    showBanner(`Помилка: ${err.message}`);
  }
});

async function updateCash(delta) {
  try {
    const res = await fetch("/api/cash", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Dashboard-Key": getKey(),
      },
      body: JSON.stringify({ delta }),
    });
    const data = await res.json();
    if (res.ok) {
      document.getElementById("cash-val").textContent = fmtUah(data.cashUah);
      await loadDashboard(false);
    }
  } catch (err) {
    showBanner(`Помилка: ${err.message}`);
  }
}

document.querySelectorAll("[data-cash-delta]").forEach((btn) => {
  btn.addEventListener("click", () => updateCash(Number(btn.dataset.cashDelta)));
});

document.getElementById("cash-add-btn").addEventListener("click", () => {
  const v = Number(document.getElementById("cash-custom-input").value || 0);
  if (v > 0) {
    updateCash(v);
    document.getElementById("cash-custom-input").value = "";
  }
});

document.getElementById("cash-sub-btn").addEventListener("click", () => {
  const v = Number(document.getElementById("cash-custom-input").value || 0);
  if (v > 0) {
    updateCash(-v);
    document.getElementById("cash-custom-input").value = "";
  }
});

const cleanBtn = document.getElementById("clean-toggle-btn");
cleanBtn.classList.toggle("active", cleanOnly);
cleanBtn.addEventListener("click", () => {
  cleanOnly = !cleanOnly;
  localStorage.setItem("monotrack_clean", String(cleanOnly));
  cleanBtn.classList.toggle("active", cleanOnly);
  loadDashboard(false);
});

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

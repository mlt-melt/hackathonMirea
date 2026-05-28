let pendingConfirm = null;

const escapeHtml = (value) =>
  String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");

const showNotice = (msg) => {
  const notice = document.createElement("div");
  notice.className = "notice";
  notice.textContent = msg;
  const content = document.querySelector(".content");
  if (content) {
    content.insertBefore(notice, content.firstChild);
  }
  setTimeout(() => {
    notice.classList.add("hide");
    setTimeout(() => notice.remove(), 500);
  }, 7000);
};

const cleanupNoticeParam = () => {
  const urlParams = new URL(window.location.href);
  if (urlParams.searchParams.has("notice")) {
    urlParams.searchParams.delete("notice");
    window.history.replaceState({}, "", urlParams);
  }
};

const initNotice = () => {
  document.querySelectorAll(".notice:not([data-bound])").forEach((noticeEl) => {
    noticeEl.dataset.bound = "1";
    setTimeout(() => {
      noticeEl.classList.add("hide");
      setTimeout(() => noticeEl.remove(), 500);
    }, 7000);
  });
};

const setActiveTab = (tabId) => {
  document.querySelectorAll(".tab-button").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-content").forEach((section) => {
    section.classList.toggle("active", section.dataset.tab === tabId);
  });
  document.querySelectorAll(".tabs").forEach((tabs) => {
    tabs.classList.toggle("tabs-hidden", tabId === "summary");
  });
  if (tabId) {
    document.body.dataset.activeTab = tabId;
    const url = new URL(window.location.href);
    url.searchParams.set("tab", tabId);
    window.history.replaceState({}, "", url);
  }
};

const initTabs = () => {
  const tabButtons = document.querySelectorAll(".tab-button");
  if (!tabButtons.length) return;
  setActiveTab(document.body.dataset.activeTab || "overview");
};

const openModalElement = (modal) => {
  if (!modal) return;
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("modal-open");
  if (modal.id === "setup-wizard-modal") {
    saveWizardState(modal, { open: true });
  }
};

const closeModalElement = (modal) => {
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
  if (!document.querySelector(".modal.open")) {
    document.body.classList.remove("modal-open");
  }
};

const getWizardModal = (wizard) => wizard?.closest?.("#setup-wizard-modal") || wizard;

const getWizardStorageKeys = (wizard) => {
  const modal = getWizardModal(wizard);
  const projectId = modal?.dataset.projectId || "default";
  return {
    dismissed: `setupWizardDismissed:${projectId}`,
    open: `setupWizardOpen:${projectId}`,
    step: `setupWizardStep:${projectId}`,
  };
};

const saveWizardState = (wizard, state = {}) => {
  const keys = getWizardStorageKeys(wizard);
  if (Object.prototype.hasOwnProperty.call(state, "open")) {
    if (state.open) localStorage.setItem(keys.open, "1");
    else localStorage.removeItem(keys.open);
  }
  if (Object.prototype.hasOwnProperty.call(state, "step")) {
    localStorage.setItem(keys.step, String(state.step));
  }
};

const askConfirm = (message) =>
  new Promise((resolve) => {
    const modal = document.getElementById("confirm-modal");
    if (!modal) {
      resolve(window.confirm(message));
      return;
    }
    const messageEl = modal.querySelector("[data-confirm-message]");
    if (messageEl) messageEl.textContent = message || "Выполнить действие?";
    pendingConfirm = resolve;
    openModalElement(modal);
  });

const resolveConfirm = (value) => {
  const modal = document.getElementById("confirm-modal");
  closeModalElement(modal);
  if (pendingConfirm) {
    pendingConfirm(value);
    pendingConfirm = null;
  }
};

const replacePageFromHtml = (html, url, push = true) => {
  const parser = new DOMParser();
  const nextDoc = parser.parseFromString(html, "text/html");
  const nextApp = nextDoc.querySelector(".app");
  const currentApp = document.querySelector(".app");
  if (!nextApp || !currentApp) {
    window.location.href = url;
    return;
  }

  currentApp.replaceWith(nextApp);
  document.querySelectorAll("body > .modal").forEach((modal) => modal.remove());
  nextDoc.querySelectorAll("body > .modal").forEach((modal) => {
    document.body.appendChild(modal);
  });

  document.body.dataset.activeTab = nextDoc.body.dataset.activeTab || "overview";
  document.body.dataset.scrollTo = nextDoc.body.dataset.scrollTo || "";
  document.body.dataset.showSetup = nextDoc.body.dataset.showSetup || "";
  document.body.classList.remove("modal-open");

  if (push) {
    window.history.pushState({}, "", url);
  }
  cleanupNoticeParam();
  initPage();
};

const fetchPage = async (url, push = true) => {
  const response = await fetch(url, { headers: { "X-Requested-With": "fetch" } });
  const text = await response.text();
  if (!response.ok) {
    showNotice("Не удалось обновить интерфейс.");
    return;
  }
  replacePageFromHtml(text, response.url || url, push);
};

const submitFormSmooth = async (form, submitter = null) => {
  const submitterAction = submitter?.getAttribute("formaction");
  const submitterMethod = submitter?.getAttribute("formmethod");
  const action = submitterAction
    ? new URL(submitterAction, window.location.href).toString()
    : form.action;
  const method = submitterMethod || form.method || "POST";
  const response = await fetch(action, {
    method,
    body: new FormData(form),
    headers: { "X-Requested-With": "fetch" },
  });
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("text/html")) {
    const html = await response.text();
    replacePageFromHtml(html, response.url || window.location.href, true);
    return;
  }
  if (response.redirected && response.url) {
    await fetchPage(response.url, true);
    return;
  }
  if (response.ok) {
    await fetchPage(window.location.href, false);
  } else {
    showNotice("Действие не выполнено.");
  }
};

const initSliders = () => {
  document.querySelectorAll(".slider-row:not([data-bound])").forEach((row) => {
    row.dataset.bound = "1";
    const slider = row.querySelector('input[type="range"]');
    const output = row.querySelector("em");
    if (slider && output) {
      const update = () => {
        output.textContent = Number(slider.value).toFixed(2);
      };
      slider.addEventListener("input", update);
      update();
    }
  });
};

const initSensitivity = () => {
  const sensitivityForm = document.querySelector("#sensitivity-form");
  if (!sensitivityForm || sensitivityForm.dataset.bound) return;
  sensitivityForm.dataset.bound = "1";
  let timeoutId;
  let abortController;
  const tableBody = document.querySelector("#sensitivity-table-body");
  const projectId = sensitivityForm.dataset.projectId;
  const scenarioId = sensitivityForm.dataset.scenarioId;

  const buildPayload = () => {
    const weights = {};
    sensitivityForm.querySelectorAll('input[type="range"]').forEach((slider) => {
      const key = slider.name.replace("weight_", "");
      weights[key] = slider.value;
    });
    return { project_id: projectId, scenario_id: scenarioId, weights };
  };

  const renderTable = (rows) => {
    if (!tableBody) return;
    tableBody.innerHTML = rows
      .map(
        (row) =>
          `<tr><td>${row.rank}</td><td>${escapeHtml(row.model)}</td><td>${Number(
            row.quality
          ).toFixed(3)}</td></tr>`
      )
      .join("");
  };

  const requestUpdate = () => {
    if (!projectId || !scenarioId) return;
    if (abortController) abortController.abort();
    abortController = new AbortController();
    fetch("/sensitivity/api", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPayload()),
      signal: abortController.signal,
    })
      .then((res) => res.json())
      .then((data) => {
        if (Array.isArray(data.results)) renderTable(data.results);
      })
      .catch((err) => {
        if (err.name !== "AbortError") console.error(err);
      });
  };

  sensitivityForm.querySelectorAll('input[type="range"]').forEach((slider) => {
    slider.addEventListener("input", () => {
      clearTimeout(timeoutId);
      timeoutId = setTimeout(requestUpdate, 250);
    });
  });
};

const chartPalette = [
  "rgba(139, 92, 246, 0.84)",
  "rgba(20, 184, 166, 0.82)",
  "rgba(244, 114, 182, 0.82)",
  "rgba(34, 197, 94, 0.82)",
  "rgba(250, 204, 21, 0.82)",
];

const chartBorders = [
  "rgba(167, 139, 250, 1)",
  "rgba(45, 212, 191, 1)",
  "rgba(244, 114, 182, 1)",
  "rgba(74, 222, 128, 1)",
  "rgba(250, 204, 21, 1)",
];

const chartOptions = {
  responsive: true,
  maintainAspectRatio: false,
  plugins: {
    legend: { labels: { color: "#cbd5f5" } },
  },
  scales: {
    x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148, 163, 184, 0.1)" } },
    y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148, 163, 184, 0.1)" } },
  },
};

const buildVizCharts = () => {
  if (typeof Chart === "undefined") return;

  document.querySelectorAll(".viz-board:not([data-rendered])").forEach((board) => {
    board.dataset.rendered = "1";
    const dataEl = board.querySelector(".viz-data");
    if (!dataEl) return;

    let data;
    try {
      data = JSON.parse(dataEl.textContent || "{}");
    } catch (err) {
      console.error("viz-data parse error", err);
      return;
    }

    const results = Array.isArray(data.results) ? data.results : [];
    const models = Array.isArray(data.models) ? data.models : [];
    const criteria = Array.isArray(data.criteria) ? data.criteria : [];
    const scores = Array.isArray(data.scores) ? data.scores : [];
    const scoreMap = new Map();
    scores.forEach((item) => {
      scoreMap.set(`${item.model_id}:${item.criterion_id}`, item.score);
    });
    const shortLabel = (value, max = 24) => {
      const text = String(value || "");
      return text.length > max ? `${text.slice(0, max - 1)}…` : text;
    };
    const weightedCriteria = [...criteria].sort(
      (a, b) => Number(b.weight || 0) - Number(a.weight || 0)
    );
    const radarCriteria = weightedCriteria.slice(0, 8);
    const contributionCriteria = weightedCriteria.slice(0, 12);
    const tooltipTitle = (items) => {
      const item = items?.[0];
      return item?.dataset?.fullLabels?.[item.dataIndex] || item?.label || "";
    };

    const qualityEl = board.querySelector('[data-viz-chart="quality"]');
    if (qualityEl && results.length > 0) {
      new Chart(qualityEl, {
        type: "bar",
        data: {
          labels: results.map((r) => shortLabel(r.model, 18)),
          datasets: [
            {
              label: "K",
              fullLabels: results.map((r) => r.model),
              data: results.map((r) => Number(r.quality.toFixed(3))),
              backgroundColor: results.map((_, idx) => chartPalette[idx % chartPalette.length]),
              borderColor: results.map((_, idx) => chartBorders[idx % chartBorders.length]),
              borderWidth: 1,
            },
          ],
        },
        options: {
          ...chartOptions,
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { title: tooltipTitle } },
          },
          scales: {
            ...chartOptions.scales,
            x: {
              ...chartOptions.scales.x,
              ticks: { ...chartOptions.scales.x.ticks, maxRotation: 0, autoSkip: true },
            },
            y: { ...chartOptions.scales.y, beginAtZero: true, suggestedMax: 1 },
          },
        },
      });
    }

    const weightsEl = board.querySelector('[data-viz-chart="weights"]');
    if (weightsEl && criteria.length > 0) {
      new Chart(weightsEl, {
        type: "doughnut",
        data: {
          labels: criteria.map((c) => shortLabel(c.name, 22)),
          datasets: [
            {
              fullLabels: criteria.map((c) => c.name),
              data: criteria.map((c) => Number(Number(c.weight).toFixed(3))),
              backgroundColor: criteria.map((_, idx) => chartPalette[idx % chartPalette.length]),
              borderWidth: 0,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "58%",
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { title: tooltipTitle } },
          },
        },
      });
    }

    const radarEl = board.querySelector('[data-viz-chart="radar"]');
    if (radarEl && radarCriteria.length > 0 && results.length > 0) {
      const topModels = results.slice(0, 2);
      const datasets = topModels.map((item, idx) => ({
        label: item.model,
        data: radarCriteria.map((c) => {
          const score = scoreMap.get(`${item.model_id}:${c.id}`);
          return score ? Number(score) : 0;
        }),
        fill: true,
        backgroundColor: chartPalette[idx % chartPalette.length].replace("0.84", "0.22").replace("0.82", "0.22"),
        borderColor: chartBorders[idx % chartBorders.length],
        pointBackgroundColor: chartBorders[idx % chartBorders.length],
      }));
      new Chart(radarEl, {
        type: "radar",
        data: { labels: radarCriteria.map((c) => shortLabel(c.name, 14)), datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            r: {
              beginAtZero: true,
              suggestedMax: 5,
              ticks: { stepSize: 1, color: "#94a3b8", backdropColor: "transparent" },
              grid: { color: "rgba(148, 163, 184, 0.15)" },
              angleLines: { color: "rgba(148, 163, 184, 0.15)" },
              pointLabels: { color: "#cbd5f5", font: { size: 10 } },
            },
          },
          plugins: {
            legend: { position: "bottom", labels: { color: "#cbd5f5", boxWidth: 14 } },
            tooltip: {
              callbacks: {
                title: (items) => radarCriteria[items?.[0]?.dataIndex]?.name || "",
              },
            },
          },
        },
      });
    }

    const contribEl = board.querySelector('[data-viz-chart="contrib"]');
    if (contribEl && contributionCriteria.length > 0 && results.length > 0) {
      const leader = results[0];
      const contribRows = contributionCriteria.map((c) => {
        const score = scoreMap.get(`${leader.model_id}:${c.id}`);
        const value = score ? Number(c.weight) * Number(score) : 0;
        return { label: c.name, value };
      }).sort((a, b) => b.value - a.value);
      new Chart(contribEl, {
        type: "bar",
        data: {
          labels: contribRows.map((r) => shortLabel(r.label, 26)),
          datasets: [
            {
              label: "Вклад",
              fullLabels: contribRows.map((r) => r.label),
              data: contribRows.map((r) => Number(r.value.toFixed(3))),
              backgroundColor: "rgba(139, 92, 246, 0.75)",
              borderColor: "rgba(167, 139, 250, 1)",
              borderWidth: 1,
            },
          ],
        },
        options: {
          ...chartOptions,
          indexAxis: "y",
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { title: tooltipTitle } },
          },
          scales: { ...chartOptions.scales, x: { ...chartOptions.scales.x, beginAtZero: true } },
        },
      });
    }

    const heatmapEl = board.querySelector('[data-viz-chart="heatmap"]');
    if (heatmapEl && models.length > 0 && criteria.length > 0) {
      const modelList = results.length
        ? results.map((r) => ({ id: r.model_id, name: r.model }))
        : models;
      const header = `
        <thead>
          <tr>
            <th>Критерий</th>
            ${modelList.map((m) => `<th>${escapeHtml(m.name)}</th>`).join("")}
          </tr>
        </thead>
      `;
      const rows = criteria
        .map((c) => {
          const cells = modelList
            .map((m) => {
              const score = scoreMap.get(`${m.id}:${c.id}`);
              const intensity = score ? (score - 1) / 4 : 0;
              const alpha = score ? 0.16 + intensity * 0.62 : 0.08;
              const bg = `rgba(139, 92, 246, ${alpha.toFixed(2)})`;
              return `<td style="background:${bg}">${score ? score : "—"}</td>`;
            })
            .join("");
          return `<tr><td>${escapeHtml(c.name)}</td>${cells}</tr>`;
        })
        .join("");
      heatmapEl.innerHTML = `<table>${header}<tbody>${rows}</tbody></table>`;
    }

    const insightsEl = board.querySelector('[data-viz-chart="insights"]');
    if (insightsEl && results.length > 0) {
      const leader = results[0];
      const runner = results[1];
      const contrib = criteria.map((c) => {
        const score = scoreMap.get(`${leader.model_id}:${c.id}`);
        return {
          name: c.name,
          value: score ? Number(score) * Number(c.weight) : 0,
        };
      });
      const best = contrib.sort((a, b) => b.value - a.value)[0];
      const gap = runner ? (leader.quality - runner.quality).toFixed(3) : null;
      const cards = [
        { title: "Лидер", body: `${leader.model} (K=${leader.quality.toFixed(3)})` },
        {
          title: "Ближайший конкурент",
          body: runner ? `${runner.model} (отрыв ${gap})` : "Нет конкурента",
        },
        { title: "Ключевой критерий", body: best ? best.name : "н/д" },
      ];
      insightsEl.innerHTML = cards
        .map(
          (item) =>
            `<div class="insight-card"><strong>${escapeHtml(item.title)}</strong>${escapeHtml(item.body)}</div>`
        )
        .join("");
    }
  });
};

const initAIReportForms = () => {
  document.querySelectorAll("[data-ai-report-form]:not([data-bound])").forEach((form) => {
    form.dataset.bound = "1";
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector("button[type='submit']");
      const origText = btn ? btn.textContent : "";
      if (btn?.dataset.loading === "true") return;

      if (btn) {
        btn.dataset.loading = "true";
        btn.innerHTML = '<span class="spinner"></span> Пожалуйста, подождите...';
        btn.disabled = true;
      }

      try {
        const response = await fetch(form.action, { method: "POST", body: new FormData(form) });
        const html = await response.text();
        if (html.includes("не задан")) {
          showNotice("OPENROUTER_API_KEY не настроен.");
        } else if (html.includes("перегружена")) {
          showNotice("Модель перегружена, попробуйте через пару секунд.");
        } else if (response.ok) {
          replacePageFromHtml(html, response.url || window.location.href, true);
        }
      } catch (err) {
        showNotice("Ошибка при запросе к AI. Проверьте интернет.");
        console.error(err);
      } finally {
        if (btn) {
          btn.dataset.loading = "false";
          btn.textContent = origText;
          btn.disabled = false;
        }
      }
    });
  });
};

const setWizardStep = (wizard, index) => {
  const modal = getWizardModal(wizard);
  const root = modal || wizard;
  const steps = Array.from(root.querySelectorAll(".wizard-step"));
  const safeIndex = Math.max(0, Math.min(index, steps.length - 1));
  steps.forEach((step, idx) => step.classList.toggle("active", idx === safeIndex));
  root.querySelectorAll("[data-wizard-dot]").forEach((dot, idx) => {
    dot.classList.toggle("active", idx === safeIndex);
  });
  root.dataset.currentStep = String(safeIndex);
  saveWizardState(root, { step: safeIndex });
};

const initSetupWizard = () => {
  const wizard = document.getElementById("setup-wizard-modal");
  if (!wizard) return;
  const keys = getWizardStorageKeys(wizard);
  const storedStep = Number(localStorage.getItem(keys.step) || wizard.dataset.currentStep || 0);
  setWizardStep(wizard, Number.isFinite(storedStep) ? storedStep : 0);
  const shouldAutoOpen = document.body.dataset.showSetup === "1" && !localStorage.getItem(keys.dismissed);
  const shouldReopen = localStorage.getItem(keys.open) === "1";
  if (shouldAutoOpen || shouldReopen) {
    openModalElement(wizard);
  }
};

const dismissWizard = (wizard) => {
  if (!wizard) return;
  const modal = getWizardModal(wizard);
  const keys = getWizardStorageKeys(modal);
  localStorage.setItem(keys.dismissed, "1");
  localStorage.removeItem(keys.open);
  localStorage.removeItem(keys.step);
  closeModalElement(modal);
};

const initGuideDocs = () => {
  const search = document.querySelector("#docs-search");
  if (!search || search.dataset.bound) return;
  search.dataset.bound = "1";

  const sections = Array.from(document.querySelectorAll(".doc-section"));
  const normalize = (s) => String(s || "").toLowerCase();
  const applyFilter = () => {
    const q = normalize(search.value).trim();
    sections.forEach((sec) => {
      const hay = normalize(sec.dataset.keywords) + "\n" + normalize(sec.textContent);
      sec.style.display = !q || hay.includes(q) ? "" : "none";
    });
  };

  search.addEventListener("input", applyFilter);
  applyFilter();
};

const copyText = async (text) => {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (_) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch (err) {
      console.error(err);
      return false;
    }
  }
};

const initCopyButtons = () => {
  document.querySelectorAll("[data-copy]:not([data-bound])").forEach((btn) => {
    btn.dataset.bound = "1";
    btn.addEventListener("click", async () => {
      const target = btn.dataset.copy ? document.querySelector(btn.dataset.copy) : null;
      if (!target) return;
      const ok = await copyText(target.textContent || "");
      const prev = btn.textContent;
      btn.textContent = ok ? "Скопировано" : "Не удалось";
      setTimeout(() => (btn.textContent = prev), 900);
    });
  });
};

const initScrollTarget = () => {
  const scrollTarget = document.body.dataset.scrollTo;
  if (!scrollTarget) return;
  const el =
    document.getElementById(`${scrollTarget}-section`) ||
    document.querySelector(`[data-tab="${scrollTarget}"]`);
  if (el) el.scrollIntoView({ behavior: "instant", block: "start" });
};

const initPage = () => {
  cleanupNoticeParam();
  initNotice();
  initTabs();
  initSliders();
  initSensitivity();
  buildVizCharts();
  initAIReportForms();
  initSetupWizard();
  initGuideDocs();
  initCopyButtons();
  initScrollTarget();
};

document.addEventListener("click", async (event) => {
  const tabButton = event.target.closest(".tab-button");
  if (tabButton) {
    setActiveTab(tabButton.dataset.tab);
    return;
  }

  const smoothLink = event.target.closest("a[data-smooth-link]");
  if (smoothLink) {
    event.preventDefault();
    await fetchPage(smoothLink.href, true);
    return;
  }

  const menuTrigger = event.target.closest(".menu-trigger");
  if (menuTrigger) {
    event.stopPropagation();
    const menu = menuTrigger.closest(".menu");
    const isOpen = menu?.classList.contains("open");
    document.querySelectorAll(".menu.open").forEach((item) => item.classList.remove("open"));
    if (menu && !isOpen) menu.classList.add("open");
    return;
  }

  if (!event.target.closest(".menu")) {
    document.querySelectorAll(".menu.open").forEach((item) => item.classList.remove("open"));
  }

  const openButton = event.target.closest("[data-open-modal]");
  if (openButton) {
    const modalId = openButton.dataset.openModal;
    if (modalId) openModalElement(document.getElementById(modalId));
    return;
  }

  const closeButton = event.target.closest("[data-close-modal]");
  if (closeButton) {
    const modal = closeButton.closest(".modal");
    if (modal?.id === "setup-wizard-modal") dismissWizard(modal);
    else closeModalElement(modal);
    return;
  }

  const confirmOk = event.target.closest("[data-confirm-ok]");
  if (confirmOk) {
    resolveConfirm(true);
    return;
  }

  const confirmCancel = event.target.closest("[data-confirm-cancel]");
  if (confirmCancel) {
    resolveConfirm(false);
    return;
  }

  if (event.target.classList.contains("modal-backdrop")) {
    const modal = event.target.closest(".modal");
    if (modal?.id === "setup-wizard-modal") dismissWizard(modal);
    else closeModalElement(modal);
    return;
  }

  const deleteCriterion = event.target.closest(".delete-criterion-btn");
  if (deleteCriterion) {
    const ok = await askConfirm("Удалить критерий?");
    if (!ok) return;
    const formData = new FormData();
    formData.set("project_id", deleteCriterion.dataset.projectId);
    formData.set("scenario_id", deleteCriterion.dataset.scenarioId);
    formData.set("criterion_id", deleteCriterion.dataset.criterionId);
    const response = await fetch("/criteria/delete", { method: "POST", body: formData });
    const html = await response.text();
    replacePageFromHtml(html, response.url || window.location.href, true);
    return;
  }

  const randomScores = event.target.closest("[data-random-scores]");
  if (randomScores) {
    const form = randomScores.closest("form");
    form?.querySelectorAll('.score-table input[type="number"]').forEach((input) => {
      input.value = String(Math.floor(Math.random() * 5) + 1);
    });
    return;
  }

  const wizardNext = event.target.closest("[data-wizard-next]");
  if (wizardNext) {
    const wizard = getWizardModal(wizardNext.closest(".wizard"));
    setWizardStep(wizard, Number(wizard.dataset.currentStep || 0) + 1);
    return;
  }

  const wizardPrev = event.target.closest("[data-wizard-prev]");
  if (wizardPrev) {
    const wizard = getWizardModal(wizardPrev.closest(".wizard"));
    setWizardStep(wizard, Number(wizard.dataset.currentStep || 0) - 1);
    return;
  }

  const wizardFinish = event.target.closest("[data-wizard-finish], [data-wizard-dismiss]");
  if (wizardFinish) {
    dismissWizard(wizardFinish.closest(".modal"));
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target.closest("form[data-smooth-form]");
  if (!form) return;
  event.preventDefault();
  const message = form.dataset.confirm;
  if (message) {
    const ok = await askConfirm(message);
    if (!ok) return;
  }
  const wizard = form.closest("#setup-wizard-modal");
  if (wizard) {
    const currentStep = Number(wizard.dataset.currentStep || 0);
    const requestedStep = Number(form.dataset.wizardNextStep ?? currentStep);
    saveWizardState(wizard, {
      open: true,
      step: Number.isFinite(requestedStep) ? requestedStep : currentStep,
    });
  }
  await submitFormSmooth(form, event.submitter);
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const confirmModal = document.querySelector(".confirm-modal.open");
  if (confirmModal) {
    resolveConfirm(false);
    return;
  }
  const modal = document.querySelector(".modal.open");
  if (modal?.id === "setup-wizard-modal") dismissWizard(modal);
  else closeModalElement(modal);
  document.querySelectorAll(".menu.open").forEach((item) => item.classList.remove("open"));
});

window.addEventListener("popstate", () => {
  fetchPage(window.location.href, false);
});

initPage();

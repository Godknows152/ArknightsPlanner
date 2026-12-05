const PROF_LABELS = {
  PIONEER: "先锋",
  WARRIOR: "近卫",
  TANK: "重装",
  SNIPER: "狙击",
  CASTER: "术师",
  MEDIC: "医疗",
  SUPPORT: "辅助",
  SPECIAL: "特种",
};

const state = {
  operators: [],
  operatorMap: new Map(),
  selectedOpId: null,
  editingPlanIndex: null,
  targetPhase: 2,
  plans: [],
  calcResult: null,
  filter: "all",
  dropdownOpen: false,
};

const el = (id) => document.getElementById(id);

function getApi() {
  return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

function setStatus(text) {
  el("status-text").textContent = text;
}

function showError(msg) {
  const box = el("editor-error");
  if (!msg) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  box.textContent = msg;
  box.classList.remove("hidden");
}

function formatNum(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function renderSourceState(payload) {
  if (payload.account) {
    el("account-pill").classList.add("loaded");
    el("account-text").textContent = `${payload.account.file} · ${payload.account.count} 名干员`;
  } else {
    el("account-pill").classList.remove("loaded");
    el("account-text").textContent = "未连接 · 点击登录森空岛";
  }

  if (payload.inventory) {
    el("inventory-pill").classList.add("loaded");
    el("inventory-text").textContent = `${payload.inventory.file} · ${payload.inventory.count} 种物品`;
  } else {
    el("inventory-pill").classList.remove("loaded");
    el("inventory-text").textContent = "未保存仓库（按 0 计算）";
  }
}

function applyInitialState(data, restorePlannerState = false) {
  if (!data) return;
  renderSourceState(data);
  if (Array.isArray(data.operators)) {
    state.operators = data.operators;
    state.operatorMap = new Map(data.operators.map((op) => [op.char_id, op]));
    if (data.operators.length > 0) {
      const stillExists = state.selectedOpId && state.operatorMap.has(state.selectedOpId);
      selectOperator(stillExists ? state.selectedOpId : data.operators[0].char_id);
    } else {
      state.selectedOpId = null;
      renderOperatorBanner(null);
    }
  }
  if (restorePlannerState) {
    const saved = data.planner_state || {};
    state.plans = Array.isArray(saved.plans) ? saved.plans : [];
    state.calcResult = saved.result && typeof saved.result === "object" ? saved.result : null;
    state.filter = ["all", "missing", "ready", "synthesis"].includes(saved.filter) ? saved.filter : "all";
    el("filter-tabs").querySelectorAll(".filter-tab").forEach((tab) => {
      tab.classList.toggle("active", tab.dataset.filter === state.filter);
    });
  }
  renderQueue();
  renderResults();
  if (data.status) setStatus(data.status);
}

async function persistPlannerState() {
  const api = getApi();
  if (!api) return;
  const result = await api.save_planner_state(state.plans, state.calcResult, state.filter);
  if (!result.ok) showError(result.error || "保存待养成清单失败");
}

function selectOperator(charId, overridePlan = null) {
  const op = state.operatorMap.get(charId);
  state.selectedOpId = op ? op.char_id : null;
  showError("");

  if (!op) {
    renderOperatorBanner(null);
    return;
  }

  el("op-search").value = op.name;
  renderOperatorBanner(op);

  // Configure phase buttons
  const phaseBtns = el("phase-segmented").querySelectorAll(".seg-btn");
  phaseBtns.forEach((btn) => {
    const p = Number(btn.dataset.phase);
    const disabled = p < op.phase || p > op.max_phase;
    btn.disabled = disabled;
  });

  const targetPhase = overridePlan ? overridePlan.phase : op.max_phase;
  setTargetPhase(targetPhase, false);

  const cap = op.level_caps[String(state.targetPhase)] || 1;
  const targetLevel = overridePlan ? overridePlan.level : cap;
  el("target-level").value = String(Math.min(cap, Math.max(1, targetLevel)));

  const maxSkill = state.targetPhase === 0 ? 4 : 7;
  const skillSelect = el("target-skill");
  Array.from(skillSelect.options).forEach((opt) => {
    const v = Number(opt.value);
    opt.disabled = v < op.skill_level || v > maxSkill;
  });
  const chosenSkill = overridePlan ? overridePlan.skill_level : Math.max(op.skill_level, maxSkill);
  skillSelect.value = String(Math.min(maxSkill, Math.max(op.skill_level, chosenSkill)));

  const masteries = overridePlan ? overridePlan.masteries : op.skills.map((s) => s.specialize);
  renderMasteryCards(op, masteries);
}

function renderOperatorBanner(op) {
  const chip = el("op-rarity-chip");
  const nameEl = el("op-current-name");
  const profBadge = el("op-prof-badge");
  const detailEl = el("op-current-detail");

  chip.className = "op-avatar-chip";
  if (!op) {
    chip.textContent = "--";
    nameEl.textContent = "请先加载森空岛账号";
    profBadge.classList.add("hidden");
    detailEl.textContent = "加载账号后可自动读取当前精英、等级、技能与专精进度";
    return;
  }

  chip.textContent = `${op.rarity}★`;
  if (op.rarity >= 6) chip.classList.add("r6");
  else if (op.rarity === 5) chip.classList.add("r5");

  nameEl.textContent = op.name;
  profBadge.textContent = PROF_LABELS[op.profession] || op.profession;
  profBadge.classList.remove("hidden");

  const masteryText = op.skills.length
    ? op.skills.map((s) => `专${s.specialize}`).join(" / ")
    : "无专精技能";
  detailEl.textContent = `当前：精 ${op.phase} · Lv.${op.level} · 技能 ${op.skill_level} 级 · ${masteryText}`;
}

function setTargetPhase(phase, keepLevelIfValid = true) {
  const op = state.operatorMap.get(state.selectedOpId);
  if (!op) return;
  const clamped = Math.min(op.max_phase, Math.max(op.phase, Number(phase)));
  state.targetPhase = clamped;

  el("phase-segmented").querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.phase) === clamped);
  });

  const cap = op.level_caps[String(clamped)] || 1;
  const minLv = clamped === op.phase ? op.level : 1;
  const levelInput = el("target-level");
  levelInput.min = String(minLv);
  levelInput.max = String(cap);
  el("level-cap").textContent = `/ ${cap}`;

  if (keepLevelIfValid) {
    const cur = Number(levelInput.value || cap);
    levelInput.value = String(Math.min(cap, Math.max(minLv, cur)));
  }

  const maxSkill = clamped === 0 ? 4 : 7;
  const skillSelect = el("target-skill");
  Array.from(skillSelect.options).forEach((opt) => {
    const v = Number(opt.value);
    opt.disabled = v < op.skill_level || v > maxSkill;
  });
  if (Number(skillSelect.value) > maxSkill) {
    skillSelect.value = String(maxSkill);
  } else if (Number(skillSelect.value) < op.skill_level) {
    skillSelect.value = String(op.skill_level);
  }

  syncMasteryAvailability();
}

function renderMasteryCards(op, values = null) {
  const container = el("mastery-cards");
  container.innerHTML = "";

  if (!op || !op.skills || op.skills.length === 0) {
    container.innerHTML = `<div class="field-hint" style="grid-column: 1 / -1;">该干员没有可专精技能</div>`;
    return;
  }

  for (let i = 0; i < 3; i += 1) {
    const skill = op.skills[i];
    const card = document.createElement("div");
    card.className = "mastery-card";
    if (!skill) {
      card.classList.add("disabled");
      card.innerHTML = `<div class="mastery-skill-name">技能 ${i + 1}</div><div class="mastery-skill-cur">无此技能</div>`;
      container.appendChild(card);
      continue;
    }

    const wanted = values && values[i] !== undefined ? Number(values[i]) : skill.specialize;
    card.dataset.skillIndex = String(i);
    card.dataset.minMastery = String(skill.specialize);
    card.dataset.unlockPhase = String(skill.unlock_phase);

    const pillsHtml = [0, 1, 2, 3]
      .map(
        (m) =>
          `<button type="button" class="m-pill${wanted === m ? " active" : ""}" data-mastery="${m}">${
            m === 0 ? "0" : `专${m}`
          }</button>`
      )
      .join("");

    card.innerHTML = `
      <div class="mastery-skill-name" title="${skill.name}">${i + 1}. ${skill.name}</div>
      <div class="mastery-skill-cur">当前专 ${skill.specialize}</div>
      <div class="mastery-pills">${pillsHtml}</div>
    `;

    card.querySelectorAll(".m-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.disabled) return;
        card.querySelectorAll(".m-pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
      });
    });

    container.appendChild(card);
  }

  syncMasteryAvailability();
}

function syncMasteryAvailability() {
  const op = state.operatorMap.get(state.selectedOpId);
  if (!op) return;
  const canMastery = state.targetPhase >= 2 && Number(el("target-skill").value) >= 7;
  el("mastery-hint").textContent = canMastery
    ? "点击按钮设置各技能专精目标"
    : "需目标精 2 且通用技能 7 级才可专精";

  el("mastery-cards")
    .querySelectorAll(".mastery-card")
    .forEach((card) => {
      if (!card.dataset.skillIndex) return;
      const minM = Number(card.dataset.minMastery || 0);
      const unlockPhase = Number(card.dataset.unlockPhase || 0);
      const pills = card.querySelectorAll(".m-pill");
      let activeVal = 0;
      pills.forEach((p) => {
        if (p.classList.contains("active")) activeVal = Number(p.dataset.mastery);
      });

      pills.forEach((p) => {
        const val = Number(p.dataset.mastery);
        const lockedHigher = val > minM && (!canMastery || state.targetPhase < unlockPhase);
        p.disabled = val < minM || lockedHigher;
      });

      if (!canMastery && activeVal > minM) {
        pills.forEach((p) => p.classList.toggle("active", Number(p.dataset.mastery) === minM));
      }
    });
}

function readFormPlan() {
  const op = state.operatorMap.get(state.selectedOpId);
  if (!op) {
    showError("请先加载森空岛账号并选择一名干员。");
    return null;
  }

  const level = Number(el("target-level").value);
  const skillLevel = Number(el("target-skill").value);
  const masteries = [0, 0, 0];

  el("mastery-cards")
    .querySelectorAll(".mastery-card")
    .forEach((card) => {
      const idx = card.dataset.skillIndex;
      if (idx === undefined) return;
      const active = card.querySelector(".m-pill.active");
      masteries[Number(idx)] = active ? Number(active.dataset.mastery) : 0;
    });

  return {
    char_id: op.char_id,
    phase: state.targetPhase,
    level,
    skill_level: skillLevel,
    masteries,
  };
}

function renderDropdown(query = "") {
  const box = el("op-dropdown");
  const normalize = (value) => String(value || "").toLowerCase().replace(/[\s·・'’\-_.]/g, "");
  const q = normalize(query);
  const list = q
    ? state.operators.filter((op) =>
        [op.name, op.char_id, PROF_LABELS[op.profession] || "", op.pinyin, op.pinyin_initials]
          .some((value) => normalize(value).includes(q))
      )
    : state.operators;

  // The backend sorts by rarity, so truncating the unfiltered list to its
  // first page hid every lower-rarity operator when six-stars filled that page.
  // The owned roster is small enough to render in full; the dropdown itself scrolls.
  const shown = list;
  if (shown.length === 0) {
    box.innerHTML = `<div class="picker-empty">未找到匹配的已持有干员</div>`;
    return;
  }

  box.innerHTML = shown
    .map((op) => {
      const active = op.char_id === state.selectedOpId ? " active" : "";
      const rClass = op.rarity >= 6 ? "r6" : op.rarity === 5 ? "r5" : op.rarity === 4 ? "r4" : "";
      const prof = PROF_LABELS[op.profession] || op.profession;
      return `
        <button type="button" class="picker-item${active}" data-cid="${op.char_id}">
          <span class="picker-item-left">
            <span class="picker-star ${rClass}">${op.rarity}★</span>
            <span class="picker-name">${op.name}</span>
            <span class="picker-prof">${prof}</span>
          </span>
          <span class="picker-state">精${op.phase} Lv.${op.level}</span>
        </button>
      `;
    })
    .join("");

  box.querySelectorAll(".picker-item").forEach((item) => {
    item.addEventListener("click", () => {
      selectOperator(item.dataset.cid);
      closeDropdown();
    });
  });
}

function openDropdown(showAll = false) {
  if (!state.operators.length) return;
  state.dropdownOpen = true;
  renderDropdown(showAll ? "" : el("op-search").value);
  el("op-dropdown").classList.remove("hidden");
}

function closeDropdown() {
  state.dropdownOpen = false;
  el("op-dropdown").classList.add("hidden");
}

async function savePlan() {
  showError("");
  const payload = readFormPlan();
  if (!payload) return;

  const api = getApi();
  if (api) {
    const check = await api.validate_plan(payload);
    if (!check.ok) {
      showError(check.error || "目标参数不合法");
      return;
    }
  }

  if (state.editingPlanIndex !== null) {
    state.plans[state.editingPlanIndex] = payload;
    setStatus(`已更新「${state.operatorMap.get(payload.char_id).name}」的养成目标`);
  } else {
    const existingIdx = state.plans.findIndex((p) => p.char_id === payload.char_id);
    if (existingIdx >= 0) {
      state.plans[existingIdx] = payload;
      setStatus(`清单中已有「${state.operatorMap.get(payload.char_id).name}」，已覆盖更新其目标`);
    } else {
      state.plans.push(payload);
      setStatus(`已将「${state.operatorMap.get(payload.char_id).name}」加入养成清单`);
    }
  }

  state.calcResult = null;
  exitEditMode();
  renderQueue();
  renderResults();
  await persistPlannerState();
  await recalculate();
}

function enterEditMode(index) {
  const plan = state.plans[index];
  if (!plan) return;
  state.editingPlanIndex = index;
  el("editor-title").textContent = "编辑已选干员目标";
  el("btn-save-label").textContent = "保存目标修改";
  el("btn-new-mode").classList.remove("hidden");
  selectOperator(plan.char_id, plan);
  renderQueue();
}

function exitEditMode() {
  state.editingPlanIndex = null;
  el("editor-title").textContent = "添加养成干员";
  el("btn-save-label").textContent = "加入养成清单";
  el("btn-new-mode").classList.add("hidden");
  renderQueue();
}

async function removePlan(index) {
  state.plans.splice(index, 1);
  state.calcResult = null;
  if (state.editingPlanIndex === index) {
    exitEditMode();
  } else if (state.editingPlanIndex !== null && state.editingPlanIndex > index) {
    state.editingPlanIndex -= 1;
  }
  renderQueue();
  renderResults();
  await persistPlannerState();
  await recalculate();
}

function renderQueue() {
  const list = el("queue-list");
  el("queue-count").textContent = String(state.plans.length);
  el("btn-clear-queue").classList.toggle("hidden", state.plans.length === 0);

  if (state.plans.length === 0) {
    list.innerHTML = `
      <div class="empty-state compact">
        <div class="empty-title">清单还是空的</div>
        <div class="empty-desc">在上方选好干员和目标练度后点击“加入养成清单”，可连续添加多名干员统一汇总。</div>
      </div>
    `;
    return;
  }

  list.innerHTML = state.plans
    .map((plan, idx) => {
      const op = state.operatorMap.get(plan.char_id);
      const selected = idx === state.editingPlanIndex ? " selected" : "";
      const masteryText = (plan.masteries || []).map((m) => `专${m}`).join(" / ");
      const name = op ? op.name : (plan.name || plan.char_id || "未知干员");
      const current = op
        ? `精${op.phase} Lv.${op.level}`
        : "当前练度待载入账号资料";
      const skillLevel = op ? op.skill_level : "—";
      return `
        <div class="queue-item${selected}" data-idx="${idx}">
          <div class="queue-item-main">
            <div class="queue-item-top">
              <span class="queue-op-name">${name}</span>
              <span class="queue-delta">${current} → 精${plan.phase} Lv.${plan.level}</span>
            </div>
            <div class="queue-item-sub">技能 ${skillLevel}→${plan.skill_level} 级 · ${masteryText}</div>
          </div>
          <button type="button" class="queue-remove" data-remove="${idx}" title="移除该目标">
            <svg viewBox="0 0 20 20" width="15" height="15" fill="none">
              <path d="M5.5 5.5 14.5 14.5M14.5 5.5l-9 9" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>
      `;
    })
    .join("");

  list.querySelectorAll(".queue-item").forEach((item) => {
    item.addEventListener("click", (e) => {
      if (e.target.closest("[data-remove]")) return;
      enterEditMode(Number(item.dataset.idx));
    });
  });

  list.querySelectorAll("[data-remove]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      removePlan(Number(btn.dataset.remove));
    });
  });
}

async function recalculate() {
  if (state.plans.length === 0) {
    state.calcResult = null;
    renderResults();
    await persistPlannerState();
    return;
  }
  const api = getApi();
  if (!api) return;
  const previousPending = new Map(
    (state.calcResult?.materials || [])
      .filter((row) => row.kind === "synthesis_pending" && row.synthesized)
      .map((row) => [`${row.id}:${row.required}`, true])
  );
  const res = await api.calculate_plans(state.plans);
  if (!res.ok) {
    state.calcResult = null;
    renderResults();
    await persistPlannerState();
    showError(res.error || "计算失败");
    return;
  }
  for (const row of res.data.materials || []) {
    if (row.kind === "synthesis_pending") {
      row.synthesized = previousPending.get(`${row.id}:${row.required}`) || false;
    }
  }
  state.calcResult = res.data;
  renderResults();
  await persistPlannerState();
  if (res.data.record_plan && res.data.record_plan.length > 0) {
    const planText = res.data.record_plan.map((x) => `${x.name} × ${formatNum(x.count)}`).join("、");
    setStatus(`已汇总 ${res.data.operator_count} 名干员材料缺口 · 作战记录建议补充：${planText}`);
  } else {
    setStatus(`已汇总 ${res.data.operator_count} 名干员材料需求 · 共 ${res.data.shortage_count} 项存在缺口`);
  }
}

function renderResults() {
  const res = state.calcResult;
  if (!res) {
    el("metric-operators").textContent = String(state.plans.length);
    el("metric-operators-sub").textContent = "等待添加目标";
    el("metric-kinds").textContent = "—";
    el("metric-shortage").textContent = "—";
    el("metric-exp-gap").textContent = "—";
    el("exp-card").classList.add("hidden");
    el("tab-count-all").textContent = "0";
    el("tab-count-missing").textContent = "0";
    el("tab-count-ready").textContent = "0";
    el("tab-count-synthesis").textContent = "0";
    el("progress-heading").textContent = state.filter === "synthesis" ? "已合成" : "备齐进度";
    el("materials-tbody").innerHTML = `
      <tr>
        <td colspan="5">
          <div class="empty-state">
            <div class="empty-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="28" height="28" fill="none">
                <path d="M12 3 4 7.5v9L12 21l8-4.5v-9L12 3Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
                <path d="M4 7.5 12 12l8-4.5M12 12v9" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
              </svg>
            </div>
            <div class="empty-title">添加干员目标后将自动汇总材料缺口</div>
            <div class="empty-desc">同一份 MAA 仓库库存只会在总需求中扣减一次，不用担心重复扣除。</div>
          </div>
        </td>
      </tr>
    `;
    return;
  }

  el("metric-operators").textContent = String(res.operator_count);
  el("metric-operators-sub").textContent = "合并计算总需求";
  el("metric-kinds").textContent = String(res.materials.length);
  el("metric-shortage").textContent = String(res.shortage_count);
  el("metric-exp-gap").textContent = res.exp_required > 0 ? formatNum(res.exp_gap) : "0";

  // EXP conversion card
  const expCard = el("exp-card");
  if (res.exp_required > 0) {
    expCard.classList.remove("hidden");
    const pct = Math.min(100, Math.round((res.exp_inventory / res.exp_required) * 100));
    el("exp-numbers").innerHTML = `需要 <strong>${formatNum(res.exp_required)}</strong> · 库存折算 <strong>${formatNum(
      res.exp_inventory
    )}</strong> · 缺口 <strong>${formatNum(res.exp_gap)}</strong>`;
    el("exp-progress-fill").style.width = `${pct}%`;

    if (res.record_plan && res.record_plan.length > 0) {
      el("exp-recommendation").innerHTML =
        `<span>建议补充作战记录：</span>` +
        res.record_plan
          .map((item) => `<span class="exp-chip">${item.name} × ${formatNum(item.count)}</span>`)
          .join("");
    } else {
      el("exp-recommendation").innerHTML = `<span class="exp-chip ok">✓ 现有作战记录库存已可完全覆盖升级经验需求</span>`;
    }
  } else {
    expCard.classList.add("hidden");
  }

  const allRows = res.materials;
  const missingRows = allRows.filter((r) => r.kind !== "synthesis_pending" && r.missing > 0);
  const readyRows = allRows.filter((r) => r.kind !== "synthesis_pending" && r.missing === 0);
  const synthesisRows = allRows.filter((r) => r.kind === "synthesis_pending");

  el("tab-count-all").textContent = String(allRows.length);
  el("tab-count-missing").textContent = String(missingRows.length);
  el("tab-count-ready").textContent = String(readyRows.length);
  el("tab-count-synthesis").textContent = String(synthesisRows.length);
  el("progress-heading").textContent = state.filter === "synthesis" ? "已合成" : state.filter === "all" ? "进度 / 已合成" : "备齐进度";

  const visible =
    state.filter === "missing" ? missingRows
      : state.filter === "ready" ? readyRows
        : state.filter === "synthesis" ? synthesisRows
          : allRows;

  if (visible.length === 0) {
    el("materials-tbody").innerHTML = `
      <tr>
        <td colspan="5">
          <div class="empty-state">
            <div class="empty-title">${state.filter === "missing" ? "太棒了，当前筛选下没有缺口材料" : state.filter === "synthesis" ? "当前没有待合成材料" : "暂无符合筛选条件的材料"}</div>
            <div class="empty-desc">可以切换顶部筛选标签查看全部材料明细。</div>
          </div>
        </td>
      </tr>
    `;
    return;
  }

  el("materials-tbody").innerHTML = visible
    .map((row) => {
      const isPendingSynthesis = row.kind === "synthesis_pending";
      const isShort = !isPendingSynthesis && row.missing > 0;
      const pct = isPendingSynthesis ? 100 : row.required > 0 ? Math.min(100, Math.round((row.have / row.required) * 100)) : 100;
      const synthesisDone = isPendingSynthesis && row.synthesized === true;
      const rarity = Number(row.rarity || 1);
      const tierLabel = row.kind === "exp_summary" ? "EXP" : `T${rarity}`;
      const tagHtml = row.kind === "exp_summary"
        ? `<span class="mat-tag">经验汇总</span>`
        : isPendingSynthesis ? `<span class="mat-tag mat-tag-pending">待合成</span>` : "";

      return `
        <tr class="${isPendingSynthesis ? `row-synthesis-pending${synthesisDone ? " row-synthesis-done" : ""}` : isShort ? "row-shortage" : ""}">
          <td>
            <div class="mat-cell">
              <span class="tier-badge tier-${rarity}">${tierLabel}</span>
              <span class="mat-name">${row.name}</span>
              ${tagHtml}
            </div>
          </td>
          <td class="col-num">${formatNum(row.required)}</td>
          <td class="col-num">${formatNum(row.have)}</td>
          <td class="col-num">
            <span class="missing-pill ${isPendingSynthesis ? "pending" : isShort ? "short" : "ok"}">${
        isPendingSynthesis ? `待合成 × ${formatNum(row.missing)}` : isShort ? `-${formatNum(row.missing)}` : "已备齐"
      }</span>
          </td>
          <td class="col-progress">
            ${isPendingSynthesis
              ? `<label class="synthesis-check"><input type="checkbox" class="synthesis-checkbox" data-item-id="${row.id}" data-required="${row.required}" ${synthesisDone ? "checked" : ""}><span>已合成</span></label>`
              : `<div class="progress-cell"><div class="progress-track"><div class="progress-fill ${isShort ? "" : "done"}" style="width: ${pct}%"></div></div><span class="progress-pct">${pct}%</span></div>`}
          </td>
        </tr>
      `;
    })
    .join("");
}

async function applySyncedAccount(data) {
  state.calcResult = null;
  exitEditMode();
  applyInitialState(data, false);
  await recalculate();
}

function chooseSklandRole(roles) {
  return new Promise((resolve) => {
    const dialog = el("role-dialog");
    const options = el("role-options");
    options.replaceChildren();
    roles.forEach((role) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "role-option";
      const name = document.createElement("strong");
      name.textContent = role.nickname;
      const detail = document.createElement("span");
      detail.textContent = `${role.channel} · UID ${role.uid}`;
      button.append(name, detail);
      button.addEventListener("click", () => {
        dialog.close();
        resolve(role);
      }, { once: true });
      options.append(button);
    });
    const cancel = () => {
      if (dialog.open) dialog.close();
      resolve(null);
    };
    el("role-cancel").onclick = cancel;
    dialog.addEventListener("cancel", cancel, { once: true });
    dialog.showModal();
  });
}

async function syncSklandAccount() {
  const api = getApi();
  if (!api) return;
  showError("");
  setStatus("正在读取森空岛登录状态并获取绑定角色…");
  const prepared = await api.prepare_skland_sync();
  if (!prepared.ok) {
    showError(prepared.error || "森空岛账号同步失败");
    setStatus("账号资料同步失败。请先登录森空岛，然后重试。 ");
    return;
  }
  const role = prepared.roles.length === 1
    ? prepared.roles[0]
    : await chooseSklandRole(prepared.roles);
  if (!role) {
    setStatus("已取消角色选择。 ");
    return;
  }
  setStatus(`正在同步 ${role.nickname}（${role.channel}）的游戏资料…`);
  const result = await api.fetch_skland_player(role.uid);
  if (!result.ok) {
    showError(result.error || "游戏资料同步失败");
    setStatus("森空岛资料同步失败，请检查登录状态后重试。 ");
    return;
  }
  await applySyncedAccount(result.data);
}

function bindEvents() {
  el("btn-skland-login").addEventListener("click", async () => {
    const api = getApi();
    if (!api) return;
    const result = await api.open_skland_login();
    if (!result.ok) showError(result.error || "无法打开森空岛登录页");
    else setStatus(result.message);
  });
  el("btn-skland-sync").addEventListener("click", syncSklandAccount);

  el("btn-import-clipboard").addEventListener("click", async () => {
    const api = getApi();
    if (!api) return;
    showError("");
    const result = await api.import_inventory_clipboard();
    if (!result.ok) {
      showError(result.error || "剪贴板仓库导入失败");
      return;
    }
    renderSourceState(result.data);
    if (result.data.status) setStatus(result.data.status);
    if (state.plans.length > 0) await recalculate();
  });

  el("btn-choose-inventory").addEventListener("click", async () => {
    const api = getApi();
    if (!api) return;
    const res = await api.choose_inventory();
    if (!res.ok) {
      if (res.error) showError(res.error);
      return;
    }
    renderSourceState(res.data);
    if (res.data.status) setStatus(res.data.status);
    if (state.plans.length > 0) await recalculate();
  });

  const searchInput = el("op-search");
  searchInput.addEventListener("focus", () => {
    searchInput.select();
    openDropdown(true);
  });
  searchInput.addEventListener("input", () => {
    openDropdown(false);
  });
  el("picker-toggle").addEventListener("click", () => {
    if (state.dropdownOpen) closeDropdown();
    else openDropdown(true);
  });

  document.addEventListener("click", (e) => {
    if (!el("picker-wrap").contains(e.target)) {
      closeDropdown();
    }
  });

  el("phase-segmented")
    .querySelectorAll(".seg-btn")
    .forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!btn.disabled) setTargetPhase(Number(btn.dataset.phase), true);
      });
    });

  el("btn-max-level").addEventListener("click", () => {
    const op = state.operatorMap.get(state.selectedOpId);
    if (!op) return;
    el("target-level").value = String(op.level_caps[String(state.targetPhase)] || 1);
  });

  el("btn-max-skill").addEventListener("click", () => {
    const maxSkill = state.targetPhase === 0 ? 4 : 7;
    el("target-skill").value = String(maxSkill);
    syncMasteryAvailability();
  });

  el("target-skill").addEventListener("change", () => {
    syncMasteryAvailability();
  });

  el("btn-save-plan").addEventListener("click", savePlan);
  el("btn-new-mode").addEventListener("click", exitEditMode);
  el("btn-clear-queue").addEventListener("click", async () => {
    state.plans = [];
    state.calcResult = null;
    exitEditMode();
    renderQueue();
    renderResults();
    await persistPlannerState();
    setStatus("已清空养成清单");
  });

  el("btn-recalc").addEventListener("click", recalculate);

  el("materials-tbody").addEventListener("change", async (event) => {
    const checkbox = event.target.closest(".synthesis-checkbox");
    if (!checkbox || !state.calcResult) return;
    const row = (state.calcResult.materials || []).find(
      (item) => item.kind === "synthesis_pending" && item.id === checkbox.dataset.itemId && String(item.required) === checkbox.dataset.required
    );
    if (!row) return;
    row.synthesized = checkbox.checked;
    renderResults();
    await persistPlannerState();
  });

  el("filter-tabs")
    .querySelectorAll(".filter-tab")
    .forEach((tab) => {
      tab.addEventListener("click", () => {
        state.filter = tab.dataset.filter;
        el("filter-tabs")
          .querySelectorAll(".filter-tab")
          .forEach((t) => t.classList.toggle("active", t === tab));
        renderResults();
        persistPlannerState();
      });
    });
}

async function init() {
  bindEvents();
  const api = getApi();
  if (!api) return;
  const res = await api.get_initial_state();
  if (res && res.ok) {
    applyInitialState(res.data, true);
    if (state.plans.length > 0 && (!state.calcResult || state.calcResult.synthesis_version !== 2)) await recalculate();
  }
}

window.addEventListener("pywebviewready", init);
if (window.pywebview && window.pywebview.api) {
  init();
}

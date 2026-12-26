let currentPeriod = "day";
let currentChannel = "all"; // "all", "split", "a", "b"
let currentDate = new Date();
let lastUsageData = null;
let usageChart = null;
let channelNames = { a: "Channel A", b: "Channel B" };

function formatDateInput(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function showToast(msg, type = "info") {
  const el = document.getElementById("toast");
  const colors = {
    info: "bg-sky-600 text-white",
    success: "bg-emerald-600 text-white",
    error: "bg-rose-600 text-white",
  };
  el.className = `fixed bottom-5 right-5 z-50 px-4 py-3 rounded-xl shadow-lg text-sm font-medium ${colors[type] || colors.info}`;
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add("hidden"), 3500);
}

function switchTab(tab) {
  const isDash = tab === "dashboard";
  document.getElementById("viewDashboard").classList.toggle("hidden", !isDash);
  document.getElementById("viewSettings").classList.toggle("hidden", isDash);

  document.getElementById("tabDashboard").className = isDash
    ? "px-3 py-1 rounded-md bg-sky-600 text-white font-medium transition"
    : "px-3 py-1 rounded-md text-slate-300 hover:text-white transition";
  document.getElementById("tabSettings").className = !isDash
    ? "px-3 py-1 rounded-md bg-sky-600 text-white font-medium transition"
    : "px-3 py-1 rounded-md text-slate-300 hover:text-white transition";

  if (isDash) {
    loadDashboard();
  } else {
    loadSettings();
    loadSyncLogs();
  }
}

function initYearOptions() {
  const sel = document.getElementById("yearSelect");
  sel.replaceChildren();
  const thisYear = new Date().getFullYear();
  for (let y = thisYear - 3; y <= thisYear + 2; y++) {
    const opt = document.createElement("option");
    opt.value = String(y);
    opt.textContent = String(y);
    sel.appendChild(opt);
  }
}

function syncDateInputs() {
  document.getElementById("datePicker").value = formatDateInput(currentDate);
  document.getElementById("monthSelect").value = String(currentDate.getMonth());
  const yStr = String(currentDate.getFullYear());
  const ySel = document.getElementById("yearSelect");
  if (!Array.from(ySel.options).some((o) => o.value === yStr)) {
    const opt = document.createElement("option");
    opt.value = yStr;
    opt.textContent = yStr;
    ySel.appendChild(opt);
  }
  ySel.value = yStr;
}

function setPeriod(period) {
  currentPeriod = period;
  document.querySelectorAll(".period-btn").forEach((btn) => {
    const active = btn.dataset.period === period;
    btn.className = active
      ? "period-btn px-3 py-1.5 rounded-lg font-medium bg-sky-600 text-white"
      : "period-btn px-3 py-1.5 rounded-lg font-medium text-slate-300 hover:text-white";
  });
  const isCustom = period === "custom";
  const isMonth = period === "month";
  const isYear = period === "year";
  document.getElementById("singleDateNav").classList.toggle("hidden", isCustom);
  document.getElementById("customRangeNav").classList.toggle("hidden", !isCustom);
  document.getElementById("datePicker").classList.toggle("hidden", isMonth || isYear);
  document.getElementById("monthYearPicker").classList.toggle("hidden", !(isMonth || isYear));
  document.getElementById("monthSelect").classList.toggle("hidden", isYear);

  const btnToday = document.getElementById("btnGoToday");
  btnToday.textContent = isMonth ? "เดือนนี้" : isYear ? "ปีนี้" : "วันนี้";

  syncDateInputs();
  loadUsage();
}

function onMonthYearPick() {
  const y = Number(document.getElementById("yearSelect").value);
  const m = Number(document.getElementById("monthSelect").value);
  currentDate = new Date(y, m, 1);
  syncDateInputs();
  loadUsage();
}

function setChannel(ch) {
  currentChannel = ch;
  document.querySelectorAll(".channel-btn").forEach((btn) => {
    const active = btn.dataset.channel === ch;
    btn.className = active
      ? "channel-btn px-3 py-1 rounded-lg font-medium bg-indigo-600 text-white"
      : "channel-btn px-3 py-1 rounded-lg font-medium text-slate-300 hover:text-white";
  });
  loadUsage();
}

function initHourFilters() {
  const startSel = document.getElementById("startHourFilter");
  const endSel = document.getElementById("endHourFilter");
  startSel.replaceChildren();
  endSel.replaceChildren();
  for (let h = 0; h < 24; h++) {
    const label = `${String(h).padStart(2, "0")}:00`;
    const o1 = document.createElement("option");
    o1.value = String(h);
    o1.textContent = label;
    startSel.appendChild(o1);

    const o2 = document.createElement("option");
    o2.value = String(h);
    o2.textContent = `${String(h).padStart(2, "0")}:59`;
    endSel.appendChild(o2);
  }
  startSel.value = "0";
  endSel.value = "23";
}

function updateHourPresetButtons() {
  const s = document.getElementById("startHourFilter").value;
  const e = document.getElementById("endHourFilter").value;
  let activePreset = "";
  if (s === "9" && e === "21") activePreset = "on_peak";
  else if (s === "22" && e === "8") activePreset = "off_peak";

  document.querySelectorAll(".hour-preset-btn").forEach((btn) => {
    const preset = btn.dataset.hourPreset;
    if (preset === "on_peak") {
      btn.className =
        activePreset === "on_peak"
          ? "hour-preset-btn px-2.5 py-1.5 rounded-lg font-medium bg-orange-600 text-white transition"
          : "hour-preset-btn px-2.5 py-1.5 rounded-lg font-medium text-orange-300 hover:text-white transition";
    } else if (preset === "off_peak") {
      btn.className =
        activePreset === "off_peak"
          ? "hour-preset-btn px-2.5 py-1.5 rounded-lg font-medium bg-cyan-600 text-white transition"
          : "hour-preset-btn px-2.5 py-1.5 rounded-lg font-medium text-cyan-300 hover:text-white transition";
    }
  });
}

function toggleHourPreset(preset) {
  const startSel = document.getElementById("startHourFilter");
  const endSel = document.getElementById("endHourFilter");
  if (preset === "on_peak") {
    if (startSel.value === "9" && endSel.value === "21") {
      startSel.value = "0";
      endSel.value = "23";
    } else {
      startSel.value = "9";
      endSel.value = "21";
    }
  } else if (preset === "off_peak") {
    if (startSel.value === "22" && endSel.value === "8") {
      startSel.value = "0";
      endSel.value = "23";
    } else {
      startSel.value = "22";
      endSel.value = "8";
    }
  }
  updateHourPresetButtons();
  loadUsage();
}

function onHourFilterChange() {
  updateHourPresetButtons();
  loadUsage();
}

function resetHourFilter() {
  document.getElementById("startHourFilter").value = "0";
  document.getElementById("endHourFilter").value = "23";
  updateHourPresetButtons();
  loadUsage();
}

function updateChannelLabels(names) {
  if (!names) return;
  channelNames = {
    a: names.a || "Channel A",
    b: names.b || "Channel B",
  };
  document.getElementById("btnChannelA").textContent = channelNames.a;
  document.getElementById("btnChannelB").textContent = channelNames.b;
  document.getElementById("thChA").textContent = `${channelNames.a} (kWh)`;
  document.getElementById("thChB").textContent = `${channelNames.b} (kWh)`;
}

function shiftDate(delta) {
  const d = new Date(currentDate);
  if (currentPeriod === "day") d.setDate(d.getDate() + delta);
  else if (currentPeriod === "week") d.setDate(d.getDate() + delta * 7);
  else if (currentPeriod === "month") {
    d.setDate(1);
    d.setMonth(d.getMonth() + delta);
  } else if (currentPeriod === "year") {
    d.setDate(1);
    d.setFullYear(d.getFullYear() + delta);
  }
  currentDate = d;
  syncDateInputs();
  loadUsage();
}

function goToday() {
  currentDate = new Date();
  syncDateInputs();
  loadUsage();
}

function onDatePick() {
  const val = document.getElementById("datePicker").value;
  if (val) {
    currentDate = new Date(val + "T00:00:00");
    syncDateInputs();
    loadUsage();
  }
}

async function loadSummary() {
  const res = await fetch("/api/summary");
  const data = await res.json();

  if (data.channel_names) {
    updateChannelLabels(data.channel_names);
  }

  const latest = data.latest;
  if (latest) {
    document.getElementById("kpiPower").textContent =
      latest.power_w != null ? `${Number(latest.power_w).toLocaleString()} W` : "- W";
    const pa = latest.power_a_w != null ? `${Number(latest.power_a_w).toLocaleString()} W` : "-";
    const pb = latest.power_b_w != null ? `${Number(latest.power_b_w).toLocaleString()} W` : "-";
    document.getElementById("kpiPowerChannels").textContent =
      `${channelNames.a}: ${pa} | ${channelNames.b}: ${pb}`;
    const v = latest.voltage_v != null ? `${latest.voltage_v} V` : "-";
    const a = latest.current_a != null ? `${latest.current_a} A` : "-";
    document.getElementById("kpiVA").textContent = `V: ${v} | A: ${a} (${latest.timestamp.replace("T", " ")})`;
  } else {
    document.getElementById("kpiPower").textContent = "- W";
    document.getElementById("kpiPowerChannels").textContent = `${channelNames.a}: - W | ${channelNames.b}: - W`;
    document.getElementById("kpiVA").textContent = "ยังไม่มีข้อมูล (ลองสร้าง Demo หรือตั้งค่า Tuya)";
  }

  document.getElementById("kpiTodayKwh").textContent = `${data.today.kwh.toLocaleString()} kWh`;
  document.getElementById("kpiTodayCost").textContent = `≈ ${data.today.cost.toLocaleString(undefined, { minimumFractionDigits: 2 })} บาท`;

  document.getElementById("kpiMonthKwh").textContent = `${data.month.kwh.toLocaleString()} kWh`;
  document.getElementById("kpiMonthCost").textContent = `≈ ${data.month.cost.toLocaleString(undefined, { minimumFractionDigits: 2 })} บาท`;

  if (data.tariff.mode === "tou") {
    document.getElementById("kpiTariffMode").textContent = "TOU";
    document.getElementById("kpiTariffDetail").textContent =
      `On-Peak ${data.tariff.on_peak_rate} / Off-Peak ${data.tariff.off_peak_rate} บาท`;
  } else {
    document.getElementById("kpiTariffMode").textContent = "อัตราคงที่ (Flat)";
    document.getElementById("kpiTariffDetail").textContent = `${data.tariff.flat_rate} บาท/หน่วย`;
  }

  const ts = data.tuya_status;
  const statusText = ts.configured
    ? `Tuya ${ts.ip} • Auto-Sync ${ts.enabled ? `ทุก ${ts.sync_interval_minutes} นาที` : "ปิดอยู่"}`
    : `Tuya ${ts.ip} • ยังไม่ได้ใส่ Device ID / Local Key`;
  document.getElementById("headerStatus").textContent = statusText;
}

function buildUsageQueryParams() {
  const params = new URLSearchParams();
  params.set("period", currentPeriod);
  params.set("channel", currentChannel);
  params.set("start_hour", document.getElementById("startHourFilter").value || "0");
  params.set("end_hour", document.getElementById("endHourFilter").value || "23");
  if (currentPeriod === "custom") {
    params.set("start_date", document.getElementById("startDatePicker").value);
    params.set("end_date", document.getElementById("endDatePicker").value);
  } else {
    params.set("date", formatDateInput(currentDate));
  }
  return params.toString();
}

async function loadUsage() {
  const res = await fetch(`/api/usage?${buildUsageQueryParams()}`);
  const data = await res.json();
  lastUsageData = data;
  if (data.channel_names) {
    updateChannelLabels(data.channel_names);
  }

  const periodNames = {
    day: "การใช้ไฟรายวัน (รายชั่วโมง)",
    week: "การใช้ไฟรายสัปดาห์",
    month: "การใช้ไฟรายเดือน",
    year: "การใช้ไฟรายปี",
    custom: "การใช้ไฟตามช่วงวันที่กำหนดเอง",
  };
  const chLabels = {
    all: "รวม 2 Channel",
    split: `แยกกราฟ (${channelNames.a} vs ${channelNames.b})`,
    a: channelNames.a,
    b: channelNames.b,
  };
  const hStart = String(data.start_hour).padStart(2, "0");
  const hEnd = String(data.end_hour).padStart(2, "0");
  document.getElementById("periodTitle").textContent =
    `${periodNames[currentPeriod] || "สรุปการใช้ไฟ"} • ${chLabels[currentChannel] || ""}`;
  document.getElementById("periodSubtitle").textContent =
    `ช่วงข้อมูล: ${data.label} | เวลา ${hStart}:00 – ${hEnd}:59`;

  document.getElementById("sumKwh").textContent = `${data.totals.kwh.toLocaleString()} kWh`;
  document.getElementById("sumCost").textContent = `${data.totals.cost.toLocaleString(undefined, { minimumFractionDigits: 2 })} บาท`;

  document.getElementById("sumChannels").textContent =
    `${channelNames.a}: ${data.totals.kwh_a} kWh (${data.totals.cost_a} ฿) | ${channelNames.b}: ${data.totals.kwh_b} kWh (${data.totals.cost_b} ฿)`;

  const isTou = data.tariff_mode === "tou";
  const touBox = document.getElementById("touBreakdownBox");
  touBox.classList.toggle("hidden", !isTou);
  if (isTou) {
    document.getElementById("sumTou").textContent =
      `On: ${data.totals.on_peak_kwh} kWh (${data.totals.on_peak_cost} ฿) | Off: ${data.totals.off_peak_kwh} kWh (${data.totals.off_peak_cost} ฿)`;
  }

  const showChCols = currentChannel === "all" || currentChannel === "split";
  document.querySelectorAll(".ch-col").forEach((el) => el.classList.toggle("hidden", !showChCols));
  document.querySelectorAll(".tou-col").forEach((el) => el.classList.toggle("hidden", !isTou));

  renderComparison(data.comparison);
  renderChart();
  renderTable(data);
}

function renderComparison(cmp) {
  if (!cmp) return;
  const fmtMoney = (v) => `${Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} บาท`;

  const svcNote = cmp.include_service_charge
    ? `รวม Ft ${cmp.ft_rate} + ค่าบริการ ${cmp.service_charge_thb} ฿ (${cmp.months_count} เดือน) + VAT ${cmp.vat_percent}%`
    : `รวม Ft ${cmp.ft_rate} + VAT ${cmp.vat_percent}% (ยังไม่รวมค่าบริการรายเดือน 24.62 ฿)`;
  document.getElementById("cmpMeta").textContent = svcNote;

  document.getElementById("cmpNormalTotal").textContent = fmtMoney(cmp.normal.total_thb);
  document.getElementById("cmpNormalAvg").textContent = `เฉลี่ย ${cmp.normal.avg_rate.toFixed(2)} บาท/หน่วย`;
  document.getElementById("cmpNormalTiers").textContent =
    `1-200: ${cmp.normal.tier1_kwh} | 201-400: ${cmp.normal.tier2_kwh} | 401+: ${cmp.normal.tier3_kwh} kWh`;

  document.getElementById("cmpTouTotal").textContent = fmtMoney(cmp.tou.total_thb);
  document.getElementById("cmpTouAvg").textContent = `เฉลี่ย ${cmp.tou.avg_rate.toFixed(2)} บาท/หน่วย`;
  document.getElementById("cmpTouSplit").textContent =
    `On-Peak: ${cmp.tou.on_peak_kwh} kWh (${cmp.tou.on_peak_pct}%) | Off-Peak: ${cmp.tou.off_peak_kwh} kWh (${cmp.tou.off_peak_pct}%)`;

  const normalCard = document.getElementById("cmpNormalCard");
  const touCard = document.getElementById("cmpTouCard");
  const badge = document.getElementById("cmpBadge");
  const vTitle = document.getElementById("cmpVerdictTitle");
  const vDetail = document.getElementById("cmpVerdictDetail");

  const baseCardCls = "bg-slate-800/70 border rounded-xl p-4";
  normalCard.className = `${baseCardCls} border-slate-700/70`;
  touCard.className = `${baseCardCls} border-slate-700/70`;

  if (cmp.total_kwh === 0) {
    badge.className = "px-3 py-1 rounded-full text-xs font-semibold bg-slate-800 text-slate-400";
    badge.textContent = "ไม่มีข้อมูลในช่วงนี้";
    vTitle.className = "text-lg font-bold text-slate-400 mt-1";
    vTitle.textContent = "ยังไม่มีข้อมูลเปรียบเทียบ";
    vDetail.textContent = "เลือกช่วงเวลาที่มีข้อมูลการใช้ไฟ";
  } else if (cmp.cheaper === "tou") {
    touCard.className = `${baseCardCls} border-emerald-500/80 ring-1 ring-emerald-500/40`;
    badge.className = "px-3 py-1 rounded-full text-xs font-semibold bg-emerald-600/20 text-emerald-300 border border-emerald-500/40";
    badge.textContent = `หม้อ TOU ประหยัดกว่า ${cmp.savings_pct}%`;
    vTitle.className = "text-lg font-bold text-emerald-400 mt-1";
    vTitle.textContent = `หม้อ TOU ถูกกว่า ${fmtMoney(cmp.savings_thb)}`;
    vDetail.textContent = `ประหยัดได้ ${cmp.savings_pct}% เพราะใช้ไฟช่วง Off-Peak สูงถึง ${cmp.tou.off_peak_pct}%`;
  } else if (cmp.cheaper === "normal") {
    normalCard.className = `${baseCardCls} border-amber-500/80 ring-1 ring-amber-500/40`;
    badge.className = "px-3 py-1 rounded-full text-xs font-semibold bg-amber-600/20 text-amber-300 border border-amber-500/40";
    badge.textContent = `หม้อธรรมดา ประหยัดกว่า ${cmp.savings_pct}%`;
    vTitle.className = "text-lg font-bold text-amber-400 mt-1";
    vTitle.textContent = `หม้อธรรมดา ถูกกว่า ${fmtMoney(cmp.savings_thb)}`;
    vDetail.textContent = `ประหยัดได้ ${cmp.savings_pct}% เพราะใช้ไฟช่วง On-Peak สูงถึง ${cmp.tou.on_peak_pct}%`;
  } else {
    badge.className = "px-3 py-1 rounded-full text-xs font-semibold bg-slate-700 text-slate-200";
    badge.textContent = "ราคาเท่ากัน";
    vTitle.className = "text-lg font-bold text-slate-200 mt-1";
    vTitle.textContent = "จ่ายเท่ากันทั้ง 2 แบบ";
    vDetail.textContent = "ค่าไฟไม่ต่างกันในช่วงนี้";
  }
}

const barValueLabelsPlugin = {
  id: "barValueLabels",
  afterDatasetsDraw(chart) {
    const { ctx } = chart;
    const isStacked = Boolean(chart.options?.scales?.y?.stacked);
    const metric = document.getElementById("chartMetric")?.value || "kwh";
    const fmt = (val) => (metric === "cost" ? val.toFixed(2) : val.toFixed(2));

    ctx.save();
    ctx.font = "600 11px system-ui, -apple-system, sans-serif";
    ctx.fillStyle = "#e2e8f0";
    ctx.textAlign = "center";
    ctx.textBaseline = "bottom";

    if (isStacked) {
      // Draw combined stack total cleanly above the top visible bar of each column
      const labelCount = chart.data.labels.length;
      for (let i = 0; i < labelCount; i++) {
        let total = 0;
        let topY = null;
        let xPos = null;
        chart.data.datasets.forEach((ds, dsIdx) => {
          const meta = chart.getDatasetMeta(dsIdx);
          if (meta.hidden) return;
          const val = Number(ds.data[i] || 0);
          total += val;
          const bar = meta.data[i];
          if (bar && val > 0) {
            xPos = bar.x;
            topY = topY === null ? bar.y : Math.min(topY, bar.y);
          }
        });
        if (total > 0 && topY !== null && xPos !== null) {
          ctx.fillText(fmt(total), xPos, topY - 4);
        }
      }
    } else {
      chart.data.datasets.forEach((ds, dsIdx) => {
        const meta = chart.getDatasetMeta(dsIdx);
        if (meta.hidden) return;
        meta.data.forEach((bar, i) => {
          const val = Number(ds.data[i] || 0);
          if (val > 0) {
            ctx.fillText(fmt(val), bar.x, bar.y - 4);
          }
        });
      });
    }
    ctx.restore();
  },
};

function renderChart() {
  if (!lastUsageData) return;
  const metric = document.getElementById("chartMetric").value; // "kwh" or "cost"
  const isTou = lastUsageData.tariff_mode === "tou";
  const isSplit = lastUsageData.channel === "split";
  const labels = lastUsageData.buckets.map((b) => b.label);

  let datasets = [];
  let stacked = false;

  if (isSplit) {
    datasets = [
      {
        label: metric === "kwh" ? `${channelNames.a} (kWh)` : `${channelNames.a} (บาท)`,
        data: lastUsageData.buckets.map((b) => (metric === "kwh" ? b.kwh_a : b.cost_a)),
        backgroundColor: "rgba(56, 189, 248, 0.85)",
        borderRadius: 5,
      },
      {
        label: metric === "kwh" ? `${channelNames.b} (kWh)` : `${channelNames.b} (บาท)`,
        data: lastUsageData.buckets.map((b) => (metric === "kwh" ? b.kwh_b : b.cost_b)),
        backgroundColor: "rgba(168, 85, 247, 0.85)",
        borderRadius: 5,
      },
    ];
    stacked = false;
  } else if (isTou) {
    datasets = [
      {
        label: metric === "kwh" ? "On-Peak (kWh)" : "On-Peak (บาท)",
        data: lastUsageData.buckets.map((b) => (metric === "kwh" ? b.on_peak_kwh : b.on_peak_cost)),
        backgroundColor: "rgba(249, 115, 22, 0.85)",
        borderRadius: 4,
      },
      {
        label: metric === "kwh" ? "Off-Peak (kWh)" : "Off-Peak (บาท)",
        data: lastUsageData.buckets.map((b) => (metric === "kwh" ? b.off_peak_kwh : b.off_peak_cost)),
        backgroundColor: "rgba(56, 189, 248, 0.85)",
        borderRadius: 4,
      },
    ];
    stacked = true;
  } else {
    const chTag =
      lastUsageData.channel === "a"
        ? channelNames.a
        : lastUsageData.channel === "b"
          ? channelNames.b
          : "รวม 2 Channel";
    const barColor =
      lastUsageData.channel === "b"
        ? "rgba(168, 85, 247, 0.85)"
        : metric === "kwh"
          ? "rgba(56, 189, 248, 0.85)"
          : "rgba(16, 185, 129, 0.85)";
    datasets = [
      {
        label: metric === "kwh" ? `${chTag} (kWh)` : `${chTag} (บาท)`,
        data: lastUsageData.buckets.map((b) => (metric === "kwh" ? b.kwh : b.cost)),
        backgroundColor: barColor,
        borderRadius: 6,
      },
    ];
    stacked = false;
  }

  const ctx = document.getElementById("usageChart").getContext("2d");
  if (usageChart) usageChart.destroy();
  usageChart = new Chart(ctx, {
    type: "bar",
    data: { labels, datasets },
    plugins: [barValueLabelsPlugin],
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: {
        padding: { top: 22 },
      },
      plugins: {
        legend: { labels: { color: "#cbd5e1" } },
      },
      scales: {
        x: {
          stacked,
          ticks: { color: "#94a3b8" },
          grid: { color: "rgba(148, 163, 184, 0.08)" },
        },
        y: {
          stacked,
          beginAtZero: true,
          grace: "12%",
          ticks: { color: "#94a3b8" },
          grid: { color: "rgba(148, 163, 184, 0.1)" },
        },
      },
    },
  });
}

function renderTable(data) {
  const isTou = data.tariff_mode === "tou";
  const showChCols = data.channel === "all" || data.channel === "split";
  const tbody = document.getElementById("usageTableBody");
  tbody.replaceChildren();

  data.buckets.forEach((b) => {
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-800/40";

    const addCell = (text, cls) => {
      const td = document.createElement("td");
      td.className = cls;
      td.textContent = text;
      tr.appendChild(td);
    };

    addCell(String(b.label), "py-2 px-3 font-medium text-slate-200");
    addCell(b.kwh.toFixed(3), "py-2 px-3 text-right text-sky-400");
    if (showChCols) {
      addCell(b.kwh_a.toFixed(3), "py-2 px-3 text-right text-sky-300");
      addCell(b.kwh_b.toFixed(3), "py-2 px-3 text-right text-purple-300");
    }
    if (isTou) {
      addCell(b.on_peak_kwh.toFixed(3), "py-2 px-3 text-right text-orange-400");
      addCell(b.off_peak_kwh.toFixed(3), "py-2 px-3 text-right text-cyan-400");
    }
    addCell(b.cost.toFixed(2), "py-2 px-3 text-right text-emerald-400");
    tbody.appendChild(tr);
  });
}

function exportCsv() {
  window.location.href = `/api/export/csv?${buildUsageQueryParams()}`;
}

async function triggerSync() {
  const btn = document.getElementById("btnSyncNow");
  btn.disabled = true;
  btn.textContent = "กำลัง Sync...";
  try {
    const res = await fetch("/api/sync", { method: "POST" });
    const data = await res.json();
    if (data.ok) {
      showToast(data.message, "success");
      loadDashboard();
    } else {
      showToast(data.message || "Sync ไม่สำเร็จ", "error");
    }
  } catch (e) {
    showToast("เกิดข้อผิดพลาดในการเชื่อมต่อ", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Sync ตอนนี้";
  }
}

async function loadDashboard() {
  await Promise.all([loadSummary(), loadUsage()]);
}

// ==================== SETTINGS ====================

function toggleTariffMode() {
  const mode = document.querySelector('input[name="tariffMode"]:checked')?.value || "flat";
  document.getElementById("flatRatePanel").classList.toggle("hidden", mode !== "flat");
  document.getElementById("touPanel").classList.toggle("hidden", mode !== "tou");
}

function toggleCustomDps() {
  const preset = document.getElementById("tuyaPreset").value;
  document.getElementById("customDpsPanel").classList.toggle("hidden", preset !== "custom");
}

async function loadSettings() {
  const res = await fetch("/api/settings");
  const cfg = await res.json();

  // Tariff
  const t = cfg.tariff;
  const radio = document.querySelector(`input[name="tariffMode"][value="${t.mode}"]`);
  if (radio) radio.checked = true;
  document.getElementById("flatRate").value = t.flat_rate ?? 5.0;
  document.getElementById("ftRate").value = t.ft_rate ?? 0.0;
  document.getElementById("vatPercent").value = t.vat_percent ?? 0.0;

  const tou = t.tou || {};
  document.getElementById("touOnPeakRate").value = tou.on_peak_rate ?? 5.7982;
  document.getElementById("touOffPeakRate").value = tou.off_peak_rate ?? 2.6369;
  document.getElementById("touStartHour").value = tou.on_peak_start_hour ?? 9;
  document.getElementById("touEndHour").value = tou.on_peak_end_hour ?? 22;

  const days = new Set(tou.on_peak_days || [0, 1, 2, 3, 4]);
  document.querySelectorAll("#touDaysContainer input[type=checkbox]").forEach((cb) => {
    cb.checked = days.has(Number(cb.value));
  });
  document.getElementById("touHolidays").value = (tou.holidays || []).join("\n");
  toggleTariffMode();

  // Tuya
  const ty = cfg.tuya;
  document.getElementById("tuyaIp").value = ty.ip || "192.168.1.100";
  document.getElementById("tuyaDeviceId").value = ty.device_id || "";
  const localKeyInput = document.getElementById("tuyaLocalKey");
  localKeyInput.value = "";
  localKeyInput.placeholder = ty.local_key_set
    ? "บันทึกไว้แล้ว (เว้นว่างไว้หากไม่ต้องการเปลี่ยน)"
    : "16-char local key";
  document.getElementById("tuyaVersion").value = String(ty.version || "3.3");
  document.getElementById("tuyaInterval").value = ty.sync_interval_minutes ?? 60;
  document.getElementById("tuyaPreset").value = ty.dps_preset || "auto";
  document.getElementById("tuyaChannelAName").value = ty.channel_a_name || "Channel A";
  document.getElementById("tuyaChannelBName").value = ty.channel_b_name || "Channel B";
  document.getElementById("tuyaEnabled").checked = Boolean(ty.enabled);

  const dm = ty.dps_map || {};
  document.getElementById("dpTotalKwh").value = dm.total_kwh_dp ?? "17";
  document.getElementById("scaleTotalKwh").value = dm.total_kwh_scale ?? 0.01;
  document.getElementById("dpPower").value = dm.power_dp ?? "19";
  document.getElementById("scalePower").value = dm.power_scale ?? 0.1;
  document.getElementById("dpVoltage").value = dm.voltage_dp ?? "20";
  document.getElementById("scaleVoltage").value = dm.voltage_scale ?? 0.1;
  document.getElementById("dpCurrent").value = dm.current_dp ?? "18";
  document.getElementById("scaleCurrent").value = dm.current_scale ?? 0.001;
  toggleCustomDps();
}

async function saveTariff() {
  const mode = document.querySelector('input[name="tariffMode"]:checked')?.value || "flat";
  const onPeakDays = Array.from(
    document.querySelectorAll("#touDaysContainer input[type=checkbox]:checked")
  ).map((cb) => Number(cb.value));

  const holidays = document
    .getElementById("touHolidays")
    .value.split("\n")
    .map((s) => s.trim())
    .filter((s) => /^\d{4}-\d{2}-\d{2}$/.test(s));

  const payload = {
    mode,
    flat_rate: Number(document.getElementById("flatRate").value || 5.0),
    ft_rate: Number(document.getElementById("ftRate").value || 0.0),
    vat_percent: Number(document.getElementById("vatPercent").value || 0.0),
    currency: "THB",
    tou: {
      on_peak_rate: Number(document.getElementById("touOnPeakRate").value || 5.7982),
      off_peak_rate: Number(document.getElementById("touOffPeakRate").value || 2.6369),
      on_peak_start_hour: Number(document.getElementById("touStartHour").value || 9),
      on_peak_end_hour: Number(document.getElementById("touEndHour").value || 22),
      on_peak_days: onPeakDays,
      holidays,
    },
  };

  const res = await fetch("/api/settings/tariff", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (res.ok) {
    showToast("บันทึกการตั้งค่าค่าไฟเรียบร้อยแล้ว", "success");
    loadSummary();
  } else {
    showToast("บันทึกไม่สำเร็จ", "error");
  }
}

function collectTuyaPayload() {
  return {
    ip: document.getElementById("tuyaIp").value.trim(),
    device_id: document.getElementById("tuyaDeviceId").value.trim(),
    local_key: document.getElementById("tuyaLocalKey").value.trim(),
    version: document.getElementById("tuyaVersion").value,
    sync_interval_minutes: Number(document.getElementById("tuyaInterval").value || 60),
    enabled: document.getElementById("tuyaEnabled").checked,
    dps_preset: document.getElementById("tuyaPreset").value,
    channel_a_name: document.getElementById("tuyaChannelAName").value.trim() || "Channel A",
    channel_b_name: document.getElementById("tuyaChannelBName").value.trim() || "Channel B",
    dps_map: {
      total_kwh_dp: document.getElementById("dpTotalKwh").value.trim(),
      total_kwh_scale: Number(document.getElementById("scaleTotalKwh").value || 0.01),
      power_dp: document.getElementById("dpPower").value.trim(),
      power_scale: Number(document.getElementById("scalePower").value || 0.1),
      voltage_dp: document.getElementById("dpVoltage").value.trim(),
      voltage_scale: Number(document.getElementById("scaleVoltage").value || 0.1),
      current_dp: document.getElementById("dpCurrent").value.trim(),
      current_scale: Number(document.getElementById("scaleCurrent").value || 0.001),
    },
  };
}

async function saveTuya() {
  const res = await fetch("/api/settings/tuya", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(collectTuyaPayload()),
  });
  if (res.ok) {
    showToast("บันทึกการตั้งค่า Tuya เรียบร้อยแล้ว", "success");
    loadSummary();
  } else {
    showToast("บันทึกไม่สำเร็จ", "error");
  }
}

async function testTuya() {
  const out = document.getElementById("tuyaTestOutput");
  out.classList.remove("hidden");
  out.textContent = "กำลังเชื่อมต่อกับมิเตอร์...";
  const res = await fetch("/api/tuya/test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(collectTuyaPayload()),
  });
  const data = await res.json();
  out.textContent = JSON.stringify(data, null, 2);
  if (data.ok) showToast("เชื่อมต่อมิเตอร์สำเร็จ!", "success");
  else showToast(data.error || "เชื่อมต่อไม่สำเร็จ", "error");
}

async function loadSyncLogs() {
  const res = await fetch("/api/sync/logs?limit=15");
  const data = await res.json();
  const el = document.getElementById("syncLogsList");
  el.replaceChildren();

  if (!data.logs.length) {
    const empty = document.createElement("div");
    empty.className = "text-slate-500";
    empty.textContent = "ยังไม่มีประวัติการ Sync";
    el.appendChild(empty);
    return;
  }

  data.logs.forEach((l) => {
    const row = document.createElement("div");
    row.className = "flex gap-2";

    const statusSpan = document.createElement("span");
    statusSpan.className = l.status === "success" ? "text-emerald-400" : "text-rose-400";
    statusSpan.textContent = `[${l.status}]`;

    const tsSpan = document.createElement("span");
    tsSpan.className = "text-slate-500";
    tsSpan.textContent = String(l.timestamp ?? "");

    const msgSpan = document.createElement("span");
    msgSpan.className = "text-slate-300";
    msgSpan.textContent = String(l.message ?? "");

    row.append(statusSpan, tsSpan, msgSpan);
    el.appendChild(row);
  });
}

// Init
initYearOptions();
initHourFilters();
syncDateInputs();
const weekAgo = new Date(currentDate);
weekAgo.setDate(weekAgo.getDate() - 6);
document.getElementById("startDatePicker").value = formatDateInput(weekAgo);
document.getElementById("endDatePicker").value = formatDateInput(currentDate);
setChannel("all");
setPeriod("day");
loadSummary();

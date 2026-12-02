const BUILTINS = {
  retail_sales: { name: "Retail Sales & Orders (Raw)", url: "data/retail_sales_raw.csv", desc: "428 order records with missing ratings/discounts, duplicate rows, inconsistent casing, and revenue outliers." },
  ecommerce_customers: { name: "E-Commerce Customer Behavior (Raw)", url: "data/ecommerce_customers_raw.csv", desc: "385 customer profiles with tenure, spend, support tickets, churn probability, missing fields, and spend spikes." }
};

let datasets = {};
let activeKey = "retail_sales";
let activeReport = null;
let currentView = "overview";

function showToast(msg) { const t = document.getElementById("toast"); t.textContent = msg; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 3200); }

function decodeBytesFlexible(buffer) {
  for (const enc of ["utf-8", "windows-1252", "iso-8859-1"]) {
    try { return new TextDecoder(enc, { fatal: enc === "utf-8" }).decode(buffer); } catch {}
  }
  return new TextDecoder("windows-1252").decode(buffer);
}

function parseCSVText(text) {
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter(l => l.trim().length > 0);
  if (lines.length < 2) throw new Error("CSV must have a header row and at least one data row.");
  const first = lines[0];
  const counts = [",", ";", "\t", "|"].map(d => ({ d, n: first.split(d).length - 1 })).sort((a, b) => b.n - a.n);
  const sep = counts[0].n > 0 ? counts[0].d : ",";
  const headers = first.split(sep).map(h => h.trim().replace(/^"|"$/g, ""));
  const rows = lines.slice(1).map(line => {
    const vals = line.split(sep).map(v => v.trim().replace(/^"|"$/g, ""));
    const obj = {};
    headers.forEach((h, i) => obj[h] = vals[i] ?? "");
    return obj;
  });
  return { headers, rows };
}

function analyzeDataset(name, desc, text) {
  const { headers, rows } = parseCSVText(text);
  const initialRows = rows.length;
  const seen = new Set();
  const deduped = [];
  rows.forEach(r => {
    const sig = JSON.stringify(r);
    if (!seen.has(sig)) { seen.add(sig); deduped.push({ ...r }); }
  });
  const duplicatesRemoved = initialRows - deduped.length;

  let missingBefore = 0;
  const colMeta = [];
  const numericCols = [];

  headers.forEach(col => {
    const rawVals = deduped.map(r => r[col]);
    const missCnt = rows.filter(r => r[col] === "" || r[col] === null || r[col] === undefined || r[col].toLowerCase?.() === "nan").length;
    missingBefore += missCnt;
    const nonEmpty = rawVals.filter(v => v !== "" && v.toLowerCase() !== "nan");
    const numCount = nonEmpty.filter(v => !isNaN(Number(v))).length;
    const isNum = nonEmpty.length > 0 && numCount / nonEmpty.length >= 0.85;
    if (isNum) numericCols.push(col);
    colMeta.push({
      name: col, isNumeric: isNum, dtype: isNum ? "float64" : "string",
      unique: new Set(nonEmpty).size, missingBefore: missCnt,
      missingPct: Math.round((missCnt / initialRows) * 10000) / 100
    });
  });

  // Impute + IQR clip
  const outlierReport = [];
  const numericStats = [];
  numericCols.forEach(col => {
    const valid = deduped.map(r => Number(r[col])).filter(v => !isNaN(v) && deduped.some(x => x[col] !== "")).sort((a, b) => a - b);
    const nonBlankNums = deduped.filter(r => r[col] !== "" && !isNaN(Number(r[col]))).map(r => Number(r[col])).sort((a, b) => a - b);
    const med = nonBlankNums.length ? nonBlankNums[Math.floor(nonBlankNums.length / 2)] : 0;
    deduped.forEach(r => { if (r[col] === "" || isNaN(Number(r[col]))) r[col] = med; else r[col] = Number(r[col]); });

    const sorted = deduped.map(r => r[col]).sort((a, b) => a - b);
    const q1 = sorted[Math.floor(sorted.length * 0.25)] ?? 0;
    const q3 = sorted[Math.floor(sorted.length * 0.75)] ?? 0;
    const iqr = q3 - q1;
    const low = q1 - 1.5 * iqr, high = q3 + 1.5 * iqr;
    let outCnt = 0;
    deduped.forEach(r => {
      if (r[col] < low || r[col] > high) { outCnt++; if (iqr > 0) r[col] = Math.min(high, Math.max(low, r[col])); }
    });
    outlierReport.push({ column: col, q1: round2(q1), q3: round2(q3), iqr: round2(iqr), lower: round2(low), upper: round2(high), outliers: outCnt });

    const vals = deduped.map(r => r[col]);
    const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
    const variance = vals.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, vals.length - 1);
    const std = Math.sqrt(variance);
    const med2 = [...vals].sort((a, b) => a - b)[Math.floor(vals.length / 2)];
    const skew = std > 0 ? vals.reduce((a, b) => a + ((b - mean) / std) ** 3, 0) / vals.length : 0;
    numericStats.push({ column: col, mean: round2(mean), median: round2(med2), std: round2(std), min: round2(Math.min(...vals)), max: round2(Math.max(...vals)), skew: round2(skew) });
  });

  // Categorical mode + trim/title
  headers.filter(c => !numericCols.includes(c)).forEach(col => {
    const counts = {};
    deduped.forEach(r => {
      const v = String(r[col] || "").trim();
      r[col] = v;
      if (v && v.toLowerCase() !== "nan") counts[v] = (counts[v] || 0) + 1;
    });
    const mode = Object.entries(counts).sort((a, b) => b[1] - a[1])[0]?.[0] || "Unknown";
    deduped.forEach(r => { if (!r[col] || r[col].toLowerCase() === "nan") r[col] = mode; });
  });

  const totalOutliers = outlierReport.reduce((a, o) => a + o.outliers, 0);
  const insights = [
    `Removed ${duplicatesRemoved} duplicate rows and imputed ${missingBefore} missing cells.`,
    `Detected and IQR-capped ${totalOutliers} numeric outlier values across ${numericCols.length} numeric features.`
  ];

  let corrMatrix = [];
  if (numericCols.length >= 2) {
    const cols = numericCols.slice(0, 8);
    let bestPair = { c1: cols[0], c2: cols[1], r: 0 };
    corrMatrix = cols.map(c1 => cols.map(c2 => {
      const r = pearson(deduped.map(x => x[c1]), deduped.map(x => x[c2]));
      if (c1 !== c2 && Math.abs(r) > Math.abs(bestPair.r)) bestPair = { c1, c2, r };
      return round2(r);
    }));
    insights.push(`Strongest linear relationship: ${bestPair.c1} vs ${bestPair.c2} (r = ${round2(bestPair.r)}).`);
  }

  return { name, desc, headers, initialRows, cleanedRows: deduped.length, duplicatesRemoved, missingBefore, colMeta, numericCols, outlierReport, numericStats, insights, corrCols: numericCols.slice(0, 8), corrMatrix, cleanedData: deduped };
}

function round2(n) { return Math.round(n * 100) / 100; }
function pearson(xs, ys) {
  const n = xs.length; if (!n) return 0;
  const mx = xs.reduce((a, b) => a + b, 0) / n, my = ys.reduce((a, b) => a + b, 0) / n;
  let num = 0, dx = 0, dy = 0;
  for (let i = 0; i < n; i++) { const a = xs[i] - mx, b = ys[i] - my; num += a * b; dx += a * a; dy += b * b; }
  return dx && dy ? num / Math.sqrt(dx * dy) : 0;
}

async function init() {
  for (const [key, meta] of Object.entries(BUILTINS)) {
    const res = await fetch(meta.url);
    const text = await res.text();
    datasets[key] = analyzeDataset(meta.name, meta.desc, text);
  }
  refreshSelect();
  activeReport = datasets[activeKey];
  render();
}

function refreshSelect() {
  document.getElementById("datasetSelect").innerHTML = Object.entries(datasets).map(([k, d]) => `<option value="${k}" ${k===activeKey?'selected':''}>${d.name}</option>`).join("");
}

window.switchDataset = (k) => { activeKey = k; activeReport = datasets[k]; render(); };
window.setView = (v) => { currentView = v; document.querySelectorAll(".nav-item").forEach(a => a.classList.toggle("active", a.dataset.view === v)); render(); };

function render() {
  const root = document.getElementById("viewRoot");
  const titleEl = document.getElementById("pageTitle");
  const r = activeReport;
  if (!r) return;

  if (currentView === "overview") {
    titleEl.textContent = "Dataset Overview & Schema";
    root.innerHTML = `
      <section class="card">
        <div class="card-head"><h2>Upload Custom Dataset (CSV)</h2></div>
        <p style="color:var(--text-secondary); font-size:0.88rem; margin-bottom:12px;">Supports UTF-8, Windows-1252, and Latin-1 CSV files with automatic comma/semicolon/tab delimiter detection.</p>
        <form onsubmit="handleUpload(event)" style="display:flex; gap:12px; align-items:center; flex-wrap:wrap;">
          <input type="file" id="csvFile" accept=".csv" required />
          <button type="submit" class="btn btn-primary">Upload &amp; Run EDA</button>
        </form>
      </section>
      <section class="stats-grid">
        <div class="stat-card"><div class="label">Raw Rows</div><div class="value">${r.initialRows}</div></div>
        <div class="stat-card"><div class="label">Cleaned Rows</div><div class="value">${r.cleanedRows}</div></div>
        <div class="stat-card"><div class="label">Duplicates Removed</div><div class="value">${r.duplicatesRemoved}</div></div>
        <div class="stat-card"><div class="label">Missing Imputed</div><div class="value">${r.missingBefore}</div></div>
        <div class="stat-card"><div class="label">Columns</div><div class="value">${r.headers.length}</div></div>
      </section>
      <section class="card">
        <div class="card-head"><h2>${r.name}</h2><button class="btn btn-secondary btn-sm" onclick="setView('quality')">Cleaning Audit &rarr;</button></div>
        <p style="color:var(--text-secondary); font-size:0.88rem; margin-bottom:12px;">${r.desc}</p>
        <ul class="insights">${r.insights.map(i => `<li>${i}</li>`).join("")}</ul>
      </section>
      <section class="card">
        <div class="card-head"><h2>Column Schema &amp; Data Quality Summary</h2></div>
        <div class="table-wrap"><table><thead><tr><th>Column Name</th><th>Data Type</th><th>Unique Values</th><th>Missing (Raw)</th><th>Missing %</th></tr></thead><tbody>
          ${r.colMeta.map(c => `<tr><td><strong>${c.name}</strong></td><td><code>${c.dtype}</code></td><td>${c.unique}</td><td>${c.missingBefore}</td><td>${c.missingPct}%</td></tr>`).join("")}
        </tbody></table></div>
      </section>
    `;
  }

  else if (currentView === "quality") {
    titleEl.textContent = "Cleaning & Outliers";
    const totalOut = r.outlierReport.reduce((a, o) => a + o.outliers, 0);
    root.innerHTML = `
      <section class="stats-grid">
        <div class="stat-card"><div class="label">Initial Rows</div><div class="value">${r.initialRows}</div></div>
        <div class="stat-card"><div class="label">Deduplicated Rows</div><div class="value">${r.cleanedRows}</div></div>
        <div class="stat-card"><div class="label">Missing Before &rarr; After</div><div class="value">${r.missingBefore} &rarr; 0</div></div>
        <div class="stat-card"><div class="label">Outliers IQR-Capped</div><div class="value">${totalOut}</div></div>
      </section>
      <section class="card">
        <div class="card-head"><h2>IQR Outlier Detection Report</h2><button class="btn btn-primary btn-sm" onclick="downloadCleaned()">Download Cleaned CSV</button></div>
        <div class="table-wrap"><table><thead><tr><th>Numeric Column</th><th>Q1 (25%)</th><th>Q3 (75%)</th><th>IQR</th><th>Lower Bound</th><th>Upper Bound</th><th>Outliers Capped</th></tr></thead><tbody>
          ${r.outlierReport.map(o => `<tr><td><strong>${o.column}</strong></td><td>${o.q1}</td><td>${o.q3}</td><td>${o.iqr}</td><td>${o.lower}</td><td>${o.upper}</td><td><strong>${o.outliers}</strong></td></tr>`).join("")}
        </tbody></table></div>
      </section>
    `;
  }

  else if (currentView === "visualizations") {
    titleEl.textContent = "Visualizations";
    root.innerHTML = `
      <section class="card">
        <div class="card-head"><h2>Interactive Histogram &amp; Correlation Studio</h2></div>
        <div style="display:flex; gap:12px; flex-wrap:wrap; margin-bottom:16px; align-items:end;">
          <div><label style="display:block;font-size:0.78rem;color:var(--text-secondary);margin-bottom:4px;">Distribution Column</label>
          <select id="histCol" onchange="drawHist()">${r.numericCols.map(c=>`<option value="${c}">${c}</option>`).join("")}</select></div>
        </div>
        <div class="charts-grid">
          <div class="chart-box"><h3>Missing Value Audit (% Raw)</h3><canvas id="cMissing" width="520" height="300"></canvas></div>
          <div class="chart-box"><h3>Numeric Distribution (Cleaned)</h3><canvas id="cHist" width="520" height="300"></canvas></div>
          <div class="chart-box"><h3>Pearson Correlation Matrix</h3><canvas id="cCorr" width="520" height="340"></canvas></div>
        </div>
      </section>
    `;
    drawMissing();
    drawHist();
    drawCorr();
  }

  else if (currentView === "explorer") {
    titleEl.textContent = "Stats & Data Explorer";
    root.innerHTML = `
      <section class="card">
        <div class="card-head"><h2>Numeric Statistical Summary</h2></div>
        <div class="table-wrap"><table><thead><tr><th>Column</th><th>Mean</th><th>Median</th><th>Std Dev</th><th>Min</th><th>Max</th><th>Skewness</th></tr></thead><tbody>
          ${r.numericStats.map(s => `<tr><td><strong>${s.column}</strong></td><td>${s.mean}</td><td>${s.median}</td><td>${s.std}</td><td>${s.min}</td><td>${s.max}</td><td>${s.skew}</td></tr>`).join("")}
        </tbody></table></div>
      </section>
      <section class="card">
        <div class="card-head"><h2>Cleaned Dataset Explorer (First 50 Rows)</h2><input type="text" id="expSearch" placeholder="Filter rows" style="width:220px;" oninput="filterExplorer()" /></div>
        <div class="table-wrap"><table><thead><tr>${r.headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody id="expBody"></tbody></table></div>
      </section>
    `;
    filterExplorer();
  }
}

window.filterExplorer = () => {
  const q = (document.getElementById("expSearch")?.value || "").toLowerCase();
  const rows = activeReport.cleanedData.filter(row => !q || Object.values(row).some(v => String(v).toLowerCase().includes(q))).slice(0, 50);
  document.getElementById("expBody").innerHTML = rows.map(row => `<tr>${activeReport.headers.map(h => `<td>${row[h]}</td>`).join("")}</tr>`).join("");
};

function drawMissing() {
  const cv = document.getElementById("cMissing"); if (!cv) return;
  const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, cv.width, cv.height);
  const cols = activeReport.colMeta.slice(0, 10);
  const maxPct = Math.max(10, ...cols.map(c => c.missingPct));
  const rowH = (cv.height - 30) / cols.length;
  ctx.font = "12px DM Sans, sans-serif";
  cols.forEach((c, i) => {
    const y = 16 + i * rowH;
    ctx.fillStyle = "#a1a1aa";
    ctx.fillText(c.name.slice(0, 18), 10, y + 14);
    const barW = ((c.missingPct / maxPct) * (cv.width - 210));
    ctx.fillStyle = c.missingPct > 0 ? "#f87171" : "#4ade80";
    ctx.fillRect(150, y + 3, Math.max(4, barW), Math.max(10, rowH - 10));
    ctx.fillStyle = "#f4f4f5";
    ctx.fillText(`${c.missingPct}%`, 158 + Math.max(4, barW), y + 14);
  });
}

window.drawHist = () => {
  const cv = document.getElementById("cHist"); const sel = document.getElementById("histCol");
  if (!cv || !sel || !sel.value) return;
  const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, cv.width, cv.height);
  const vals = activeReport.cleanedData.map(r => Number(r[sel.value])).filter(v => !isNaN(v));
  const min = Math.min(...vals), max = Math.max(...vals);
  const bins = 14, counts = new Array(bins).fill(0);
  vals.forEach(v => {
    const idx = max === min ? 0 : Math.min(bins - 1, Math.floor(((v - min) / (max - min)) * bins));
    counts[idx]++;
  });
  const maxC = Math.max(1, ...counts);
  const bw = (cv.width - 40) / bins;
  counts.forEach((c, i) => {
    const h = (c / maxC) * (cv.height - 55);
    ctx.fillStyle = "#38bdf8";
    ctx.fillRect(24 + i * bw, cv.height - 30 - h, bw - 4, h);
  });
  ctx.fillStyle = "#a1a1aa"; ctx.font = "11px JetBrains Mono, monospace";
  ctx.fillText(`${round2(min)}`, 24, cv.height - 10);
  ctx.fillText(`${round2(max)}`, cv.width - 70, cv.height - 10);
};

function drawCorr() {
  const cv = document.getElementById("cCorr"); if (!cv || !activeReport.corrCols.length) return;
  const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, cv.width, cv.height);
  const cols = activeReport.corrCols, m = activeReport.corrMatrix, n = cols.length;
  const left = 110, top = 28, size = Math.min(36, Math.floor((cv.width - left - 20) / n));
  ctx.font = "11px DM Sans, sans-serif";
  for (let i = 0; i < n; i++) {
    ctx.fillStyle = "#a1a1aa";
    ctx.fillText(cols[i].slice(0, 12), 8, top + i * size + size * 0.65);
    for (let j = 0; j < n; j++) {
      const val = m[i][j];
      ctx.fillStyle = val >= 0 ? `rgba(56, 189, 248, ${Math.abs(val) * 0.85 + 0.1})` : `rgba(248, 113, 113, ${Math.abs(val) * 0.85 + 0.1})`;
      ctx.fillRect(left + j * size, top + i * size, size - 2, size - 2);
      ctx.fillStyle = "#f4f4f5";
      ctx.fillText(val.toFixed(1), left + j * size + 5, top + i * size + size * 0.65);
    }
  }
}

window.handleUpload = async (e) => {
  e.preventDefault();
  const f = document.getElementById("csvFile").files[0];
  if (!f) return;
  try {
    const buf = await f.arrayBuffer();
    const text = decodeBytesFlexible(buf);
    const slug = f.name.replace(/\.[^.]+$/, "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_");
    datasets[slug] = analyzeDataset(`Uploaded: ${f.name}`, `Custom uploaded CSV (${f.name})`, text);
    activeKey = slug; activeReport = datasets[slug];
    refreshSelect();
    showToast(`Analyzed ${f.name}`);
    render();
  } catch (err) { showToast(err.message); }
};

window.downloadCleaned = () => {
  const r = activeReport;
  const lines = [r.headers.join(","), ...r.cleanedData.map(row => r.headers.map(h => row[h]).join(","))];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
  a.download = `${activeKey}_cleaned.csv`; a.click();
};

document.querySelectorAll(".nav-item").forEach(a => { a.onclick = (e) => { e.preventDefault(); setView(a.dataset.view); }; });
init();

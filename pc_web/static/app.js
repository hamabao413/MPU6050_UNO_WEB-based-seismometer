(() => {
  const $ = (id) => document.getElementById(id);

  const elStatus = $("statusText");
  const elPort = $("portText");
  const elRate = $("rateText");
  const elTemp = $("tempText");
  const elVer = $("ver");

  // 先顯示前端版本（避免尚未抓到 /api/stats 時顯示 —）
  try{ if(window.__APP_VERSION__) elVer.textContent = window.__APP_VERSION__; }catch(_){ }

  const elLog = $("log");

  const btnPause = $("btnPause");
  const btnClear = $("btnClear");
  const btnCopy = $("btnCopy");
  const chkAutoScale = $("chkAutoScale");
  const gain = $("gain");
  const gainVal = $("gainVal");
  const modeSel = $("modeSel");
  const winSec = $("winSec");
  const winSecVal = $("winSecVal");

  gainVal.textContent = gain.value;
  if(winSecVal && winSec) winSecVal.textContent = winSec.value;

  const canvas = $("scope");
  const ctx = canvas.getContext("2d");

  const MAX_POINTS = 6000; // 依照視窗秒數動態顯示，保留較多點以利低延遲滾動
const values = new Array(MAX_POINTS).fill(0);
const timesMs = new Array(MAX_POINTS).fill(0);
const events = [];
let head = 0;
let count = 0;

  let paused = false;
  let sampleCounter = 0;
  let lastRateAt = performance.now();
  let rate = 0;
  let latencyMs = 0;

  function pushValue(v, t){
    values[head] = v;
    timesMs[head] = t;
    head = (head + 1) % MAX_POINTS;
    count = Math.min(MAX_POINTS, count + 1);
  }

  function markEvent(ev){
    const idx = (head - 1 + MAX_POINTS) % MAX_POINTS;
    events.push({ idx, n: ev.n, strength: ev.strength_g, ts_iso: ev.ts_iso });
    while(events.length > 80) events.shift();
  }

  function logLine(s){
    const lines = elLog.textContent.split("\n").filter(x => x.length);
    lines.push(s);
    while(lines.length > 80) lines.shift();
    elLog.textContent = lines.join("\n") + "\n";
    elLog.scrollTop = elLog.scrollHeight;
  }

  function setStatus(text, level){
    elStatus.textContent = text;
    elStatus.style.color =
      level === "ok" ? "var(--good)" :
      level === "warn" ? "var(--warn)" :
      level === "bad" ? "var(--bad)" :
      "var(--text)";
  }

  function draw(){
    const w = canvas.width;
    const h = canvas.height;

    ctx.clearRect(0,0,w,h);
    ctx.fillStyle = "rgba(0,0,0,0.25)";
    ctx.fillRect(0,0,w,h);

    // grid
    ctx.strokeStyle = "rgba(34,48,92,0.55)";
    ctx.lineWidth = 1;
    const gridX = 60;
    const gridY = 60;
    for(let x=0; x<=w; x+=gridX){
      ctx.beginPath(); ctx.moveTo(x,0); ctx.lineTo(x,h); ctx.stroke();
    }
    for(let y=0; y<=h; y+=gridY){
      ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(w,y); ctx.stroke();
    }

    // baseline
    ctx.strokeStyle = "rgba(125,211,252,0.35)";
    ctx.beginPath();
    ctx.moveTo(0, h*0.72);
    ctx.lineTo(w, h*0.72);
    ctx.stroke();
    // waveform (fixed time window)
    ctx.strokeStyle = "rgba(125,211,252,0.95)";
    ctx.lineWidth = 2;
    ctx.beginPath();

    const baseline = h*0.72;

    const nowMs = (count > 0) ? timesMs[(head - 1 + MAX_POINTS) % MAX_POINTS] : 0;
    const winS = (winSec && winSec.value) ? parseInt(winSec.value, 10) : 20;
    const winMs = Math.max(1000, winS * 1000);
    const startMs = nowMs - winMs;

    // 收集在視窗內的點（由舊到新）
    const points = [];
    const maxScan = Math.min(count, MAX_POINTS);
    for(let k=0;k<maxScan;k++){
      const idx = (head - 1 - k + MAX_POINTS) % MAX_POINTS;
      const t = timesMs[idx];
      if(t <= 0) continue;
      if(t < startMs) break;
      points.push({t, v: values[idx], idx});
    }
    points.reverse();

    // scale
    const g = parseFloat(gain.value);
    let maxAbs = 0.2;
    if(chkAutoScale.checked && points.length > 10){
      for(const p of points){
        const av = Math.abs(p.v);
        if(av > maxAbs) maxAbs = av;
      }
      maxAbs = Math.max(0.03, maxAbs);
    }
    const scale = (h*0.55) / (maxAbs * g);

    for(let i=0;i<points.length;i++){
      const p = points[i];
      const x = ((p.t - startMs) / winMs) * w;
      const y = baseline - p.v * scale;
      if(i === 0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
    }
    ctx.stroke();

    // events markers (within window)
    ctx.strokeStyle = "rgba(251,113,133,0.9)";
    ctx.lineWidth = 1.5;
    for(const ev of events){
      const evIdx = ev.idx;
      const t = timesMs[evIdx] || nowMs;
      if(t < startMs) continue;
      const x = ((t - startMs) / winMs) * w;
      ctx.beginPath(); ctx.moveTo(x,0); ctx.lineTo(x,h); ctx.stroke();
    }

    // HUD
    ctx.fillStyle = "rgba(232,236,255,0.9)";
    ctx.font = "12px ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Arial, 'Noto Sans TC'";
    const modeText = (modeSel && modeSel.value) ? modeSel.value : "strength_g";
    ctx.fillText(`Mode=${modeText}  Win=${winS}s  Gain=${g.toFixed(1)}  Peak≈${maxAbs.toFixed(3)}  Rate≈${rate.toFixed(1)} lines/s  Lat≈${latencyMs.toFixed(0)}ms`, 12, 18);

    requestAnimationFrame(draw);
  }

  async function refreshStats(){
    try{
      const r = await fetch("/api/stats");
      const j = await r.json();
      elVer.textContent = j.version || "—";
      elPort.textContent = `${j.stats.port || "—"} @ ${j.stats.baud || "—"}`;

      const age = j.stats.age_ms ?? 999999;
      if(age < 1000) setStatus("即時資料接收中", "ok");
      else if(age < 5000) setStatus("資料間歇（可能正在校正或震動很小）", "warn");
      else setStatus("資料逾時（確認 Arduino 是否在輸出/序列埠是否正確）", "bad");

      elRate.textContent = `${rate.toFixed(1)} lines/s`;
    }catch(e){
      setStatus("無法取得狀態（伺服器可能未啟動）", "bad");
    }
  }

  function startSSE(){
    const es = new EventSource("/events");

    es.onmessage = (e) => {
      if(!e.data) return;
      let msg;
      try{ msg = JSON.parse(e.data); }catch(_){ return; }

      if(msg.type === "hello"){
        elVer.textContent = msg.version || "—";
        logLine(`[HELLO] ${msg.server_time || ""} | version=${msg.version || ""}`);
        return;
      }

      if(msg.type === "status"){
        const lv = msg.level || "info";
        logLine(`[${lv.toUpperCase()}] ${msg.message || ""}`);
        return;
      }

      if(msg.type === "log"){
        logLine(msg.line || "");
        return;
      }

      if(msg.type === "event"){
        markEvent(msg.event);
        logLine(`[EVENT] #${msg.event.n} strength=${(msg.event.strength_g ?? 0).toFixed(3)}g t_ms=${msg.event.t_ms}`);
        return;
      }
      if(msg.type === "sample"){
        if(paused) return;
        const s = msg.sample;

        // 模式選擇：以「震動強度」為主，提供標準單位顯示
        const strength_g = Number(s.strength_g ?? 0);
        const g0 = 9.80665;
        const strength_ms2 = strength_g * g0;
        const strength_gal = strength_ms2 * 100.0; // 1 Gal = 1 cm/s^2

        const mag_g = Number(s.mag_g ?? 0);

        let v = strength_g;
        if(modeSel && modeSel.value === "strength_ms2") v = strength_ms2;
        else if(modeSel && modeSel.value === "strength_gal") v = strength_gal;
        else if(modeSel && modeSel.value === "mag_g") v = mag_g;

        const t = Number(s.t_ms ?? 0);
        pushValue(v, t);

        const temp = Number(s.temp_c ?? NaN);
        if(!Number.isNaN(temp)) elTemp.textContent = `${temp.toFixed(2)} °C`;

        // 估算端到端延遲（server 接收時間 rx_ms → browser now）
        const rx = Number(s.rx_ms ?? 0);
        if(rx > 0) latencyMs = Math.max(0, Date.now() - rx);

        sampleCounter++;
        const now = performance.now();
        if(now - lastRateAt >= 1000){
          rate = sampleCounter / ((now - lastRateAt)/1000);
          sampleCounter = 0;
          lastRateAt = now;
        }
        return;
      }
    };

    es.addEventListener("ping", () => {});
    es.onerror = () => {
      setStatus("SSE 連線中斷，嘗試重新連線…", "warn");
      logLine("[WARN] SSE disconnected.");
    };
  }

  btnPause.addEventListener("click", () => {
    paused = !paused;
    btnPause.textContent = paused ? "繼續" : "暫停";
  });

  btnClear.addEventListener("click", () => {
    values.fill(0);
    head = 0;
    count = 0;
    events.length = 0;
    elLog.textContent = "";
  });

  btnCopy.addEventListener("click", async () => {
    try{
      await navigator.clipboard.writeText(elLog.textContent);
      logLine("[OK] 已複製到剪貼簿");
    }catch(e){
      logLine("[ERR] 複製失敗（瀏覽器權限限制）");
    }
  });

  gain.addEventListener("input", () => {
    gainVal.textContent = gain.value;
  if(winSecVal && winSec) winSecVal.textContent = winSec.value;
  });

  setInterval(refreshStats, 1200);
  refreshStats();

  startSSE();
  requestAnimationFrame(draw);
})();

const refreshSeconds = Number(document.body.dataset.refreshSeconds || "3");

function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "-";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let value = Number(bytes);
  let unit = units[0];
  for (const candidate of units) {
    unit = candidate;
    if (value < 1024 || candidate === units[units.length - 1]) break;
    value /= 1024;
  }
  return `${value.toFixed(1)} ${unit}`;
}

function setHTML(id, html) {
  document.getElementById(id).innerHTML = html;
}

function clampPercent(value) {
  return Math.max(0, Math.min(Number(value || 0), 100));
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderOverview(data) {
  const disks = data.overview.primary_disks
    .map((disk) => `<div class="muted">${escapeHtml(disk.mountpoint)} ${disk.used_text} / ${disk.total_text}</div>`)
    .join("");
  setHTML("overview-stats", `
    <div class="stat-card"><div class="muted">当前在线人数</div><div class="stat-value">${data.overview.online_user_count}</div></div>
    <div class="stat-card"><div class="muted">资源占用用户数</div><div class="stat-value">${data.overview.resource_user_count}</div></div>
    <div class="stat-card"><div class="muted">GPU 已用 / 总数</div><div class="stat-value">${data.overview.gpu_used_count} / ${data.overview.gpu_total_count}</div></div>
    <div class="stat-card"><div class="muted">内存已用 / 总量</div><div class="stat-value">${data.overview.memory_used_text} / ${data.overview.memory_total_text}</div></div>
    <div class="stat-card"><div class="muted">Load Average</div><div class="stat-value">${data.overview.load_average.one} ${data.overview.load_average.five} ${data.overview.load_average.fifteen}</div></div>
    <div class="stat-card"><div class="muted">主要磁盘</div>${disks}</div>
  `);
}

function renderCpu(data) {
  const topology = data.cpu.topology || { socket_count: 0, socket_groups: [] };
  document.getElementById("cpu-load").textContent =
    `总 CPU: ${data.cpu.total_percent}% | 物理核心 ${data.cpu.physical_cores} | 逻辑核心 ${data.cpu.logical_cores} | Load Average: ${data.cpu.load_average.one} ${data.cpu.load_average.five} ${data.cpu.load_average.fifteen}`;
  if (topology.socket_groups && topology.socket_groups.length > 1) {
    setHTML("cpu-cores", topology.socket_groups.map((group) => `
      <section class="cpu-socket">
        <div class="cpu-socket-title">${escapeHtml(group.label)}</div>
        <div class="cpu-socket-grid">
          ${group.cpu_ids.map((cpuId) => {
            const value = data.cpu.per_core_percent[cpuId] ?? 0;
            return `
              <div class="cpu-core">
                <div class="list-line"><strong>CPU ${cpuId}</strong><span>${value}%</span></div>
                <div class="bar"><span style="width:${clampPercent(value)}%"></span></div>
              </div>
            `;
          }).join("")}
        </div>
      </section>
    `).join(""));
    return;
  }
  setHTML("cpu-cores", data.cpu.per_core_percent.map((value, index) => `
    <div class="cpu-core">
      <div class="list-line"><strong>CPU ${index}</strong><span>${value}%</span></div>
      <div class="bar"><span style="width:${clampPercent(value)}%"></span></div>
    </div>
  `).join(""));
}

function renderGpus(data) {
  const error = document.getElementById("gpu-error");
  if (data.gpu_error) {
    error.textContent = `GPU 数据不可用: ${data.gpu_error}`;
    error.classList.remove("hidden");
  } else {
    error.classList.add("hidden");
  }
  setHTML("gpu-list", data.gpus.map((gpu) => {
    const statusClass = `gpu-card state-${escapeHtml(gpu.status.state)}`;
    const powerText = gpu.power_limit_w === null || gpu.power_limit_w === undefined
      ? `${gpu.power_draw_w ?? "-"} W`
      : `${gpu.power_draw_w ?? "-"} / ${gpu.power_limit_w} W`;
    const statusMeta = `<span class="gpu-state-badge">${escapeHtml(gpu.status.label)}</span><span class="muted">${escapeHtml(gpu.status.hint)}</span>`;
    const summary = `
      <div class="gpu-summary">
        <div class="metric-tile">
          <span class="metric-label">利用率</span>
          <strong>${gpu.utilization_percent ?? "-"}%</strong>
          <div class="bar compact"><span style="width:${clampPercent(gpu.utilization_percent)}%"></span></div>
        </div>
        <div class="metric-tile">
          <span class="metric-label">显存</span>
          <strong>${gpu.memory_used_mb ?? "-"} / ${gpu.memory_total_mb ?? "-"} MiB</strong>
          <div class="bar compact"><span style="width:${clampPercent(gpu.memory_percent)}%"></span></div>
        </div>
        <div class="metric-inline"><span>温度</span><strong>${gpu.temperature_c ?? "-"}°C</strong></div>
        <div class="metric-inline"><span>功耗</span><strong>${powerText}</strong></div>
      </div>
    `;
    const users = gpu.users.length
      ? gpu.users.map((user) => `
        <div class="gpu-user-row">
          <div class="list-line"><strong>${escapeHtml(user.username)}</strong><span>${user.memory_mb} MiB</span></div>
          <div class="chips">${(user.task_types || []).map((tag) => `<span class="chip">${escapeHtml(tag)}</span>`).join("") || '<span class="chip ghost-chip">unclassified</span>'}</div>
          <div class="muted">${(user.slurm_job_ids || []).length ? `Job ${user.slurm_job_ids.map((jobId) => escapeHtml(jobId)).join(", ")}` : "无 Slurm Job ID"}</div>
        </div>
      `).join("")
      : `<div class="gpu-user-empty">当前无人占用</div>`;
    return `
      <article class="${statusClass}">
        <div class="gpu-card-head">
          <div>
            <div class="gpu-title">GPU ${gpu.index}</div>
            <div class="muted">${escapeHtml(gpu.name)}</div>
          </div>
          <div class="gpu-state">${statusMeta}</div>
        </div>
        ${summary}
        <div class="gpu-owners">
          <div class="section-mini-title">当前占用用户</div>
          ${users}
        </div>
      </article>
    `;
  }).join("") || `<div class="muted">未检测到 GPU 数据。</div>`);
}

function renderMemory(data) {
  document.getElementById("memory-summary").innerHTML =
    `<div class="list-line"><strong>系统内存</strong><span>${formatBytes(data.memory.used_bytes)} / ${formatBytes(data.memory.total_bytes)} (${data.memory.percent}%)</span></div>`;
  setHTML("memory-users", data.memory_by_user.map((item) => `
    <div class="list-line">
      <span>${escapeHtml(item.username)}</span>
      <strong>${formatBytes(item.memory_bytes)}</strong>
    </div>
  `).join("") || `<div class="muted">当前没有可归属的内存占用。</div>`);
}

function renderDisks(data) {
  setHTML("disk-list", data.disks.map((disk) => `
    <article class="disk-card">
      <div class="list-line"><strong>${escapeHtml(disk.mountpoint)}</strong><span>${disk.kind.toUpperCase()}</span></div>
      <div class="muted">${escapeHtml(disk.device)} | ${escapeHtml(disk.fstype)}</div>
      <div class="muted">${formatBytes(disk.used_bytes)} / ${formatBytes(disk.total_bytes)} 已用 ${disk.percent}% </div>
      <div class="bar"><span style="width:${Math.min(disk.percent, 100)}%"></span></div>
    </article>
  `).join(""));
}

function renderOnlineUsers(data) {
  setHTML("online-users", data.online_users.map((user) => `
    <article class="user-card">
      <div class="list-line"><strong>${escapeHtml(user.username)}</strong><span>${user.session_count} 个会话</span></div>
      <div class="muted">登录时间: ${user.login_times.join(", ") || "-"}</div>
      <div class="muted">CPU ${user.resource_summary.cpu_percent}% | 内存 ${user.resource_summary.memory_text} | GPU ${user.resource_summary.gpu_count} 张 / ${user.resource_summary.gpu_memory_mb} MiB</div>
      <div class="chips">${user.resource_summary.task_types.map((tag) => `<span class="chip">${escapeHtml(tag)}</span>`).join("")}</div>
    </article>
  `).join("") || `<div class="muted">当前没有在线用户。</div>`);
}

function renderResourceUsers(data) {
  const error = document.getElementById("slurm-error");
  if (data.slurm_error) {
    error.textContent = `Slurm 数据不可用: ${data.slurm_error}`;
    error.classList.remove("hidden");
  } else {
    error.classList.add("hidden");
  }
  setHTML("resource-users", data.resource_users.map((user) => `
    <article class="user-card">
      <div class="list-line"><strong>${escapeHtml(user.username)}</strong><span>${user.online ? "在线" : "离线"}</span></div>
      <div class="muted">CPU ${user.cpu_percent}% | 内存 ${formatBytes(user.memory_bytes)} | GPU ${user.gpu_count} 张 / ${user.gpu_memory_mb} MiB</div>
      <div class="chips">${user.task_types.map((tag) => `<span class="chip">${escapeHtml(tag)}</span>`).join("")}</div>
      <div class="muted">Slurm: ${user.slurm_jobs.map((job) => escapeHtml(job.job_id)).join(", ") || "-" }${user.has_more_slurm_jobs ? " + more" : ""}</div>
    </article>
  `).join("") || `<div class="muted">当前没有资源占用用户。</div>`);
}

function renderTopProcesses(data) {
  setHTML("top-processes", data.top_processes.map((process) => `
    <article class="process-card">
      <div class="list-line"><strong>${escapeHtml(process.username)}</strong><span>PID ${process.pid}</span></div>
      <div class="muted">${escapeHtml(process.command)} | ${escapeHtml(process.tty || "?")} | ${escapeHtml(process.task_type)}</div>
      <div class="muted">CPU ${process.cpu_percent}% | 内存 ${escapeHtml(process.memory_text)}</div>
      <div class="process-command">${escapeHtml(process.args)}</div>
    </article>
  `).join("") || `<div class="muted">当前没有可展示的活跃进程。</div>`);
}

function renderRecentLogins(data) {
  setHTML("recent-logins", data.recent_logins.map((item) => `
    <article class="log-card">
      <div class="list-line"><strong>${escapeHtml(item.username)}</strong><span>${item.online ? "当前在线" : "离线"}</span></div>
      <div class="muted">${escapeHtml(item.login_time_text)} | ${escapeHtml(item.terminal)} | ${escapeHtml(item.host)}</div>
    </article>
  `).join(""));
}

function renderSnapshotStatus(data) {
  const banner = document.getElementById("snapshot-status");
  const status = data.snapshot_status || { source: "unknown", is_stale: false, age_seconds: 0 };
  if (status.is_stale) {
    banner.textContent = `当前展示的是陈旧快照，距上次成功刷新 ${status.age_seconds}s。`;
    banner.className = "status-banner";
    return;
  }
  if (status.source === "cache") {
    banner.textContent = `当前展示的是缓存快照，缓存年龄 ${status.age_seconds}s。`;
    banner.className = "status-banner is-cache";
    return;
  }
  banner.textContent = "";
  banner.className = "status-banner hidden";
}

async function refreshDashboard() {
  const response = await fetch("/api/dashboard", { credentials: "same-origin" });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  const data = await response.json();
  document.getElementById("meta-text").textContent = `${data.identity.hostname} | 更新于 ${data.generated_at.replace("T", " ").slice(0, 19)} | ${refreshSeconds}s 刷新`;
  renderSnapshotStatus(data);
  renderOverview(data);
  renderCpu(data);
  renderGpus(data);
  renderMemory(data);
  renderDisks(data);
  renderOnlineUsers(data);
  renderResourceUsers(data);
  renderTopProcesses(data);
  renderRecentLogins(data);
}

async function run() {
  try {
    await refreshDashboard();
  } catch (error) {
    document.getElementById("meta-text").textContent = `刷新失败: ${error.message}`;
    document.getElementById("snapshot-status").textContent = "Observation degraded.";
    document.getElementById("snapshot-status").className = "status-banner";
  } finally {
    window.setTimeout(run, refreshSeconds * 1000);
  }
}

run();

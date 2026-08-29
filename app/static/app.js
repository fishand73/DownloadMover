const elements = {
  connection: document.querySelector("#connection"),
  warning: document.querySelector("#warning"),
  activeCount: document.querySelector("#active-count"),
  movedCount: document.querySelector("#moved-count"),
  movedBytes: document.querySelector("#moved-bytes"),
  lastScan: document.querySelector("#last-scan"),
  activeList: document.querySelector("#active-list"),
  historyList: document.querySelector("#history-list"),
  form: document.querySelector("#settings-form"),
  monitorDir: document.querySelector("#monitor-dir"),
  destinationDir: document.querySelector("#destination-dir"),
  stableSeconds: document.querySelector("#stable-seconds"),
  scanInterval: document.querySelector("#scan-interval"),
  tempExtensions: document.querySelector("#temp-extensions"),
  recursive: document.querySelector("#recursive"),
  saveButton: document.querySelector("#save-button"),
  toast: document.querySelector("#toast"),
};

let formReady = false;
let formDirty = false;
let toastTimer;

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 1) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const power = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / (1024 ** power)).toFixed(power ? 1 : 0)} ${units[power]}`;
}

function formatTime(value) {
  if (!value) return "尚未扫描";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  }).format(date);
}

function emptyState(icon, text) {
  const wrapper = document.createElement("div");
  wrapper.className = "empty-state";
  const symbol = document.createElement("span");
  symbol.className = "empty-icon";
  symbol.textContent = icon;
  const message = document.createElement("p");
  message.textContent = text;
  wrapper.append(symbol, message);
  return wrapper;
}

function fileInfo(name, path, size) {
  const main = document.createElement("div");
  main.className = "file-main";
  const title = document.createElement("p");
  title.className = "file-name";
  title.textContent = name;
  title.title = name;
  const meta = document.createElement("div");
  meta.className = "file-meta";
  const sizeNode = document.createElement("span");
  sizeNode.textContent = formatBytes(size);
  const pathNode = document.createElement("span");
  pathNode.className = "file-path";
  pathNode.textContent = path;
  pathNode.title = path;
  meta.append(sizeNode, pathNode);
  main.append(title, meta);
  return main;
}

function renderActive(files) {
  if (!files.length) {
    elements.activeList.replaceChildren(emptyState("✓", "当前没有正在下载的任务"));
    return;
  }
  const fragment = document.createDocumentFragment();
  files.forEach((file) => {
    const row = document.createElement("div");
    row.className = "file-row";
    const badge = document.createElement("span");
    badge.className = `status-badge${file.error ? " is-error" : ""}`;
    badge.textContent = file.remaining_seconds == null
      ? file.status
      : `${file.status} · ${file.remaining_seconds} 秒`;
    if (file.error) badge.title = file.error;
    row.append(fileInfo(file.name, file.path, file.size), badge);
    fragment.append(row);
  });
  elements.activeList.replaceChildren(fragment);
}

function renderHistory(files) {
  if (!files.length) {
    elements.historyList.replaceChildren(emptyState("✓", "暂无移动记录"));
    return;
  }
  const fragment = document.createDocumentFragment();
  files.forEach((file) => {
    const row = document.createElement("div");
    row.className = "history-row";
    const time = document.createElement("span");
    time.className = "history-time";
    time.textContent = formatTime(file.moved_at);
    row.append(fileInfo(file.file_name, file.destination_path, file.size), time);
    fragment.append(row);
  });
  elements.historyList.replaceChildren(fragment);
}

function fillForm(config) {
  if (formReady && formDirty) return;
  elements.monitorDir.value = config.monitor_dir;
  elements.destinationDir.value = config.destination_dir;
  elements.stableSeconds.value = config.stable_seconds;
  elements.scanInterval.value = config.scan_interval;
  elements.tempExtensions.value = config.temp_extensions.join(", ");
  elements.recursive.checked = config.recursive;
  formReady = true;
}

function render(snapshot) {
  elements.activeCount.textContent = snapshot.active_count;
  elements.movedCount.textContent = snapshot.moved_count;
  elements.movedBytes.textContent = `累计 ${formatBytes(snapshot.moved_bytes)}`;
  elements.lastScan.textContent = `上次扫描 ${formatTime(snapshot.last_scan_at)}`;
  elements.warning.hidden = !snapshot.last_error;
  elements.warning.textContent = snapshot.last_error || "";
  renderActive(snapshot.current_files || []);
  renderHistory(snapshot.recent_moves || []);
  fillForm(snapshot.config);
}

function setConnection(state, text) {
  elements.connection.className = `connection is-${state}`;
  elements.connection.querySelector("span:last-child").textContent = text;
}

function showToast(message, error = false) {
  clearTimeout(toastTimer);
  elements.toast.textContent = message;
  elements.toast.className = `toast show${error ? " error" : ""}`;
  toastTimer = setTimeout(() => { elements.toast.className = "toast"; }, 3200);
}

function connectEvents() {
  const events = new EventSource("/api/events");
  events.onopen = () => setConnection("online", "实时连接正常");
  events.onmessage = (event) => {
    try { render(JSON.parse(event.data)); } catch (error) { console.error(error); }
  };
  events.onerror = () => setConnection("offline", "连接中断，正在重试");
}

elements.form.addEventListener("input", () => { formDirty = true; });
elements.form.addEventListener("change", () => { formDirty = true; });
elements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.saveButton.disabled = true;
  elements.saveButton.textContent = "正在保存…";
  const extensions = elements.tempExtensions.value.split(",").map((value) => value.trim()).filter(Boolean);
  const payload = {
    monitor_dir: elements.monitorDir.value.trim(),
    destination_dir: elements.destinationDir.value.trim(),
    stable_seconds: Number(elements.stableSeconds.value),
    scan_interval: Number(elements.scanInterval.value),
    temp_extensions: extensions,
    recursive: elements.recursive.checked,
  };
  try {
    const response = await fetch("/api/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "保存失败");
    formDirty = false;
    fillForm(result.config);
    showToast("设置已保存，监控服务已立即应用");
  } catch (error) {
    showToast(error.message || "保存失败", true);
  } finally {
    elements.saveButton.disabled = false;
    elements.saveButton.textContent = "保存并立即应用";
  }
});

fetch("/api/status").then((response) => response.json()).then(render).catch(() => {});
connectEvents();

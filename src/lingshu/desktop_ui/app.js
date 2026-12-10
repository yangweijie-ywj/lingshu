(() => {
  const state = {
    token: "",
    threadId: null,
    lastEventId: 0,
    polling: false,
    status: null,
    connection: null,
    pendingApprovalId: null,
    pendingApprovalReason: "",
    listTimer: null,
    threadStatus: "",
    diffFiles: [],
    selectedDiffPath: null,
  };

  const el = {
    topMeta: document.getElementById("top-meta"),
    workdirInput: document.getElementById("workdir-input"),
    workdirLabel: document.getElementById("workdir-label"),
    threadList: document.getElementById("thread-list"),
    threadTitle: document.getElementById("thread-title"),
    threadStatus: document.getElementById("thread-status"),
    chatLog: document.getElementById("chat-log"),
    reviewLog: document.getElementById("review-log"),
    chatInput: document.getElementById("chat-input"),
    btnSend: document.getElementById("btn-send"),
    chatForm: document.getElementById("chat-form"),
    btnNew: document.getElementById("btn-new-thread"),
    btnWorkdir: document.getElementById("btn-workdir"),
    btnConnection: document.getElementById("btn-connection"),
    btnInterrupt: document.getElementById("btn-interrupt"),
    btnRefreshDiff: document.getElementById("btn-refresh-diff"),
    diffFileList: document.getElementById("diff-file-list"),
    diffEmpty: document.getElementById("diff-empty"),
    diffError: document.getElementById("diff-error"),
    diffView: document.getElementById("diff-view"),
    diffViewPath: document.getElementById("diff-view-path"),
    diffViewBody: document.getElementById("diff-view-body"),
    btnDiffClose: document.getElementById("btn-diff-close"),
    connectionDialog: document.getElementById("connection-dialog"),
    approvalDialog: document.getElementById("approval-dialog"),
    approvalReason: document.getElementById("approval-reason"),
    btnApprove: document.getElementById("btn-approve"),
    btnReject: document.getElementById("btn-reject"),
    approvalBanner: document.getElementById("approval-banner"),
    btnReopenApproval: document.getElementById("btn-reopen-approval"),
    truncateBanner: document.getElementById("truncate-banner"),
    qrcode: document.getElementById("qrcode"),
    connHost: document.getElementById("conn-host"),
    connPort: document.getElementById("conn-port"),
    connInvite: document.getElementById("conn-invite"),
    connUri: document.getElementById("conn-uri"),
    connHint: document.getElementById("conn-hint"),
  };

  const KIND_LABEL = {
    user: "用户",
    assistant: "助手",
    delta: "输出",
    tool: "工具调用",
    tool_result: "工具结果",
    approval: "待批准",
    approval_resolved: "审批结果",
    done: "完成",
    error: "错误",
    interrupted: "已中断",
    notice: "提示",
  };

  const STATUS_LABEL = {
    untracked: "新文件",
    added: "新增",
    modified: "修改",
    deleted: "删除",
    renamed: "重命名",
  };

  async function api(path, options = {}) {
    const headers = Object.assign(
      { "Content-Type": "application/json" },
      options.headers || {}
    );
    if (state.token) headers["X-Lingshu-Token"] = state.token;
    const res = await fetch(path, { ...options, headers, credentials: "same-origin" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `请求失败 (${res.status})`);
    }
    return data;
  }

  function statusLabel(status) {
    return (
      {
        idle: "空闲",
        running: "运行中",
        waiting_approval: "待批准",
        error: "错误",
      }[status] || status || ""
    );
  }

  function payloadText(payload) {
    if (!payload || typeof payload !== "object") return String(payload || "");
    if (payload.text != null) return String(payload.text);
    if (payload.message != null) return String(payload.message);
    if (payload.reason != null) return String(payload.reason);
    if (payload.name != null) {
      const body = payload.preview || payload.output || "";
      return `${payload.name}: ${body}`;
    }
    if (payload.allowed != null) return payload.allowed ? "已批准" : "已拒绝";
    return JSON.stringify(payload, null, 2);
  }

  function appendEvent(target, event) {
    const node = document.createElement("div");
    node.className = `event ${event.kind || ""}`;
    const kind = document.createElement("div");
    kind.className = "kind";
    kind.textContent = KIND_LABEL[event.kind] || event.kind;
    const body = document.createElement("pre");
    body.textContent = payloadText(event.payload);
    node.appendChild(kind);
    node.appendChild(body);
    target.appendChild(node);
    target.scrollTop = target.scrollHeight;
  }

  function renderThreads(threads) {
    el.threadList.innerHTML = "";
    if (!threads.length) {
      const empty = document.createElement("li");
      empty.innerHTML = '<div class="title">暂无会话</div><div class="meta">点击「新建」开始</div>';
      el.threadList.appendChild(empty);
      return;
    }
    for (const t of threads) {
      const li = document.createElement("li");
      if (t.id === state.threadId) li.classList.add("active");
      li.innerHTML = `<div class="title"></div><div class="meta"></div>`;
      li.querySelector(".title").textContent = t.title || "会话";
      li.querySelector(".meta").textContent = statusLabel(t.status);
      li.addEventListener("click", () => selectThread(t.id));
      el.threadList.appendChild(li);
    }
  }

  function setComposerEnabled(on) {
    el.chatInput.disabled = !on;
    el.btnSend.disabled = !on;
  }

  function setThreadStatus(status) {
    state.threadStatus = status || "";
    el.threadStatus.textContent = statusLabel(status);
    el.threadStatus.className = `badge ${status || ""}`;
    const busy = status === "running" || status === "waiting_approval";
    if (el.btnInterrupt) {
      el.btnInterrupt.hidden = !(state.threadId && busy);
    }
    // 运行中仍可输入草稿，但发送会由服务端拒绝；中断后立即可发
    setComposerEnabled(Boolean(state.threadId));
  }

  function updateApprovalBanner() {
    if (!el.approvalBanner) return;
    if (state.pendingApprovalId) {
      el.approvalBanner.hidden = false;
      el.approvalBanner.querySelector(".text").textContent = "有 1 条待审批";
    } else {
      el.approvalBanner.hidden = true;
    }
  }

  function showTruncationNotice(beforeId) {
    if (el.truncateBanner) {
      el.truncateBanner.hidden = false;
      el.truncateBanner.textContent = `较早的事件已截断（截断点 id=${beforeId}），界面只显示较新记录。`;
    }
    appendEvent(el.chatLog, {
      kind: "notice",
      payload: { message: `较早的事件已截断（截断点 id=${beforeId}）` },
    });
  }

  function renderDiffLines(text) {
    el.diffViewBody.innerHTML = "";
    const lines = String(text || "").split("\n");
    for (const line of lines) {
      const span = document.createElement("div");
      if (line.startsWith("+") && !line.startsWith("+++")) span.className = "diff-line-add";
      else if (line.startsWith("-") && !line.startsWith("---")) span.className = "diff-line-del";
      else if (line.startsWith("@@")) span.className = "diff-line-hunk";
      span.textContent = line || " ";
      el.diffViewBody.appendChild(span);
    }
  }

  function showDiffFile(path) {
    const file = state.diffFiles.find((f) => f.path === path);
    state.selectedDiffPath = path;
    for (const li of el.diffFileList.querySelectorAll("li")) {
      li.classList.toggle("active", li.dataset.path === path);
    }
    if (!file) {
      el.diffView.hidden = true;
      return;
    }
    el.diffView.hidden = false;
    el.diffViewPath.textContent = file.path;
    renderDiffLines(file.diff || "（无 diff 内容）");
  }

  function renderDiffList(payload) {
    const files = payload.files || [];
    state.diffFiles = files;
    el.diffFileList.innerHTML = "";
    if (payload.error) {
      el.diffError.hidden = false;
      el.diffError.textContent = payload.error;
    } else {
      el.diffError.hidden = true;
      el.diffError.textContent = "";
    }
    el.diffEmpty.hidden = files.length > 0;
    if (!files.length) {
      el.diffView.hidden = true;
      state.selectedDiffPath = null;
      return;
    }
    for (const file of files) {
      const li = document.createElement("li");
      li.dataset.path = file.path;
      if (file.path === state.selectedDiffPath) li.classList.add("active");
      const path = document.createElement("span");
      path.className = "path";
      path.textContent = file.path;
      const tag = document.createElement("span");
      tag.className = `tag ${file.status || ""}`;
      tag.textContent = STATUS_LABEL[file.status] || file.status || "改动";
      li.appendChild(path);
      li.appendChild(tag);
      li.addEventListener("click", () => showDiffFile(file.path));
      el.diffFileList.appendChild(li);
    }
    if (state.selectedDiffPath && files.some((f) => f.path === state.selectedDiffPath)) {
      showDiffFile(state.selectedDiffPath);
    } else {
      el.diffView.hidden = true;
      state.selectedDiffPath = null;
    }
  }

  async function refreshDiff() {
    try {
      const data = await api("/v1/workspace/diff");
      renderDiffList(data);
    } catch (err) {
      el.diffError.hidden = false;
      el.diffError.textContent = err.message || "加载改动失败";
    }
  }

  async function bootstrap() {
    const boot = await api("/v1/desktop/bootstrap");
    state.token = boot.token;
    await refreshStatus();
    await refreshThreads();
    await refreshConnection();
    await refreshDiff();
    if (!state.listTimer) {
      state.listTimer = setInterval(() => {
        refreshThreads().catch(() => {});
      }, 3000);
    }
  }

  async function refreshStatus() {
    state.status = await api("/v1/status");
    const s = state.status;
    const mockTag = s.mock ? "（mock）" : "";
    el.topMeta.textContent = `模型 ${s.model}${mockTag} · 密钥 ${s.has_api_key ? "已配置" : "未配置"} · 手机 ${s.device_count} 台`;
    el.workdirInput.value = s.workdir || "";
    el.workdirLabel.textContent = `工作目录 · ${s.workdir || ""}`;
  }

  async function refreshThreads() {
    const data = await api("/v1/threads");
    renderThreads(data.threads || []);
    if (state.threadId) {
      const current = (data.threads || []).find((t) => t.id === state.threadId);
      if (current) setThreadStatus(current.status);
    }
  }

  async function refreshConnection() {
    state.connection = await api("/v1/connection");
    const c = state.connection;
    el.connHost.textContent = c.host;
    el.connPort.textContent = String(c.port);
    el.connInvite.textContent = c.invite;
    el.connUri.textContent = c.pair_uri;
    el.connHint.textContent = c.hint || "";
    el.qrcode.innerHTML = "";
    if (window.QRCode) {
      // eslint-disable-next-line no-new
      new QRCode(el.qrcode, {
        text: c.pair_uri,
        width: 164,
        height: 164,
        correctLevel: QRCode.CorrectLevel.M,
      });
    } else {
      el.qrcode.textContent = c.invite;
    }
  }

  async function selectThread(id) {
    state.threadId = id;
    state.lastEventId = 0;
    state.polling = false;
    state.pendingApprovalId = null;
    state.pendingApprovalReason = "";
    updateApprovalBanner();
    el.chatLog.innerHTML = "";
    el.reviewLog.innerHTML = "";
    if (el.truncateBanner) el.truncateBanner.hidden = true;
    await refreshThreads();
    const detail = await api(`/v1/threads/${id}`);
    el.threadTitle.textContent = detail.title || "会话";
    setThreadStatus(detail.status);
    if (detail.truncated) {
      showTruncationNotice(detail.truncated_before_id || 0);
    }
    for (const event of detail.events || []) {
      handleEvent(event, { initial: true });
      state.lastEventId = Math.max(state.lastEventId, event.id || 0);
    }
    for (const approval of detail.approvals || []) {
      showApproval(approval.id, approval.reason);
    }
    await refreshDiff();
    startPolling();
  }

  function handleEvent(event, { initial = false } = {}) {
    const kind = event.kind;
    if (kind === "tool" || kind === "tool_result" || kind === "approval" || kind === "approval_resolved") {
      appendEvent(el.reviewLog, event);
    }
    if (kind !== "delta") {
      appendEvent(el.chatLog, event);
    } else if (!initial) {
      appendEvent(el.chatLog, event);
    }
    if (kind === "approval" && event.payload && event.payload.id) {
      showApproval(event.payload.id, event.payload.reason || "");
    }
    if (kind === "approval_resolved") {
      state.pendingApprovalId = null;
      state.pendingApprovalReason = "";
      updateApprovalBanner();
      if (el.approvalDialog.open) el.approvalDialog.close();
    }
    if (kind === "tool_result" || kind === "done" || kind === "interrupted") {
      refreshDiff().catch(() => {});
    }
    if (kind === "done" || kind === "error" || kind === "interrupted" || kind === "approval_resolved") {
      refreshThreads().catch(() => {});
      if (state.threadId) {
        api(`/v1/threads/${state.threadId}`)
          .then((detail) => {
            setThreadStatus(detail.status);
          })
          .catch(() => {});
      }
    }
  }

  function showApproval(id, reason) {
    state.pendingApprovalId = id;
    state.pendingApprovalReason = reason || "危险命令需要确认";
    el.approvalReason.textContent = state.pendingApprovalReason;
    updateApprovalBanner();
    if (!el.approvalDialog.open) el.approvalDialog.showModal();
  }

  async function startPolling() {
    if (state.polling || !state.threadId) return;
    state.polling = true;
    const tid = state.threadId;
    while (state.polling && state.threadId === tid) {
      try {
        const data = await api(`/v1/threads/${tid}/events?after=${state.lastEventId}`);
        if (data.truncated) {
          showTruncationNotice(data.truncated_before_id || 0);
        }
        for (const event of data.events || []) {
          handleEvent(event);
          state.lastEventId = Math.max(state.lastEventId, event.id || 0);
        }
      } catch (err) {
        await sleep(1500);
      }
    }
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  el.btnNew.addEventListener("click", async () => {
    try {
      const thread = await api("/v1/threads", {
        method: "POST",
        body: JSON.stringify({ title: "新会话" }),
      });
      await refreshThreads();
      await selectThread(thread.id);
    } catch (err) {
      alert(err.message);
    }
  });

  el.chatForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = el.chatInput.value.trim();
    if (!text || !state.threadId) return;
    el.chatInput.value = "";
    try {
      await api(`/v1/threads/${state.threadId}/messages`, {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      setThreadStatus("running");
      startPolling();
    } catch (err) {
      alert(err.message);
    }
  });

  el.btnInterrupt.addEventListener("click", async () => {
    if (!state.threadId) return;
    try {
      await api(`/v1/threads/${state.threadId}/interrupt`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setThreadStatus("running"); // 等待 interrupted 事件后刷新为空闲
      startPolling();
    } catch (err) {
      alert(err.message);
    }
  });

  el.btnRefreshDiff.addEventListener("click", () => {
    refreshDiff().catch((err) => alert(err.message));
  });

  el.btnDiffClose.addEventListener("click", () => {
    el.diffView.hidden = true;
    state.selectedDiffPath = null;
    for (const li of el.diffFileList.querySelectorAll("li")) {
      li.classList.remove("active");
    }
  });

  el.btnWorkdir.addEventListener("click", async () => {
    const workdir = el.workdirInput.value.trim();
    if (!workdir) return;
    try {
      await api("/v1/settings", {
        method: "PATCH",
        body: JSON.stringify({ workdir }),
      });
      await refreshStatus();
      await refreshDiff();
      alert("已切换工作目录。已有会话会保留上下文，新任务使用该目录。");
    } catch (err) {
      alert(err.message);
    }
  });

  el.btnConnection.addEventListener("click", async () => {
    try {
      await refreshConnection();
      el.connectionDialog.showModal();
    } catch (err) {
      alert(err.message);
    }
  });

  async function resolveApproval(allow) {
    if (!state.pendingApprovalId) return;
    const id = state.pendingApprovalId;
    state.pendingApprovalId = null;
    state.pendingApprovalReason = "";
    updateApprovalBanner();
    el.approvalDialog.close();
    try {
      await api(`/v1/approvals/${id}`, {
        method: "POST",
        body: JSON.stringify({ allow }),
      });
    } catch (err) {
      alert(err.message);
    }
  }

  el.btnApprove.addEventListener("click", () => resolveApproval(true));
  el.btnReject.addEventListener("click", () => resolveApproval(false));

  el.approvalDialog.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    el.approvalDialog.close();
    updateApprovalBanner();
  });

  if (el.btnReopenApproval) {
    el.btnReopenApproval.addEventListener("click", () => {
      if (state.pendingApprovalId) {
        el.approvalReason.textContent = state.pendingApprovalReason || "危险命令需要确认";
        if (!el.approvalDialog.open) el.approvalDialog.showModal();
      }
    });
  }

  bootstrap().catch((err) => {
    el.topMeta.textContent = `启动失败：${err.message}`;
  });
})();

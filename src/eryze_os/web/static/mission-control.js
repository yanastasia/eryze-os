const state = {
  snapshot: null,
};

function setStatus(message, kind = "neutral") {
  const banner = document.getElementById("status-banner");
  banner.textContent = message;
  banner.dataset.state = kind;
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
    },
    ...options,
  });
  const payload = await response.json();
  if (!response.ok) {
    const detail = payload.detail || payload.text || "Request failed.";
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return payload;
}

function formatDate(value) {
  if (!value) {
    return "—";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString();
}

function createStatCard(label, value, hint) {
  const card = document.createElement("article");
  card.className = "stat-card";
  const labelNode = document.createElement("div");
  labelNode.className = "stat-label";
  labelNode.textContent = label;
  const valueNode = document.createElement("div");
  valueNode.className = "stat-value";
  valueNode.textContent = String(value);
  const hintNode = document.createElement("div");
  hintNode.className = "meta";
  hintNode.textContent = hint;
  card.append(labelNode, valueNode, hintNode);
  return card;
}

function createPill(text, variant = "neutral") {
  const span = document.createElement("span");
  span.className = `pill ${variant}`;
  span.textContent = text;
  return span;
}

function renderStats(snapshot) {
  const root = document.getElementById("stats-grid");
  root.replaceChildren(
    createStatCard("Active Runs", snapshot.stats.active_runs, "Live runtime work"),
    createStatCard("Pending Approvals", snapshot.stats.pending_approvals, "Waiting on operator"),
    createStatCard("Ready Tasks", snapshot.stats.ready_tasks, "Queue that can run now"),
    createStatCard("Blocked Tasks", snapshot.stats.blocked_tasks, "Needs unblock or review"),
    createStatCard(
      "Projects Awaiting Feedback",
      snapshot.stats.awaiting_feedback_projects,
      "Customer follow-up pending",
    ),
  );
}

function renderProjects(snapshot) {
  const root = document.getElementById("projects-list");
  root.replaceChildren();
  document.getElementById("projects-link").href = snapshot.links.projects_database || "#";
  snapshot.projects.forEach((project) => {
    const article = document.createElement("article");
    article.className = "stack-item";
    const header = document.createElement("header");
    const title = document.createElement("h3");
    const link = document.createElement("a");
    link.href = project.page_url;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = project.name;
    title.append(link);
    const meta = document.createElement("div");
    meta.className = "inline-actions";
    meta.append(
      createPill(project.stage || "No stage", "neutral"),
      createPill(project.status || "No status", project.status === "In progress" ? "warn" : "neutral"),
    );
    if (project.awaiting_feedback) {
      meta.append(createPill("Awaiting feedback", "danger"));
    }
    header.append(title, meta);
    const objective = document.createElement("p");
    objective.className = "meta";
    objective.textContent = project.objective || "No objective yet.";
    article.append(header, objective);
    root.append(article);
  });
}

function populateProjectFilters(snapshot) {
  const selects = [
    document.getElementById("task-filter-project"),
    document.getElementById("intake-project"),
  ];
  const options = snapshot.projects.map((project) => project.name);
  selects.forEach((select) => {
    const current = select.value;
    const isFilter = select.id === "task-filter-project";
    select.replaceChildren();
    if (isFilter) {
      const allOption = document.createElement("option");
      allOption.value = "all";
      allOption.textContent = "All projects";
      select.append(allOption);
    }
    options.forEach((name) => {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      select.append(option);
    });
    if (current && Array.from(select.options).some((option) => option.value === current)) {
      select.value = current;
    }
  });
}

function filteredTasks(snapshot) {
  const projectFilter = document.getElementById("task-filter-project").value;
  const statusFilter = document.getElementById("task-filter-status").value;
  const readyFilter = document.getElementById("task-filter-ready").value;
  return snapshot.tasks.filter((task) => {
    if (projectFilter !== "all" && task.project_name !== projectFilter) {
      return false;
    }
    if (statusFilter !== "all" && task.status !== statusFilter) {
      return false;
    }
    if (readyFilter === "true" && !task.ready_for_run) {
      return false;
    }
    if (readyFilter === "false" && task.ready_for_run) {
      return false;
    }
    return true;
  });
}

function renderTasks(snapshot) {
  const root = document.getElementById("tasks-table");
  document.getElementById("tasks-link").href = snapshot.links.tasks_database || "#";
  const table = document.createElement("table");
  const head = document.createElement("thead");
  head.innerHTML = `
    <tr>
      <th>Task</th>
      <th>Project</th>
      <th>Status</th>
      <th>Stage</th>
      <th>Ready</th>
      <th>Owner</th>
      <th>Next Review</th>
    </tr>
  `;
  table.append(head);
  const body = document.createElement("tbody");
  filteredTasks(snapshot).forEach((task) => {
    const row = document.createElement("tr");
    const titleCell = document.createElement("td");
    const link = document.createElement("a");
    link.href = task.page_url;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = task.title;
    titleCell.append(link);
    if (task.blocked) {
      titleCell.append(document.createElement("br"));
      titleCell.append(createPill("Blocked", "danger"));
    }
    const projectCell = document.createElement("td");
    projectCell.textContent = task.project_name || "—";
    const statusCell = document.createElement("td");
    statusCell.textContent = task.status || "—";
    const stageCell = document.createElement("td");
    stageCell.textContent = task.stage || "—";
    const readyCell = document.createElement("td");
    readyCell.textContent = task.ready_for_run ? "Ready" : "Parked";
    const ownerCell = document.createElement("td");
    ownerCell.textContent = task.owner || "—";
    const reviewCell = document.createElement("td");
    reviewCell.textContent = task.next_review || "—";
    row.append(titleCell, projectCell, statusCell, stageCell, readyCell, ownerCell, reviewCell);
    body.append(row);
  });
  if (!body.children.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.textContent = "No tasks match the current filters.";
    row.append(cell);
    body.append(row);
  }
  table.append(body);
  root.replaceChildren(table);
}

function renderRuns(snapshot) {
  const root = document.getElementById("runs-list");
  root.replaceChildren();
  snapshot.runs.forEach((run) => {
    const article = document.createElement("article");
    article.className = "stack-item";
    const header = document.createElement("header");
    const title = document.createElement("h3");
    title.textContent = run.task_title;
    const meta = document.createElement("div");
    meta.className = "inline-actions";
    meta.append(
      createPill(run.state, run.state === "failed" ? "danger" : run.state === "completed" ? "neutral" : "warn"),
      createPill(run.agent, "neutral"),
    );
    header.append(title, meta);
    const body = document.createElement("p");
    body.className = "meta";
    body.textContent = `${run.summary} • Started ${formatDate(run.started_at)}`;
    article.append(header, body);
    root.append(article);
  });
}

function renderEvents(snapshot) {
  const root = document.getElementById("events-list");
  root.replaceChildren();
  snapshot.recent_events.forEach((event) => {
    const article = document.createElement("article");
    article.className = "stack-item";
    const header = document.createElement("header");
    const title = document.createElement("h3");
    title.textContent = event.task_title;
    const stamp = document.createElement("span");
    stamp.className = "meta";
    stamp.textContent = formatDate(event.created_at);
    header.append(title, stamp);
    const body = document.createElement("p");
    body.className = "meta";
    body.textContent = `${event.agent} • ${event.summary}`;
    article.append(header, body);
    root.append(article);
  });
}

function renderApprovals(snapshot) {
  const root = document.getElementById("approvals-list");
  root.replaceChildren();
  snapshot.approvals.forEach((approval) => {
    const article = document.createElement("article");
    article.className = "stack-item";
    const header = document.createElement("header");
    const title = document.createElement("h3");
    title.textContent = approval.approval_id;
    const status = createPill(
      approval.status,
      approval.status === "pending" ? "warn" : approval.status === "rejected" ? "danger" : "neutral",
    );
    header.append(title, status);
    const meta = document.createElement("p");
    meta.className = "meta";
    meta.textContent = `${approval.action_type} • ${approval.target_workspace}`;
    article.append(header, meta);
    if (approval.status === "pending") {
      const actions = document.createElement("div");
      actions.className = "inline-actions";
      const approve = document.createElement("button");
      approve.type = "button";
      approve.className = "button button-primary";
      approve.textContent = "Approve";
      approve.addEventListener("click", async () => {
        await postAction(`/approvals/${approval.approval_id}/resume`, {});
      });
      const reject = document.createElement("button");
      reject.type = "button";
      reject.className = "button button-danger";
      reject.textContent = "Reject";
      reject.addEventListener("click", async () => {
        const reason = window.prompt("Reason for rejection", "Rejected from Mission Control UI");
        if (reason === null) {
          return;
        }
        await postAction(`/approvals/${approval.approval_id}/reject`, { reason });
      });
      actions.append(approve, reject);
      article.append(actions);
    }
    root.append(article);
  });
  if (!snapshot.approvals.length) {
    root.textContent = "No approvals recorded yet.";
  }
}

function renderDailySummary(snapshot) {
  const root = document.getElementById("daily-summary");
  root.textContent = snapshot.daily_summary.summary_markdown;
}

function renderExternalProjects(snapshot) {
  const root = document.getElementById("external-projects");
  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>Project</th>
        <th>Priority</th>
        <th>Stage</th>
        <th>Feedback</th>
        <th>Primary Blocker</th>
        <th>Next Action</th>
      </tr>
    </thead>
  `;
  const body = document.createElement("tbody");
  snapshot.external_projects.forEach((project) => {
    const row = document.createElement("tr");
    [
      project.name,
      project.priority,
      project.stage,
      project.awaiting_feedback ? "Yes" : "No",
      project.blocker,
      project.next_action,
    ].forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = value || "—";
      row.append(cell);
    });
    body.append(row);
  });
  table.append(body);
  root.replaceChildren(table);
}

function renderSnapshot(snapshot) {
  state.snapshot = snapshot;
  renderStats(snapshot);
  populateProjectFilters(snapshot);
  renderProjects(snapshot);
  renderTasks(snapshot);
  renderRuns(snapshot);
  renderEvents(snapshot);
  renderApprovals(snapshot);
  renderDailySummary(snapshot);
  renderExternalProjects(snapshot);
  setStatus(`Dashboard refreshed at ${formatDate(snapshot.generated_at)}.`, "success");
}

async function refreshSnapshot() {
  setStatus("Refreshing Mission Control...", "loading");
  const payload = await fetchJson("/api/mission-control/snapshot");
  renderSnapshot(payload.result);
}

async function postAction(url, body) {
  setStatus("Working...", "loading");
  try {
    await fetchJson(url, {
      method: "POST",
      body: JSON.stringify(body),
    });
    await refreshSnapshot();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

function wireFilters() {
  ["task-filter-project", "task-filter-status", "task-filter-ready"].forEach((id) => {
    document.getElementById(id).addEventListener("change", () => {
      if (state.snapshot) {
        renderTasks(state.snapshot);
      }
    });
  });
}

function wireActions() {
  document.querySelectorAll("[data-action]").forEach((button) => {
    button.addEventListener("click", async () => {
      const action = button.dataset.action;
      if (action === "refresh") {
        await refreshSnapshot();
        return;
      }
      if (action === "poll") {
        await postAction("/poll/once", {});
        return;
      }
      if (action === "sync-external") {
        await postAction("/sync/external-projects", {});
        return;
      }
      if (action === "sync-hq") {
        await postAction("/sync/hq/root", {});
        return;
      }
      if (action === "daily-summary") {
        await postAction("/reports/daily-summary", { post_to_slack: false });
        return;
      }
    });
  });
}

function wireIntakeForm() {
  const form = document.getElementById("intake-form");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const resultNode = document.getElementById("intake-result");
    resultNode.textContent = "Creating task...";
    const payload = {
      project: document.getElementById("intake-project").value,
      kind: document.getElementById("intake-kind").value,
      title: document.getElementById("intake-title").value || null,
      notes: document.getElementById("intake-notes").value,
      ready_for_run: document.getElementById("intake-ready").checked,
    };
    try {
      const response = await fetchJson("/tasks/intake", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const task = response.result;
      resultNode.innerHTML = `<a href="${task.task_page_url}" target="_blank" rel="noreferrer">${task.title}</a> created for ${task.project_name}.`;
      form.reset();
      await refreshSnapshot();
    } catch (error) {
      resultNode.textContent = error.message;
      setStatus(error.message, "error");
    }
  });
}

async function init() {
  wireFilters();
  wireActions();
  wireIntakeForm();
  try {
    await refreshSnapshot();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

window.addEventListener("DOMContentLoaded", init);

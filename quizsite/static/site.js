"use strict";

const get = (id) => document.getElementById(id);
const page = document.body.dataset.page;
const record = document.body.dataset.record;
const csrf = document.querySelector('meta[name="csrf-token"]').content;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function link(text, href, className) {
  const node = element("a", text, className);
  node.href = href;
  return node;
}

function notice(text, error = false) {
  const node = get("notice");
  if (!node) return;
  node.textContent = text;
  node.classList.toggle("error", error);
}

async function api(path, method = "GET", payload) {
  const headers = { Accept: "application/json", "X-CSRF-Token": csrf };
  const isForm = payload instanceof FormData;
  if (payload !== undefined && !isForm) headers["Content-Type"] = "application/json";
  const response = await fetch("/api" + path, {
    method, headers, body: isForm || payload === undefined ? payload : JSON.stringify(payload),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "The request failed. Please try again.");
  return data;
}

async function action(button, message, work) {
  button.disabled = true;
  notice(message);
  try {
    await work();
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
}

function handleForm(id, message, work) {
  const form = get(id);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    action(form.querySelector('button[type="submit"]'), message, () => work(new FormData(form)));
  });
}

function showMetrics(stats) {
  const metrics = [
    ["Quizzes attempted", stats.quizzes],
    ["Average score", stats.average === null ? "—" : stats.average + "%"],
    ["Highest score", stats.highest === null ? "—" : stats.highest + "%"],
    ["Questions answered", stats.answered],
  ];
  get("metrics").replaceChildren(...metrics.map(([label, value]) => {
    const card = element("article", undefined, "panel");
    card.append(element("span", value, "metric-value"), element("span", label));
    return card;
  }));
}

function table(labels, rows, empty) {
  if (!rows.length) return element("p", empty);
  const container = element("div", undefined, "table-wrap");
  const output = element("table");
  const head = element("thead");
  const heading = element("tr");
  for (const label of labels) {
    const cell = element("th", label);
    cell.scope = "col";
    heading.append(cell);
  }
  head.append(heading);
  const body = element("tbody");
  for (const row of rows) {
    const tr = element("tr");
    for (const value of row) {
      const td = element("td");
      if (value instanceof Node) td.append(value);
      else td.textContent = value;
      tr.append(td);
    }
    body.append(tr);
  }
  output.append(head, body);
  container.append(output);
  return container;
}

const shortDate = (date) => new Date(date).toLocaleDateString();

function historyTable(items) {
  return table(["Topic", "Difficulty", "Date", "Score", "Result"], items.map((item) => [
    item.topic, item.difficulty, shortDate(item.completed_at), item.percentage + "%",
    link("View result", "/results/" + item.id),
  ]), "Completed quizzes will appear here.");
}

function recommendationText(item) {
  const box = element("div");
  if (item.topic) box.append(element("h3", item.topic));
  box.append(element("p", item.action));
  box.append(element("p", "Suggested difficulty · " + item.difficulty.level));
  box.append(element("p", item.difficulty.method, "caption"));
  return box;
}

function renderChart(series) {
  const target = get("progress");
  if (!series.length) {
    target.append(element("p", "Complete a quiz to see your learning progress."));
    return;
  }
  const chartBox = element("div", undefined, "chart-area");
  const canvas = element("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "Quiz percentage by attempt date. A data table follows.");
  chartBox.append(canvas);
  if (window.Chart) {
    target.append(chartBox);
    new window.Chart(canvas, {
      type: "line", data: {
        labels: series.map((point) => shortDate(point.date)),
        datasets: [{ label: "Score (%)", data: series.map((point) => point.score),
          borderColor: "#17644f", backgroundColor: "#d4efce", tension: 0.2 }],
      },
      options: { maintainAspectRatio: false, animation: false, scales: { y: { min: 0, max: 100 } } },
    });
  }
  const details = element("details");
  details.append(element("summary", "View score data"), table(["Date", "Score"],
    series.map((point) => [shortDate(point.date), point.score + "%"]), ""));
  target.append(details);
}

async function dashboard() {
  const data = await api("/dashboard");
  showMetrics(data.stats);
  renderChart(data.stats.progress);
  get("recommendation").append(recommendationText(data.recommendation));
  const topics = Object.entries(data.stats.topics).sort((a, b) => b[1].accuracy - a[1].accuracy);
  if (topics.length > 1) {
    get("topics").append(element("p", "Highest accuracy · " + topics[0][0] +
      " | Lowest accuracy · " + topics.at(-1)[0]));
  }
  get("topics").append(table(["Topic", "Accuracy", "Answered", "Missed", "Avg. seconds"],
    topics.map(([name, info]) => [name, info.accuracy + "%", info.count, info.mistakes, info.average_seconds]),
    "Topic statistics will appear after your first quiz."));
  const activity = page === "dashboard" ? historyTable(data.recent) :
    table(["Difficulty", "Accuracy", "Answered"], Object.entries(data.stats.difficulty)
      .map(([name, row]) => [name, row.accuracy + "%", row.count]), "No difficulty data yet.");
  get("activity").append(activity);
}

function preview(item) {
  const topic = element("select", undefined, "form-select");
  topic.setAttribute("aria-label", "Select topic for this material");
  topic.append(new Option("Choose a topic or add your own in quiz setup", ""));
  for (const name of item.topics) topic.append(new Option(name, name));
  const start = link("Use this material", "", "button");
  function destination() {
    start.href = "/generate?" + new URLSearchParams({ material: item.id, topic: topic.value });
  }
  topic.addEventListener("change", destination);
  destination();
  const text = element("div", item.pages.filter(Boolean).join("\n\n"), "preview-text");
  text.tabIndex = 0;
  get("preview").replaceChildren(element("hr"), element("h3", item.filename), text, topic, start);
}

async function materials() {
  async function refresh() {
    const items = await api("/materials");
    const list = element("div", undefined, "saved-list");
    for (const item of items) {
      const button = element("button", item.filename, "button secondary");
      button.type = "button";
      button.addEventListener("click", () => action(button, "Opening material…", async () => {
        preview(await api("/materials/" + item.id));
        notice("");
      }));
      list.append(button);
    }
    get("materials-list").replaceChildren(items.length ? list : element("p", "Upload material to get started."));
  }
  handleForm("upload-form", "Extracting text and identifying topics…", async (data) => {
    const item = await api("/materials/upload", "POST", data);
    get("upload-form").reset();
    preview(item);
    await refresh();
    notice("Material saved.");
  });
  await refresh();
}

async function generate() {
  const [items, quizzes] = await Promise.all([api("/materials"), api("/quizzes")]);
  const form = get("generate-form");
  const select = form.elements.material_id;
  get("generated").append(table(["Topic", "Difficulty", "Questions", "Open"],
    quizzes.map((quiz) => [quiz.topic, quiz.difficulty, quiz.count, link("Open quiz", "/attempt/" + quiz.id)]),
    "Your generated quizzes will appear here."));
  if (!items.length) {
    form.querySelector("button").disabled = true;
    get("notice").append(link("Add learning material before generating a quiz.", "/materials"));
    return;
  }
  for (const item of items) select.append(new Option(item.filename, item.id));
  const params = new URLSearchParams(location.search);
  if (items.some((item) => String(item.id) === params.get("material"))) select.value = params.get("material");
  function suggestions() {
    const item = items.find((entry) => String(entry.id) === select.value);
    get("suggestions").replaceChildren(new Option("Whole document", "Whole document"), ...item.topics.map((topic) => new Option(topic, topic)));
  }
  suggestions();
  select.addEventListener("change", suggestions);
  form.elements.topic.value = params.get("topic") || "";
  handleForm("generate-form", "Generating questions. The first run may need to load model weights…", async (data) => {
    const payload = Object.fromEntries(data);
    payload.count = Number(payload.count);
    payload.material_id = Number(payload.material_id);
    const result = await api("/quizzes/generate", "POST", payload);
    const completionNote = result.source_completions
      ? " Includes " + result.source_completions + " fill-in-the-blank questions from the notes."
      : "";
    const coverageNote = result.used_whole_document
      ? " The selected topic did not yield usable questions, so this quiz covers the whole document."
      : "";
    notice(result.count + " of " + result.requested + " questions ready." + coverageNote + completionNote);
    get("notice").append(" ", link("Open quiz", "/attempt/" + result.id));
    get("generated").prepend(element("p"));
    get("generated").firstChild.append(link("Open " + result.topic, "/attempt/" + result.id));
  });
}

async function attempt() {
  const endpoint = "/quizzes/" + record;
  const quiz = await api(endpoint);
  if (quiz.completed) {
    location.replace("/results/" + record);
    return;
  }
  const start = element("button", "Start quiz", "button");
  get("question").append(element("p", quiz.topic + " · " + quiz.count + " questions · " + quiz.difficulty), start);
  start.addEventListener("click", () => action(start, "Starting quiz…", async () => {
    const timing = await api(endpoint + "/start", "POST");
    const answers = Array(quiz.count).fill(null);
    let index = 0;
    function draw(focus = false) {
      get("question-index").textContent = "Question " + (index + 1) + " of " + quiz.count;
      const question = quiz.questions[index];
      const group = element("fieldset");
      const legend = element("legend", question.prompt);
      legend.tabIndex = -1;
      group.append(legend);
      question.options.forEach((option, choice) => {
        const label = element("label", undefined, "choice");
        const input = element("input");
        input.type = "radio";
        input.name = "choice";
        input.checked = answers[index] === choice;
        input.addEventListener("change", () => { answers[index] = choice; });
        label.append(input, document.createTextNode(option));
        group.append(label);
      });
      get("question").replaceChildren(group);
      get("previous").disabled = index === 0;
      get("next").disabled = index === quiz.count - 1;
      if (focus) legend.focus();
    }
    function tick() {
      const seconds = Math.max(0, Math.floor((Date.now() - Date.parse(timing.started_at)) / 1000));
      get("timer").textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    }
    tick();
    setInterval(tick, 1000);
    get("previous").onclick = () => { index--; draw(true); };
    get("next").onclick = () => { index++; draw(true); };
    get("submit-quiz").onclick = () => action(get("submit-quiz"), "Submitting quiz…", async () => {
      const unanswered = answers.indexOf(null);
      if (unanswered !== -1) {
        index = unanswered;
        draw(true);
        throw new Error("Choose one answer for every question.");
      }
      await api(endpoint + "/submit", "POST", { answers });
      location.assign("/results/" + record);
    });
    get("quiz-controls").hidden = false;
    notice("");
    draw(true);
  }));
}

async function results() {
  const data = await api("/quizzes/" + record + "/result");
  const breakdown = [
    ...Object.entries(data.breakdown.topics).map(([topic, row]) => ["Topic", topic, row.accuracy + "%"]),
    ...Object.entries(data.breakdown.difficulty).map(([level, row]) => ["Difficulty", level, row.accuracy + "%"]),
  ];
  get("result-summary").append(element("h2", data.score + " / " + data.count + " · " + data.percentage + "%"),
    element("p", data.topic + " · " + data.difficulty + " · " + data.seconds + " seconds"),
    table(["Breakdown", "Group", "Accuracy"], breakdown, "No answers to report."),
    recommendationText(data.recommendation), link("View quiz history", "/history"));
  for (const row of data.responses) {
    const card = element("article", undefined, "panel");
    card.append(element("h2", row.prompt), element("p", row.is_correct ? "Correct" : "Incorrect"),
      element("p", "Your answer · " + row.options[row.selected]),
      element("p", "Correct answer · " + row.options[row.correct]),
      element("h3", "Explanation from source"), element("p", row.explanation),
      element("p", "Source page " + row.page, "caption"));
    get("review").append(card);
  }
}

async function profile() {
  const data = await api("/profile");
  const form = get("profile-form");
  form.elements.name.value = data.name;
  form.elements.email.value = data.email;
  showMetrics(data.stats);
  handleForm("profile-form", "Saving settings…", async (values) => {
    const data = await api("/profile", "PATCH", Object.fromEntries(values));
    form.elements.password.value = "";
    form.elements.current_password.value = "";
    notice(data.message);
  });
}

async function init() {
  const logout = get("logout");
  if (logout) logout.onclick = () => action(logout, "Signing out…", async () => {
    await api("/auth/logout", "POST");
    location.assign("/");
  });
  const auth = get("auth-form");
  if (auth) handleForm("auth-form", "Checking account…", async (data) => {
    await api("/auth/" + auth.dataset.mode, "POST", Object.fromEntries(data));
    location.assign("/dashboard");
  });
  const views = { dashboard, learning: dashboard, materials, generate, attempt, results, profile,
    history: async () => get("history").append(historyTable(await api("/history"))) };
  if (views[page]) {
    notice("Loading…");
    await views[page]();
    if (get("notice").textContent === "Loading…") notice("");
  }
}

init().catch((error) => notice(error.message, true));

import { api, requestKey, watchMessages } from "./common.js";

const form = document.querySelector("#ask-form");
const field = document.querySelector("#question-text");
const ai = document.querySelector("#use-ai");
const remember = document.querySelector("#remember");
const memoryPanel = document.querySelector("#memory");
const memoryList = document.querySelector("#memory-turns");
const memoryHint = document.querySelector("#memory-hint");
const newConversation = document.querySelector("#new-conversation");
const submit = document.querySelector("#ask");
const waiting = document.querySelector("#waiting");
const withdraw = document.querySelector("#withdraw");
const error = document.querySelector("#ask-error");
const status = document.querySelector("#waiting-status");
const question = document.querySelector("#outgoing-question");
let active = null;
let pending = null;
let changing = false;
let closedThrough = 0;
let memory = null;

function lastTurn() {
  return memory?.turns.at(-1)?.id ?? 0;
}

function updateSettings() {
  const count = memory?.turns.length ?? 0;
  const enabled = ai.checked && remember.checked;
  submit.disabled = changing || !memory;
  field.disabled = ai.disabled = newConversation.disabled = changing;
  remember.disabled = changing || !ai.checked;
  newConversation.hidden = !count;
  document.querySelector("#ask-title").textContent = enabled && count ? "接着问什么？" : "想问对方什么？";
  field.placeholder = enabled && count ? "可以直接追问，例如“要多少？”" : "输入一个问题，或选上面的例子";
  if (!ai.checked) memoryHint.textContent = "只用本地选项，本轮不加入记忆。";
  else if (!enabled) memoryHint.textContent = "仅发送本次问题，本轮不读取或更新记忆。";
  else if (!memory) memoryHint.textContent = "正在读取对话…";
  else memoryHint.textContent = count
    ? "将发送本次问题和最近 " + count + " 轮问答，最多 " + memory.limit + " 轮。"
    : "本次只发送问题。后续追问可参考最近 " + memory.limit + " 轮已确认的问答。";
}

function showMemory(next) {
  if (!next || (memory && lastTurn() === (next.turns.at(-1)?.id ?? 0))) return;
  memory = next;
  const latest = memory.turns.at(-1);
  memoryPanel.hidden = !latest;
  if (!latest) memoryPanel.open = false;
  document.querySelector("#memory-summary").textContent = latest
    ? "已记住 " + memory.turns.length + " 轮 · 上次回答「" + latest.answer + "」" : "";
  memoryList.replaceChildren(...memory.turns.map(turn => {
    const item = document.createElement("li");
    const answer = document.createElement("strong");
    answer.textContent = turn.answer;
    item.append(turn.question, answer);
    return item;
  }));
  updateSettings();
}

try {
  remember.checked = localStorage.getItem("reading-board.remember") !== "off";
} catch { /* 浏览器可能禁用本地存储。 */ }
remember.onchange = () => {
  try { localStorage.setItem("reading-board.remember", remember.checked ? "on" : "off"); } catch {}
  updateSettings();
};
ai.onchange = updateSettings;
updateSettings();

newConversation.onclick = async () => {
  if (changing || active || !lastTurn()) return;
  changing = true;
  error.textContent = "";
  updateSettings();
  try {
    const cleared = await api("/api/conversation/reset", { last_turn: lastTurn() });
    pending = null;
    showMemory(cleared);
  } catch (e) {
    error.textContent = e.status ? e.message : "暂时无法核实记忆，请查看对话后重试。";
  } finally {
    changing = false;
    updateSettings();
    field.focus();
  }
};

for (const example of form.querySelectorAll("[data-question]")) {
  example.onclick = () => {
    field.value = example.dataset.question;
    field.focus();
  };
}

function showQuestion(item) {
  if (item && item.id <= closedThrough) return;
  if (item?.id === active?.id && item?.source === active?.source) return;
  if (active && !item) closedThrough = Math.max(closedThrough, active.id);
  active = item;
  error.textContent = "";
  if (item && pending?.text === item.text) pending = null;
  form.hidden = Boolean(item);
  waiting.hidden = !item;
  if (!item) return;
  question.textContent = item.text;
  status.textContent = {
    pending: "问题已送达沟通板，正在生成回答选项…",
    ai: "AI 选项已就绪，等待对方确认回答。",
    fallback: "AI 暂时不可用，已提供本地选项。",
    local: "已提供本地选项，等待对方回答。"
  }[item.source];
}

form.onsubmit = async event => {
  event.preventDefault();
  const text = field.value.trim();
  if (!text || changing || active || !memory) return;
  const useMemory = ai.checked && remember.checked;
  const last = useMemory ? lastTurn() : 0;
  if (pending?.text !== text || pending.use_ai !== ai.checked ||
      pending.remember !== useMemory || pending.last_turn !== last) {
    pending = { text, use_ai: ai.checked, remember: useMemory, last_turn: last, request_key: requestKey() };
  }
  changing = true;
  error.textContent = "";
  updateSettings();
  try {
    const { id } = await api("/api/questions", pending);
    showQuestion({ id, text, source: pending.use_ai ? "pending" : "local" });
    pending = null;
    field.value = "";
  } catch (e) {
    error.textContent = e.status ? e.message : "提问状态待核实，连接恢复后可重试。";
  } finally {
    changing = false;
    updateSettings();
  }
};

withdraw.onclick = async () => {
  if (changing || !active) return;
  changing = withdraw.disabled = true;
  error.textContent = "";
  try {
    await api("/api/questions/cancel", { question_id: active.id });
    field.value = active.text;
    showQuestion(null);
  } catch (e) {
    error.textContent = e.status ? e.message : "撤回结果待核实，请稍后重试。";
  } finally {
    changing = withdraw.disabled = false;
  }
};

watchMessages({ receive: true, onQuestion(item, messages, nextMemory) {
  if (changing) return;
  showMemory(nextMemory);
  showQuestion(item);
} });

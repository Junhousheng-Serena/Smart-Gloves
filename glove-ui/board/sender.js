import { api, requestKey, watchMessages } from "./common.js";
import { setupReplay } from "./gesture-replay.js";
import { sceneEditor } from "./scene-phrases.js";

const next = document.querySelector("#next");
const select = document.querySelector("#select");
const choices = document.querySelector("#choices");
const trail = document.querySelector("#trail");
const prompt = document.querySelector("#prompt");
const questionNotice = document.querySelector("#question-notice");
const memoryHint = document.querySelector("#reply-memory");
const pendingKey = "reading-board.pending";
let vocabulary;
let stage = "action";
let cursor = 0;
let selection = [];
let pending = null;
let sent = null;
let busy = false;
let selectedScene = "";
let roundScene = "";
let roundPhrases = [];
let chosenPhrase = null;
let roundStarted = false;
let question = null;
let replyIndex = null;
let closedThrough = 0;
let conflictText = "";

function canReply() {
  return question && question.source !== "pending";
}

function showQuestionNotice() {
  questionNotice.hidden = !question || stage === "reply" || replyIndex !== null;
  if (questionNotice.hidden) {
    questionNotice.textContent = "";
    return;
  }
  questionNotice.textContent = question.source === "pending"
    ? "对方问「" + question.text + "」正在准备回答选项…"
    : "对方问「" + question.text + "」可在主菜单选“回答对方”。";
}

function updateQuestion(item, messages, memory) {
  if (busy || stage === "retry" || (item && item.id <= closedThrough)) return;
  if (question?.id === item?.id && question?.source === item?.source) return;
  const previous = question;
  question = item;
  if (question?.remember) question.historyCount = memory.turns.length;
  if (previous && previous.id !== item?.id) {
    closedThrough = Math.max(closedThrough, previous.id);
    if (stage === "reply" || replyIndex !== null) {
      replyIndex = null;
      conflictText = messages.some(m => m.question_id === previous.id) ? "这个问题已经回答过了" : "对方已撤回问题";
      enter("conflict");
      return;
    }
  }
  if (!vocabulary) { showQuestionNotice(); return; }
  if (canReply() && ((stage === "action" && !roundStarted) || stage === "home" || stage === "sent")) {
    enter("reply");
  } else if (stage === "action") {
    cursor = Math.min(cursor, screen()[2].length - 1);
    render();
  } else if (stage === "home" || stage === "sent") {
    render();
  } else {
    showQuestionNotice();
  }
}

function startRound() {
  roundStarted = false;
  selection = [];
  chosenPhrase = null;
  replyIndex = null;
  roundScene = selectedScene;
  roundPhrases = vocabulary.phrases.filter(row => row.scene === roundScene)
    .map(row => ({ id: "phrase-" + row.id, phraseId: row.id, label: row.text }));
  enter(canReply() ? "reply" : "action");
}

const initScene = sceneEditor((rows, scene) => {
  vocabulary.phrases = rows;
  selectedScene = scene;
  if (stage !== "action" || roundStarted) return false;
  startRound();
  return true;
});

function selectedItems() {
  const action = vocabulary?.actions.find(x => x.id === selection[0]);
  const object = vocabulary?.objects.find(x => x.id === selection[1]);
  const place = object?.places.find(x => x.id === selection[2]);
  return { action, object, place };
}

const back = { id: "back", label: "返回" };
function screen() {
  const { action, object, place } = selectedItems();
  switch (stage) {
    case "home":
      return ["表达页", "准备好表达了吗？", [{ id: "start", label: canReply() ? "回答对方" : "开始组句" }]];
    case "action":
      return [roundScene || "1 / 3　动作", "想让对方做什么？", [...roundPhrases, ...vocabulary.actions, back,
        ...(canReply() ? [{ id: "answer", label: "回答对方" }] : [])]];
    case "reply": {
      const source = { ai: "AI 备选回答", local: "本地回答", fallback: "AI 暂时不可用 · 本地回答" };
      const options = question.options.map((label, i) => ({ id: "reply-" + i, label }));
      const context = question.source === "ai" && question.historyCount ? " · 参考前 " + question.historyCount + " 轮" : "";
      return ["对方问 · " + source[question.source] + context, question.text, [...options, { id: "later", label: "我想先说别的" }]];
    }
    case "conflict":
      return ["对话已更新", conflictText, [{ id: "start", label: "继续表达" }]];
    case "object":
      return ["2 / 3　" + action.label, "选哪种物品？", [...vocabulary.objects, back]];
    case "place":
      return ["3 / 3　" + action.label + " › " + object.label, "要哪一个？", [...object.places, back]];
    case "draft": {
      const answering = replyIndex !== null;
      const title = answering ? "回答「" + question.text + "」· 待确认" : "我的草稿 · 待确认";
      const text = answering ? question.options[replyIndex] :
        chosenPhrase ? chosenPhrase.label : action.pattern.replace("{item}", place.label + object.label);
      return [title, text, [
        { id: "send", label: "确认发送" }, { id: "edit", label: "修改" }, { id: "cancel", label: "取消" }
      ]];
    }
    case "sending":
      return ["已确认", "正在发送…", []];
    case "retry":
      return ["已确认 · 发送结果待核实", "请重试同一条请求", [{ id: "retry", label: "重试发送" }]];
    case "sent":
      return ["第 " + sent.id + " 条 · " + (sent.seen_at ? "对方已查看" : "已发送，等待回执"),
        sent.text, [{ id: "start", label: canReply() ? "回答对方" : "再说一句" }]];
    case "load-error":
      return ["看书", "暂时无法打开词表", [{ id: "reload", label: "重新连接" }]];
  }
}

function render() {
  const [context, heading, options] = screen();
  showQuestionNotice();
  const remembering = (stage === "reply" || (stage === "draft" && replyIndex !== null)) &&
    question?.source === "ai" && question.remember;
  memoryHint.hidden = !remembering;
  memoryHint.textContent = remembering ? "确认发送后，DeepSeek 可在后续追问中参考这轮问答。" : "";
  document.querySelector(".spread").classList.toggle("answering", stage === "reply" || replyIndex !== null);
  choices.classList.toggle("reply-options", stage === "reply");
  trail.textContent = context;
  prompt.textContent = heading;
  choices.replaceChildren(...options.map((option, index) => {
    const li = document.createElement("li");
    li.textContent = option.label;
    if (index === cursor) li.setAttribute("aria-current", "true");
    return li;
  }));
  next.disabled = busy || options.length === 0;
  select.disabled = busy || options.length === 0;
}

function enter(target, highlighted = null) {
  stage = target;
  cursor = highlighted ? Math.max(0, screen()[2].findIndex(x => x.id === highlighted)) : 0;
  render();
}

async function send() {
  if (busy) return;
  busy = true;
  enter("sending");
  try {
    sent = await api("/api/messages", pending);
  } catch (error) {
    busy = false;
    if (pending.question_id && error.status === 409) {
      conflictText = error.message;
      clearReply();
      enter("conflict");
      return;
    }
    enter("retry");
    return;
  }
  clearReply();
  selection = [];
  busy = false;
  enter("sent");
}

function clearReply() {
  if (pending.question_id) {
    closedThrough = Math.max(closedThrough, pending.question_id);
    if (question?.id === pending.question_id) question = null;
  }
  replyIndex = null;
  pending = null;
  try { sessionStorage.removeItem(pendingKey); } catch { /* 浏览器可能禁用会话存储。 */ }
}

function choose() {
  const id = screen()[2][cursor].id;
  if (id === "back") {
    if (stage === "action") enter("home");
    else if (stage === "object") enter("action", selection[0]);
    else enter("object", selection[1]);
    return;
  }
  switch (stage) {
    case "action":
      if (id === "answer") { enter("reply"); break; }
      chosenPhrase = roundPhrases.find(row => row.id === id) || null;
      if (chosenPhrase) { enter("draft"); break; }
      selection = [id];
      enter("object");
      break;
    case "reply":
      if (id === "later") {
        roundStarted = true;
        enter("action");
      } else {
        replyIndex = cursor;
        enter("draft");
      }
      break;
    case "object":
      selection = [selection[0], id];
      enter("place");
      break;
    case "place":
      selection[2] = id;
      enter("draft");
      break;
    case "draft":
      if (id === "edit") {
        if (replyIndex !== null) {
          const highlight = "reply-" + replyIndex;
          replyIndex = null;
          enter("reply", highlight);
        } else if (chosenPhrase) enter("action", chosenPhrase.id);
        else enter("place", selection[2]);
      }
      if (id === "cancel") {
        selection = [];
        replyIndex = null;
        enter("home");
      }
      if (id === "send") {
        pending = { request_key: requestKey() };
        if (replyIndex !== null) {
          pending.question_id = question.id;
          pending.option = replyIndex;
          pending.answer = question.options[replyIndex];
        } else if (chosenPhrase) pending.phrase_id = chosenPhrase.phraseId;
        else pending.selection = [...selection];
        try { sessionStorage.setItem(pendingKey, JSON.stringify(pending)); } catch { /* 仍可在当前页面重试。 */ }
        send();
      }
      break;
    case "home":
    case "conflict":
    case "sent":
      startRound();
      break;
    case "retry":
      send();
      break;
    case "load-error":
      load();
      break;
  }
}

function applyInput(action) {
  if (next.disabled || select.disabled) return false;
  if (stage === "action") roundStarted = true;
  if (action === "next") {
    cursor = (cursor + 1) % screen()[2].length;
    render();
  } else if (action === "select") {
    choose();
  } else {
    return false;
  }
  return true;
}

const stopReplay = setupReplay(applyInput);
next.onclick = () => { stopReplay(); applyInput("next"); };
select.onclick = () => { stopReplay(); applyInput("select"); };

async function load() {
  next.disabled = select.disabled = true;
  try {
    vocabulary = await api("/api/vocabulary");
    selectedScene = initScene(vocabulary.phrases);
  } catch {
    enter("load-error");
    return;
  }
  // 只有本人已经确认过的请求才会进入会话存储。刷新可用原编号核实发送结果。
  try { pending = JSON.parse(sessionStorage.getItem(pendingKey)); } catch { pending = null; }
  if (pending) await send();
  else startRound();
}

watchMessages({ onQuestion: updateQuestion, onMessages(messages) {
  if (stage !== "sent" || sent.seen_at) return;
  const update = messages.find(message => message.id === sent.id);
  if (update?.seen_at) {
    sent = update;
    render();
  }
} });
load();

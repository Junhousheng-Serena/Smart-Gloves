export async function api(path, payload, timeoutMs = 5000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const options = { signal: controller.signal, cache: "no-store" };
  if (payload !== undefined) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  try {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || "服务暂时无法响应");
      error.status = response.status;
      throw error;
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

export function requestKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false
});

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function messageCard(message, receive) {
  const card = element("article", "message", "");
  const meta = element("div", "meta", "");
  const time = element("time", "", dateFormat.format(new Date(message.sent_at)));
  time.dateTime = message.sent_at;
  const state = message.seen_at ? (receive ? "已回执" : "对方已查看") :
    (receive ? "待回执" : "已发送 · 等待回执");
  meta.append(element("span", "", "第 " + message.id + " 条"), time, element("span", "status", state));
  card.append(meta);
  if (message.question) {
    card.append(element("p", "quoted-question", (receive ? "我问　" : "对方问　") + message.question));
  }
  card.append(element("p", "sentence", message.text));
  if (receive && !message.seen_at) {
    const ack = element("button", "primary", "看到了");
    ack.type = "button";
    ack.onclick = async () => {
      const error = document.querySelector("#receipt-error");
      error.textContent = "";
      ack.disabled = true;
      try {
        await api("/api/messages/" + message.id + "/seen", {});
        ack.textContent = "已回执";
      } catch {
        error.textContent = "回执尚未核实。连接恢复后可再点一次“看到了”。";
        ack.disabled = false;
      }
    };
    card.append(ack);
  }
  return card;
}

export function watchMessages({ receive = false, onMessages, onQuestion } = {}) {
  const container = document.querySelector("#messages");
  const notice = document.querySelector("#connection");
  const cards = new Map();
  async function poll() {
    try {
      const { messages, question, memory } = await api("/api/conversation");
      notice.textContent = "";
      if (!messages.length && !container.querySelector(".empty")) {
        container.replaceChildren(element("p", "empty", receive ?
          "对方确认发送后，回答和请求会出现在这里。" : "确认发送后，可在这里查看消息和回执。"));
      }
      if (messages.length) container.querySelector(".empty")?.remove();
      // 从旧到新插入新卡片，回执只更新对应的一张，保留其他按钮的焦点。
      for (const message of [...messages].reverse()) {
        const previous = cards.get(message.id);
        if (previous && previous.seenAt === message.seen_at) continue;
        const card = messageCard(message, receive);
        if (previous) previous.card.replaceWith(card);
        else container.prepend(card);
        cards.set(message.id, { card, seenAt: message.seen_at });
      }
      onMessages?.(messages);
      onQuestion?.(question, messages, memory);
    } catch {
      notice.textContent = "暂时连不上沟通服务，正在重连。";
    } finally {
      setTimeout(poll, 1000);
    }
  }
  poll();
}

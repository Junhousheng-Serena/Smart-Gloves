import { api } from "./common.js";

const fingers = ["拇", "食", "中", "无名", "小"];
const labels = { next: "下一个", select: "选中" };
const traceColors = ["#136960", "#a54c18", "#4656a5", "#854572", "#535d68"];

function prepareFrameLog(label, frames) {
  const log = document.querySelector("#frame-log");
  const body = document.querySelector("#frame-rows");
  const width = document.querySelector("#played-width");
  const lines = document.querySelector("#bend-lines");
  const startUs = frames[0].mono_us;
  const durationUs = frames[frames.length - 1].mono_us - startUs;
  const chartX = frame => durationUs ? (frame.mono_us - startUs) / durationUs * 600 : 0;

  document.querySelector("#frame-title").textContent = label + " · 逐帧记录";
  document.querySelector("#clip-end").textContent = durationUs / 1000 + " ms";
  width.setAttribute("width", "0");
  lines.replaceChildren();
  log.querySelectorAll("th[data-finger]").forEach((header, finger) => {
    header.style.setProperty("--trace", traceColors[finger]);
    const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    line.setAttribute("points", frames.map(f => chartX(f) + "," + (100 - f.fingers[finger])).join(" "));
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", traceColors[finger]);
    line.setAttribute("stroke-width", "2");
    line.setAttribute("vector-effect", "non-scaling-stroke");
    lines.append(line);
  });
  body.replaceChildren();
  const scroll = log.querySelector(".frame-scroll");
  scroll.scrollTop = scroll.scrollLeft = 0;
  log.hidden = false;

  return function recordFrame(frame, applied) {
    const row = body.insertRow();
    let event = "";
    if (frame.action) {
      event = labels[frame.action] + (applied ? "" : "（未执行）");
      row.className = "event-frame";
    }
    const timeMs = (frame.mono_us - startUs) / 1000;
    for (const value of [frame.seq, timeMs, ...frame.fingers.map(v => v + "%"), event]) {
      row.insertCell().textContent = value;
    }
    width.setAttribute("width", chartX(frame));
  };
}

export function setupReplay(applyInput) {
  const panel = document.querySelector("#simulation");
  const clip = document.querySelector("#clip");
  const play = document.querySelector("#play-clip");
  const result = document.querySelector("#clip-result");
  const values = document.querySelector("#finger-values");
  const hand = document.getElementById("hand-model");
  let active = null;
  let listing = 0;
  let lastPose = [0, 0, 0, 0, 0];
  function showHand() {
    hand.contentWindow?.setHandPose?.(lastPose);
  }
  hand.addEventListener("load", showHand);

  function finish(message) {
    if (!active) return;
    cancelAnimationFrame(active.animation);
    active = null;
    clip.disabled = false;
    play.textContent = "回放片段";
    result.textContent = message;
  }

  function stop() {
    finish("已停止回放。");
  }

  async function loadClips() {
    const token = ++listing;
    const oldClip = clip.value;
    clip.disabled = play.disabled = true;
    try {
      const clips = await api("/api/gesture-clips");
      if (token !== listing) return;
      clip.replaceChildren();
      for (const item of clips) clip.add(new Option(item.label, item.id));
      if (clips.some(c => c.id === oldClip)) clip.value = oldClip;
      clip.disabled = play.disabled = false;
      result.textContent = "";
    } catch {
      if (token === listing) result.textContent = "无法加载片段，请收起后重新展开。";
    }
  }
  panel.ontoggle = () => {
    if (!panel.open) { listing++; stop(); return; }
    loadClips();
  };

  play.onclick = async () => {
    if (active) { stop(); return; }
    const run = { animation: 0 };
    active = run;
    clip.disabled = true;
    play.textContent = "停止回放";
    result.textContent = "正在读取五指片段…";
    values.textContent = "";
    document.querySelector("#frame-log").hidden = true;
    let data;
    try {
      data = await api("/api/gesture-clips/" + clip.value);
    } catch (error) {
      if (active === run) finish("读取失败。" + error.message);
      return;
    }
    if (active !== run) return;
    const { frames, label } = data;
    const recordFrame = prepareFrameLog(label, frames);
    let index = 0;
    let count = 0;
    const start = performance.now();
    let previous = start;
    result.textContent = "正在回放";

    function tick(now) {
      if (active !== run) return;
      if (document.hidden || now - previous > 300) {
        finish("回放已中断，可从片头重新开始。");
        return;
      }
      previous = now;
      const due = frames[0].mono_us + (now - start) * 1000;
      let latest;
      while (index < frames.length && frames[index].mono_us <= due) {
        latest = frames[index++];
        const applied = latest.action && applyInput(latest.action);
        recordFrame(latest, applied);
        if (applied) {
          count++;
          result.textContent = "第 " + latest.seq + " 帧 · " + labels[latest.action];
        }
      }
      if (latest) {
        lastPose = latest.fingers;
        showHand();
        values.textContent = "第 " + latest.seq + " 帧　" +
          latest.fingers.map((v, i) => fingers[i] + " " + v + "%").join(" · ");
      }
      if (index === frames.length) {
        finish("回放结束，共触发 " + count + " 次输入。");
      } else {
        run.animation = requestAnimationFrame(tick);
      }
    }
    run.animation = requestAnimationFrame(tick);
  };
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  window.addEventListener("pagehide", stop);
  return stop;
}

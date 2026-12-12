import { api } from "./common.js";

export function sceneEditor(onChange) {
  const field = document.querySelector("#scene-input");
  const generate = document.querySelector("#generate");
  const preview = document.querySelector("#preview-phrases");
  const list = document.querySelector("#suggestions");
  const save = document.querySelector("#save-phrases");
  const menu = document.querySelector("#active-scene");
  const status = document.querySelector("#scene-status");
  let saved = [];
  let previewScene = "";
  let ready = false;
  generate.disabled = true;

  function setLibrary(rows, selected) {
    saved = rows;
    menu.replaceChildren(new Option("基础词表", ""));
    for (const scene of new Set(rows.map(row => row.scene))) menu.add(new Option(scene, scene));
    menu.value = [...menu.options].some(opt => opt.value === selected) ? selected : "";
    menu.disabled = false;
    generate.disabled = false;
    ready = true;
  }

  function selectScene() {
    try { localStorage.setItem("reading-board.scene", menu.value); } catch { /* 使用本窗口的选择 */ }
    const applied = onChange(saved, menu.value);
    return applied ? "当前词表已更新。" : "下一次开始组句时使用新词表。";
  }

  menu.onchange = () => { status.textContent = selectScene(); };
  field.oninput = () => { preview.hidden = true; previewScene = ""; status.textContent = ""; };
  list.onchange = () => { save.disabled = !list.querySelector("input:checked"); };
  document.querySelector("#scene-form").onsubmit = async event => {
    event.preventDefault();
    const scene = field.value.trim();
    if (!ready || generate.disabled) return;
    if (!scene) { status.textContent = "请填写场景描述。"; field.focus(); return; }
    field.disabled = generate.disabled = true;
    preview.hidden = true;
    status.textContent = "正在向 DeepSeek 请求候选短句…";
    try {
      const result = await api("/api/suggestions", { scene }, 22000);
      previewScene = result.scene;
      list.replaceChildren(...result.phrases.map(phrase => {
        const label = document.createElement("label");
        const check = document.createElement("input");
        check.type = "checkbox"; check.value = phrase;
        label.append(check, document.createTextNode(phrase));
        return label;
      }));
      save.disabled = true;
      preview.hidden = false;
      status.textContent = "候选已生成，勾选后即可保存。";
    } catch (error) {
      status.textContent = error.name === "AbortError" ? "等待超时，仍可使用本地词表。" : error.message;
    } finally { field.disabled = generate.disabled = false; }
  };
  save.onclick = async () => {
    const selected = [...list.querySelectorAll("input:checked")].map(check => check.value);
    if (!previewScene || !selected.length) return;
    preview.disabled = field.disabled = generate.disabled = menu.disabled = true;
    try {
      const rows = await api("/api/phrases", { scene: previewScene, phrases: selected });
      setLibrary(rows, previewScene);
      preview.hidden = true;
      status.textContent = "短句已保存在本机。" + selectScene();
    } catch (error) { status.textContent = error.message; }
    finally { preview.disabled = field.disabled = generate.disabled = menu.disabled = false; }
  };
  return function initialize(rows) {
    let preferred = "";
    try { preferred = localStorage.getItem("reading-board.scene") || ""; } catch { /* 默认词表 */ }
    setLibrary(rows, preferred);
    return menu.value;
  };
}

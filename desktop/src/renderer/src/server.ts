import "./server.css";

const zh = navigator.language.toLowerCase().startsWith("zh");
document.documentElement.lang = zh ? "zh-CN" : "en";
const t = zh
  ? {
      title: "连接到自建服务器",
      hint: "填写你自建 Octop 服务器的地址，或公司给的企业码。连接后 Octop Bot 会重新打开，并在那台服务器上登录。",
      placeholder: "https://octop.example.com",
      connect: "连接",
      checking: "正在检查…",
      cancel: "取消",
      local: "改用本机服务",
      recentLabel: "最近连接",
      current: "当前",
      empty: "请填写服务器地址。",
      invalid: "地址格式不对，请填写类似 https://octop.example.com 的地址。",
      insecure: "公网地址需要使用 HTTPS；局域网地址可以用 http://。",
      unreachable: "连接不上这个地址，请确认服务器已启动，且这台电脑能访问。",
      "not-octop": "这个地址上没有找到 Octop 服务器。",
      loopback: "这是这台电脑自己的地址。要用这台电脑，请点「使用本机服务」。",
      "code-unknown": "没有找到这个企业码，请核对后再试，或直接填写公司服务器地址。",
      "code-offline": "现在查不了企业码（需要能访问互联网）。请直接填写公司服务器地址。",
    }
  : {
      title: "Connect to your own server",
      hint: "Enter the address of your Octop server, or the enterprise code your company gave you. Octop Bot reopens and signs in there.",
      placeholder: "https://octop.example.com",
      connect: "Connect",
      checking: "Checking…",
      cancel: "Cancel",
      local: "Use this computer's service",
      recentLabel: "Recent servers",
      current: "Current",
      empty: "Enter the server address.",
      invalid: "That doesn't look like an address. Try https://octop.example.com.",
      insecure: "Public addresses need HTTPS; http:// works only on your local network.",
      unreachable: "Couldn't reach that address. Check the server is running and reachable from this computer.",
      "not-octop": "No Octop server was found at that address.",
      loopback: "That's this computer's own address. To use this computer, choose the local service instead.",
      "code-unknown": "That enterprise code wasn't found. Check it, or enter your company's server address.",
      "code-offline": "Enterprise codes can't be looked up right now (this needs Internet access). Enter your company's server address instead.",
    };

const bridge = window.octopServer!;
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const form = $<HTMLFormElement>("form");
const address = $<HTMLInputElement>("address");
const error = $<HTMLParagraphElement>("error");
const connect = $<HTMLButtonElement>("connect");
const local = $<HTMLButtonElement>("local");
const recentLabel = $<HTMLParagraphElement>("recent-label");
const recent = $<HTMLUListElement>("recent");

$("title").textContent = t.title;
$("hint").textContent = t.hint;
address.placeholder = t.placeholder;
connect.textContent = t.connect;
$("cancel").textContent = t.cancel;
local.textContent = t.local;
recentLabel.textContent = t.recentLabel;

function setBusy(busy: boolean) {
  connect.disabled = busy;
  local.disabled = busy;
  connect.textContent = busy ? t.checking : t.connect;
  for (const button of Array.from(recent.querySelectorAll<HTMLButtonElement>("button"))) {
    button.disabled = busy;
  }
}

$("cancel").onclick = () => bridge.close();
document.onkeydown = (event) => {
  if (event.key === "Escape") bridge.close();
};
address.oninput = () => {
  error.textContent = "";
};
local.onclick = () => {
  setBusy(true);
  void bridge.useLocal();
};

form.onsubmit = async (event) => {
  event.preventDefault();
  const value = address.value.trim();
  if (!value) {
    error.textContent = t.empty;
    address.focus();
    return;
  }
  address.value = value;
  setBusy(true);
  error.textContent = "";
  const result = await bridge.connect(value);
  if (!result.ok) {
    error.textContent = (t as Record<string, string>)[result.reason] ?? t.unreachable;
    setBusy(false);
    address.focus();
  }
};

void bridge.state().then(({ current, recent: origins }) => {
  local.hidden = current === null;
  address.value = current ?? "";
  recentLabel.hidden = origins.length === 0;
  for (const origin of origins) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const text = document.createElement("span");
    text.className = "recent-origin";
    text.textContent = origin;
    button.append(text);
    if (origin === current) {
      button.setAttribute("aria-current", "true");
      const badge = document.createElement("span");
      badge.className = "current-badge";
      badge.textContent = t.current;
      button.append(badge);
    }
    button.onclick = () => {
      address.value = origin;
      form.requestSubmit();
    };
    item.append(button);
    recent.append(item);
  }
});

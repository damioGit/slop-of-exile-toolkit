// A page shown as an overlay over the game (/overlay/<name>?float=1, opened by the desktop app): a plain frame, a bar
// to drag it by and a close button. Load it in <head>, after soe.css. The same page without ?float=1 is a tab.
(() => {
  const params = new URLSearchParams(location.search);
  if (!params.has("float")) return;
  const root = document.documentElement, name = location.pathname.split("/").pop();
  root.classList.add("float");
  delete root.dataset.theme;  // overlays are always dark
  const desk = () => (window.pywebview && window.pywebview.api) || null;
  const close = () => { const d = desk(); if (d) d.hide(name); };
  document.addEventListener("DOMContentLoaded", () => {
    const bar = document.createElement("div");
    bar.className = "floatbar pywebview-drag-region";
    const title = document.createElement("span");
    title.textContent = document.querySelector("h1") ? document.querySelector("h1").textContent : document.title;
    const x = document.createElement("button");
    x.textContent = "✕";
    x.setAttribute("aria-label", "Close");
    x.onclick = close;
    bar.append(title, x);
    document.body.prepend(bar);
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
})();

// How the toolkit looks, the same on every page: theme, accent colour, text size and the main window's wallpaper.
// Load it in <head>, after soe.css. The choices are this computer's (localStorage); the Hotkeys tab changes them.
window.SOE_LOOK = (() => {
  const root = document.documentElement;
  // blood (the default) comes from soe.css; the others keep the same roles: main action, its dark edge, highlight
  const ACCENTS = {
    jade: [["#20714f", "#12472f", "#3fa87c"], ["#1d6a49", "#0f4630", "#1d6a49"]],
    azure: [["#3563a8", "#1d3c6c", "#5d8fdb"], ["#2b559a", "#183764", "#2b559a"]],
    amber: [["#96610f", "#5c3a06", "#d29536"], ["#85540b", "#553504", "#85540b"]],
  };
  const get = (k, d) => { try { return localStorage.getItem("soe-" + k) || d; } catch (e) { return d; } };
  function apply() {
    const theme = get("theme", "");
    if (theme && !root.classList.contains("float")) root.dataset.theme = theme;
    const set = ACCENTS[get("accent", "")];
    const colours = set ? set[root.dataset.theme === "light" && !root.classList.contains("float") ? 1 : 0] : [];
    ["--blood", "--blood-2", "--blood-hi"].forEach((n, i) => { if (colours[i]) root.style.setProperty(n, colours[i]); else root.style.removeProperty(n); });
    const size = Math.max(90, Math.min(125, Number(get("text", "100")) || 100));
    // the main window does not scale its tool pages a second time
    if (!root.classList.contains("float") && window.parent === window) root.style.zoom = size === 100 ? "" : size / 100;
    root.classList.toggle("wallpaper", get("wallpaper", "") !== "" && window.parent === window);
    root.style.setProperty("--wallpaper", `url("/api/wallpaper?v=${encodeURIComponent(get("wallpaper", ""))}")`);
  }
  function set(key, value) {
    try { if (value) localStorage.setItem("soe-" + key, value); else localStorage.removeItem("soe-" + key); } catch (e) {}
    apply();
    for (const w of [window.parent, ...[...document.querySelectorAll("iframe")].map(f => f.contentWindow)]) {
      try { if (w !== window && w.SOE_LOOK) w.SOE_LOOK.apply(); } catch (e) {}
    }
  }
  apply();
  return {apply, get, set, accents: ["", ...Object.keys(ACCENTS)]};
})();

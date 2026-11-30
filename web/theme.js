// The light theme forced for a projector (Design A ticket 15, DESIGN.md §10.2). The system's dark
// mode gives a dark desk with light paper; 投影用淺色 in the header switches to the light theme
// and back. The choice is kept in this browser (localStorage "haven.theme") and survives a
// reload. Loaded in <head>, so the page draws in the chosen theme from the start. No page data
// is kept here.

const THEME_KEY = "haven.theme";
const darkQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

let lightThisPage = false; // where storage is blocked, the switch lasts for this page only

function forcedLight() {
  try { return localStorage.getItem(THEME_KEY) === "light"; } catch (err) { return lightThisPage; }
}

function applyTheme() {
  const light = forcedLight();
  if (light) document.documentElement.setAttribute("data-theme", "light");
  else document.documentElement.removeAttribute("data-theme");
  const btn = document.getElementById("theme-btn");
  if (!btn) return;
  btn.hidden = !(darkQuery && darkQuery.matches) && !light; // only useful while the system is dark
  btn.setAttribute("aria-pressed", String(light));
}

applyTheme();
document.addEventListener("DOMContentLoaded", () => {
  const btn = document.getElementById("theme-btn");
  if (btn) {
    btn.addEventListener("click", () => {
      const next = !forcedLight();
      lightThisPage = next;
      try {
        if (next) localStorage.setItem(THEME_KEY, "light");
        else localStorage.removeItem(THEME_KEY);
      } catch (err) { /* storage blocked: lightThisPage carries it */ }
      applyTheme();
    });
  }
  applyTheme();
});
if (darkQuery && darkQuery.addEventListener) darkQuery.addEventListener("change", applyTheme);

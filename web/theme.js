// The light/dark theme (Design A ticket 15, DESIGN.md §10.2). The page follows the system's
// colour scheme until the header button (#theme-btn) is pressed; then the choice, "light" or
// "dark", is kept in this browser (localStorage "haven.theme") and survives a reload. The button
// is always shown and its label says what a click does. Loaded in <head>, so the page draws in
// the chosen theme from the start. No page data is kept here.

const THEME_KEY = "haven.theme";
const darkQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

let chosenThisPage = null; // where storage is blocked, the choice lasts for this page only

function chosenTheme() {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch (err) { return chosenThisPage; }
}

function currentTheme() {
  return chosenTheme() || (darkQuery && darkQuery.matches ? "dark" : "light");
}

function applyTheme() {
  const chosen = chosenTheme();
  if (chosen) document.documentElement.setAttribute("data-theme", chosen);
  else document.documentElement.removeAttribute("data-theme"); // follow the system
  const btn = document.getElementById("theme-btn");
  if (!btn) return;
  const dark = currentTheme() === "dark";
  const label = dark ? "切換淺色" : "切換深色";
  btn.textContent = label;
  btn.title = dark ? "改用淺色畫面（投影時較清楚）" : "改用深色畫面";
  btn.dataset.next = dark ? "light" : "dark"; // below 1100 px the CSS shows only an icon for it
}

applyTheme();
document.addEventListener("DOMContentLoaded", () => {
  const btn = document.getElementById("theme-btn");
  if (btn) {
    btn.addEventListener("click", () => {
      const next = currentTheme() === "dark" ? "light" : "dark";
      chosenThisPage = next;
      try { localStorage.setItem(THEME_KEY, next); } catch (err) { /* storage blocked: chosenThisPage carries it */ }
      applyTheme();
    });
  }
  applyTheme();
});
if (darkQuery && darkQuery.addEventListener) darkQuery.addEventListener("change", applyTheme);

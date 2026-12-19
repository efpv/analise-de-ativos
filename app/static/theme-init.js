// Aplicado antes do CSS para evitar flash de tema e manter a barra do navegador sincronizada.
(function () {
  var saved = null;
  try {
    saved = localStorage.getItem("bazin-theme");
  } catch (error) {
    saved = null;
  }

  var prefersLight = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
  var dark = saved ? saved === "dark" : !prefersLight;
  var root = document.documentElement;

  root.dataset.theme = dark ? "dark" : "light";
  root.style.colorScheme = dark ? "dark" : "light";

  var meta = document.getElementById("theme-color");
  if (meta) meta.setAttribute("content", dark ? "#111d2a" : "#f3f7fb");
})();

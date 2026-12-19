// Shared theme toggle used by every page.
(function () {
  var toggle = document.getElementById("theme-toggle");
  var root = document.documentElement;
  var meta = document.getElementById("theme-color");

  function currentTheme() {
    return root.dataset.theme || (document.body.dataset.theme || "light");
  }

  function applyTheme(theme) {
    var dark = theme === "dark";
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    document.body.dataset.theme = theme;
    if (meta) meta.setAttribute("content", dark ? "#111d2a" : "#f3f7fb");
    if (toggle) {
      toggle.setAttribute("aria-label", dark ? "Ativar tema claro" : "Ativar tema escuro");
      toggle.setAttribute("title", dark ? "Ativar tema claro" : "Ativar tema escuro");
    }
  }

  if (toggle) {
    toggle.dataset.themeToggleInitialized = "true";
    applyTheme(currentTheme());
    toggle.addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      applyTheme(next);
      try {
        localStorage.setItem("bazin-theme", next);
      } catch (error) {
        // Theme still works for the current page when storage is unavailable.
      }
      document.dispatchEvent(new CustomEvent("themechange", { detail: { theme: next } }));
    });
  }
})();

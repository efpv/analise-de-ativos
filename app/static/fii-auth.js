(() => {
const authForm = document.getElementById("fii-auth-form");
const authMessage = document.getElementById("fii-auth-message");
const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";

if (authForm) {
  authForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = authForm.querySelector('button[type="submit"]');
    const formData = new FormData(authForm);
    const mode = authForm.dataset.mode === "setup" ? "setup" : "login";
    const payload = {
      username: String(formData.get("username") || ""),
      password: String(formData.get("password") || ""),
    };
    if (mode === "setup") {
      payload.password_confirmation = String(formData.get("password_confirmation") || "");
    }

    submit.disabled = true;
    authMessage.textContent = "";
    try {
      const response = await fetch(`/api/v1/auth/${mode}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
          Accept: "application/json",
        },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const result = await response.json();
        throw new Error(result.detail || "Não foi possível autenticar.");
      }
      window.location.assign("/gerarlista");
    } catch (error) {
      authMessage.textContent = error.message || "Não foi possível autenticar.";
    } finally {
      submit.disabled = false;
    }
  });
}

const logoutButton = document.getElementById("fii-auth-logout");
if (logoutButton) {
  logoutButton.addEventListener("click", async () => {
    logoutButton.disabled = true;
    try {
      const response = await fetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken, Accept: "application/json" },
      });
      if (!response.ok) throw new Error("Não foi possível encerrar a sessão.");
      window.location.assign("/gerarlista");
    } catch (error) {
      if (authMessage) authMessage.textContent = error.message;
    } finally {
      logoutButton.disabled = false;
    }
  });
}
})();

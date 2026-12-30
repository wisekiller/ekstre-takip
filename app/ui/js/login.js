import { showToast, validateForm } from "./toast.js";
import { APP_FLASH_STORAGE_KEY as flashStorageKey } from "./navigation.js";

const $ = (id) => document.getElementById(id);

const loginForm = $("loginForm");
loginForm.noValidate = true;
const error = $("loginError")?.textContent.trim();
if (error) showToast("login", error, "danger");

try {
    const flash = JSON.parse(sessionStorage.getItem(flashStorageKey) || "null");
    sessionStorage.removeItem(flashStorageKey);
    if (!error && flash?.message) showToast("login", flash.message, flash.type);
} catch {
    sessionStorage.removeItem(flashStorageKey);
}

const toggle = $("togglePasswordBtn");
const hint = new bootstrap.Tooltip(toggle, {
    customClass: "app-tooltip",
    animation: false,
    title: () => toggle.dataset.bsTitle,
});
// Bootstrap'ın bekleyen hover olayı tıklamanın ardından ipucunu geri açmasın.
let dismissed = false;
toggle.addEventListener("pointerleave", () => (dismissed = false));
toggle.addEventListener("focus", () => (dismissed = false));
toggle.addEventListener("show.bs.tooltip", (event) => {
    if (dismissed || toggle.matches(":active")) event.preventDefault();
});
toggle.addEventListener("click", () => {
    const passwordInput = $("password");
    const toggleIcon = $("toggleIcon");
    const isPassword = passwordInput.type === "password";
    passwordInput.type = isPassword ? "text" : "password";
    toggleIcon.className = `bi bi-eye${isPassword ? "" : "-slash"}`;
    const label = isPassword ? "Şifreyi gizle" : "Şifreyi göster";
    toggle.setAttribute("aria-label", label);
    toggle.dataset.bsTitle = label;
    dismissed = true;
    hint.hide();
});

loginForm.addEventListener("submit", (event) => {
    if (!validateForm(loginForm, "login")) {
        event.preventDefault();
        return;
    }
    const submitBtn = $("submitBtn");
    const icon = submitBtn.querySelector(".btn-icon");
    const text = submitBtn.querySelector(".btn-text");

    submitBtn.disabled = true;
    submitBtn.setAttribute("aria-busy", "true");
    icon.className = "spinner-border spinner-border-sm btn-icon";
    text.textContent = "Giriş yapılıyor…";
});

window.addEventListener("pageshow", (e) => {
    if (e.persisted || performance.getEntriesByType("navigation")[0]?.type === "back_forward") {
        window.location.reload();
    }
});

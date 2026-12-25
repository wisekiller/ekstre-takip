import { showToast } from "./toast.js?v=20261225-10";
import { APP_FLASH_STORAGE_KEY as flashStorageKey } from "./dashboard/navigation.js?v=20261225-10";

const $ = (id) => document.getElementById(id);

try {
    const flash = JSON.parse(sessionStorage.getItem(flashStorageKey) || "null");
    sessionStorage.removeItem(flashStorageKey);
    if (flash?.message) showToast("login", flash.message, flash.type);
} catch {
    sessionStorage.removeItem(flashStorageKey);
}

$("togglePasswordBtn").addEventListener("click", () => {
    const passwordInput = $("password");
    const toggleIcon = $("toggleIcon");
    const isPassword = passwordInput.type === "password";
    passwordInput.type = isPassword ? "text" : "password";
    toggleIcon.className = `bi bi-eye${isPassword ? "" : "-slash"}`;
    const label = isPassword ? "Şifreyi gizle" : "Şifreyi göster";
    $("togglePasswordBtn").setAttribute("aria-label", label);
    $("togglePasswordBtn").title = label;
});

$("loginForm").addEventListener("submit", function () {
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

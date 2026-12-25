import { apiRequest } from "../api.js?v=20261225-10";
import { setButtonLoading, showSettingsToast } from "./feedback.js?v=20261225-10";
import { redirectWithFlash } from "./navigation.js?v=20261225-10";

export function initializePasswordForm() {
    const newPassInput = document.getElementById("newPassword");
    const confirmPassInput = document.getElementById("confirmPassword");
    function validatePasswords() {
        if (!newPassInput || !confirmPassInput) return;
        const pass = newPassInput.value;
        const confirm = confirmPassInput.value;
        const ruleMin = document.getElementById("ruleMinLength");
        const ruleMinIcon = document.getElementById("ruleMinLengthIcon");
        const ruleMatch = document.getElementById("ruleMatch");
        const ruleMatchIcon = document.getElementById("ruleMatchIcon");
        const minimumLength = Number(document.body.dataset.minPasswordLength) || 10;
        if (pass.length >= minimumLength) {
            ruleMin.className = "password-rule-item valid";
            ruleMinIcon.className = "bi bi-check-circle-fill";
        } else {
            ruleMin.className = pass.length > 0 ? "password-rule-item invalid" : "password-rule-item";
            ruleMinIcon.className = pass.length > 0 ? "bi bi-x-circle-fill" : "bi bi-dash-circle";
        }
        if (confirm.length > 0) {
            const isValid = pass === confirm;
            ruleMatch.className = `password-rule-item ${isValid ? "valid" : "invalid"}`;
            ruleMatchIcon.className = `bi bi-${isValid ? "check" : "x"}-circle-fill`;
        } else {
            ruleMatch.className = "password-rule-item";
            ruleMatchIcon.className = "bi bi-dash-circle";
        }
    }
    newPassInput?.addEventListener("input", validatePasswords);
    confirmPassInput?.addEventListener("input", validatePasswords);
    const changePasswordForm = document.getElementById("changePasswordForm");
    const edit = document.getElementById("editPassword");
    const overview = document.getElementById("securityOverview");
    const approval = document.getElementById("passwordApproval");
    const modal = bootstrap.Modal.getOrCreateInstance(approval);
    const save = document.getElementById("btnSavePassword");
    const cancel = document.getElementById("cancelPasswordChange");
    const submitButton = document.getElementById("confirmPasswordChange");
    approval.addEventListener("shown.bs.modal", () => cancel.focus());
    approval.addEventListener("hidden.bs.modal", () => save.focus({ preventScroll: true }));
    approval.addEventListener("hide.bs.modal", (event) => {
        if (submitButton.disabled) event.preventDefault();
    });
    function toggle(open) {
        edit.setAttribute("aria-expanded", String(open));
        edit.textContent = open ? "Vazgeç" : "Şifreyi değiştir";
        const icon = document.createElement("i");
        icon.className = open ? "bi bi-x-lg" : "bi bi-key";
        edit.prepend(icon);
        changePasswordForm.hidden = !open;
        overview.hidden = open;
        if (open) document.getElementById("currentPassword").focus();
        else {
            changePasswordForm.reset();
            confirmPassInput.setCustomValidity("");
            changePasswordForm
                .querySelectorAll('[data-password-target][aria-pressed="true"]')
                .forEach((button) => button.click());
            validatePasswords();
        }
    }
    edit.addEventListener("click", () => toggle(changePasswordForm.hidden));
    document.getElementById("settingsModal").addEventListener("hidden.bs.modal", () => toggle(false));
    document
        .querySelectorAll('[data-settings-tab]:not([data-settings-tab="security"])')
        .forEach((el) => el.addEventListener("click", () => toggle(false)));
    if (document.body.dataset.passwordError === "true") toggle(true);
    confirmPassInput.addEventListener("input", () => confirmPassInput.setCustomValidity(""));
    newPassInput.addEventListener("input", () => confirmPassInput.setCustomValidity(""));
    changePasswordForm.addEventListener("submit", (event) => {
        event.preventDefault();
        validatePasswords();
        if (!changePasswordForm.checkValidity()) {
            changePasswordForm.reportValidity();
            return;
        }
        if (newPassInput.value !== confirmPassInput.value) {
            confirmPassInput.setCustomValidity("Yeni şifreler aynı olmalı.");
            confirmPassInput.reportValidity();
            return;
        }
        modal.show(save);
    });
    submitButton.addEventListener("click", async () => {
        if (!approval.classList.contains("show") || submitButton.disabled) return;
        edit.disabled = cancel.disabled = true;
        setButtonLoading(submitButton, true, "Güncelleniyor...");
        try {
            const data = await apiRequest(
                changePasswordForm.action,
                {
                    method: "POST",
                    body: new FormData(changePasswordForm),
                    headers: { "X-Requested-With": "XMLHttpRequest" },
                },
                "Şifre güncellenemedi.",
            );
            redirectWithFlash(
                data.redirect || "/login",
                data.message || "Şifreniz başarıyla güncellendi.",
                "success",
                false,
            );
        } catch (error) {
            edit.disabled = cancel.disabled = false;
            showSettingsToast(error.message || "Şifre güncellenemedi.", "danger");
            setButtonLoading(submitButton, false);
            modal.hide();
        }
    });
    document.querySelectorAll("[data-password-target]").forEach((btn) => {
        const input = document.getElementById(btn.dataset.passwordTarget);
        btn.setAttribute("aria-label", "Şifreyi göster");
        btn.title = "Şifreyi göster (Alt+V)";
        input.addEventListener("keydown", (event) => {
            if (event.altKey && event.key.toLowerCase() === "v") {
                event.preventDefault();
                btn.click();
            }
        });
        btn.addEventListener("click", () => {
            const icon = btn.querySelector("i");
            const isPassword = input.type === "password";
            input.type = isPassword ? "text" : "password";
            icon.classList.toggle("bi-eye-slash", !isPassword);
            icon.classList.toggle("bi-eye", isPassword);
            btn.setAttribute("aria-pressed", String(isPassword));
            const label = isPassword ? "Şifreyi gizle" : "Şifreyi göster";
            btn.setAttribute("aria-label", label);
            btn.title = label + " (Alt+V)";
        });
    });
}

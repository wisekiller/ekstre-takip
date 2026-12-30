import { validateForm } from "../toast.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, showSettingsToast } from "../shared/feedback.js";
import { redirectWithFlash } from "../navigation.js";

function initializePasswordPair(form) {
    form.noValidate = true;
    const [password, repeat] = form.querySelectorAll('[autocomplete="new-password"]');
    const lengthRule = form.querySelector("[data-length-rule]");
    const matchRule = form.querySelector("[data-match-rule]");
    function updateRule(rule, filled, valid) {
        rule.classList.toggle("valid", filled && valid);
        rule.classList.toggle("invalid", filled && !valid);
        rule.querySelector("i").className = !filled
            ? "bi bi-dash-circle"
            : valid ? "bi bi-check-circle-fill" : "bi bi-x-circle-fill";
    }
    function validate() {
        const matches = password.value === repeat.value;
        const length = Array.from(password.value).length;
        const valid = length >= password.minLength && length <= 1024 && !!password.value.trim();
        updateRule(lengthRule, !!password.value, valid);
        password.setCustomValidity(password.value && !valid
            ? `Şifre ${password.minLength}–1024 karakter olmalı ve yalnızca boşluk içermemeli.`
            : "");
        updateRule(matchRule, !!repeat.value, matches);
        repeat.setCustomValidity(repeat.value && !matches ? "Şifreler eşleşmiyor." : "");
    }
    password.addEventListener("input", validate);
    repeat.addEventListener("input", validate);
    form.addEventListener("submit", (event) => {
        validate();
        if (!validateForm(form)) event.preventDefault();
    }, { capture: true });
    form.addEventListener("reset", () => {
        password.setCustomValidity("");
        repeat.setCustomValidity("");
        updateRule(lengthRule, false, false);
        updateRule(matchRule, false, false);
        form.querySelectorAll('[data-password-target][aria-pressed="true"]')
            .forEach((button) => button.click());
    });
}

// Both account forms replace an overview inside the same settings section.
export function accountTransition(button, form, overview) {
    const panel = form.closest(".settings-section");
    let finish;
    return (open, animate = true) => {
        finish?.();
        const from = open ? overview : form;
        const to = open ? form : overview;
        const moving = animate && !from.hidden && panel.offsetHeight &&
            !matchMedia("(prefers-reduced-motion: reduce)").matches;
        const height = panel.offsetHeight;
        const top = from.getBoundingClientRect().top - panel.getBoundingClientRect().top - panel.clientTop;
        const layer = moving ? from.cloneNode(true) : null;
        from.hidden = true;
        to.hidden = false;
        button.setAttribute("aria-expanded", String(open));
        if (open) form.querySelector("input:not([type=hidden])")?.focus({ preventScroll: true });
        else form.reset();
        if (!layer) return;

        const end = panel.offsetHeight;
        layer.inert = true;
        layer.removeAttribute("id");
        layer.querySelectorAll("[id]").forEach(node => node.removeAttribute("id"));
        layer.classList.add("account-outgoing");
        layer.style.top = top + "px";
        panel.classList.add("account-transition");
        panel.append(layer);
        const direction = open ? 1 : -1;
        const duration = open ? 260 : 200;
        const size = panel.animate([{ height: height + "px" }, { height: end + "px" }],
            { duration, easing: "cubic-bezier(.32,0,.18,1)" });
        const exit = layer.animate([{ opacity: 1 }, { opacity: 0, transform: `translateX(${-10 * direction}px)` }],
            { duration: duration * .39, easing: "ease-in", fill: "forwards" });
        const enter = to.animate([{ opacity: 0, transform: `translateX(${16 * direction}px)` }, { opacity: 1, transform: "none" }],
            { duration: duration * .72, delay: duration * .28, easing: "cubic-bezier(.2,.75,.3,1)", fill: "backwards" });
        finish = () => {
            size.onfinish = null;
            for (const animation of [size, exit, enter]) animation.cancel();
            layer.remove();
            panel.classList.remove("account-transition");
            finish = null;
        };
        size.onfinish = finish;
    };
}

export function initializePasswordForm() {
    document.querySelectorAll("#changePasswordForm, #managedUserForm, #resetUserForm").forEach(initializePasswordPair);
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
    const transition = accountTransition(edit, changePasswordForm, overview);
    function toggle(open, animate = false) {
        edit.textContent = open ? "Vazgeç" : "Şifreyi değiştir";
        const icon = document.createElement("i");
        icon.className = open ? "bi bi-x-lg" : "bi bi-key";
        edit.prepend(icon);
        transition(open, animate);
    }
    edit.addEventListener("click", () => toggle(changePasswordForm.hidden, true));
    document.getElementById("settingsModal").addEventListener("hidden.bs.modal", () => toggle(false));
    document
        .querySelectorAll('[data-settings-tab]:not([data-settings-tab="security"])')
        .forEach((el) => el.addEventListener("click", () => toggle(false)));
    if (document.body.dataset.passwordError === "true") {
        toggle(true);
        if (changePasswordForm.dataset.error) showSettingsToast(changePasswordForm.dataset.error, "danger");
    }
    changePasswordForm.addEventListener("submit", (event) => {
        if (event.defaultPrevented) return;
        event.preventDefault();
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
            changePasswordForm.reset();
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
            panelTip(btn, label);
        });
    });
}
import { panelTip } from "../shared/panel_controls.js";

// Form doğrulamasını koru, tarayıcının açılır uyarısı yerine ilk hatayı bildir.
export function validateForm(form, scope = "settings") {
    const field = form.querySelector("input:invalid, select:invalid, textarea:invalid");
    if (!field) return true;
    const label = field.labels?.[0]?.textContent.trim() ||
        document.getElementById(field.getAttribute("aria-labelledby"))?.textContent.trim();
    let message = field.validationMessage;
    if (!field.validity.customError) {
        if (field.name === "username") message = "Kullanıcı adınızı girin.";
        else if (field.autocomplete === "current-password") message = "Şifrenizi girin.";
        else if (field.name === "card_last_4") message = "Kartın son 4 hanesini girin.";
        else if (field.validity.valueMissing) message = label ? `${label} alanını doldurun.` : "Bu alanı doldurun.";
        else if (field.validity.patternMismatch) message = `${label} için geçerli bir değer girin.`;
    }
    if (!field.hasAttribute("aria-invalid")) {
        field.setAttribute("aria-invalid", "true");
        const clear = () => {
            field.removeAttribute("aria-invalid");
            field.removeEventListener("input", clear);
            form.removeEventListener("reset", clear);
        };
        field.addEventListener("input", clear);
        form.addEventListener("reset", clear);
    }
    field.focus();
    showToast(scope, message, "danger");
    return false;
}

export function showToast(scope, message, type = "success", container = document.getElementById(scope + "ToastContainer")) {
    if (!container) return;
    const login = scope === "login";
    const success = type === "success";
    const element = document.createElement("div");
    element.className = `toast ${scope}-toast ${success ? "is-success" : "is-danger"}`;
    element.setAttribute("role", "status");
    element.setAttribute("aria-atomic", "true");

    const icon = document.createElement("i");
    icon.className = success ? "bi bi-check-circle-fill" : "bi bi-exclamation-circle-fill";
    icon.setAttribute("aria-hidden", "true");
    const title = document.createElement("strong");
    title.textContent = success ? "İşlem tamamlandı" : "İşlem tamamlanamadı";
    const body = document.createElement(login ? "span" : "div");
    body.textContent = message;
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = scope + "-toast-copy";
    copy.setAttribute("aria-label", "Bildirimi kopyala");
    copy.innerHTML = '<i class="bi bi-copy" aria-hidden="true"></i>';
    copy.dataset.bsToggle = "tooltip";
    copy.dataset.bsTitle = "Kopyala";
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(message);
            copy.firstElementChild.className = "bi bi-check2";
        } catch {
            copy.hidden = true;
        }
    });
    const close = document.createElement("button");
    close.type = "button";
    close.dataset.bsDismiss = "toast";
    close.setAttribute("aria-label", "Kapat");
    const content = document.createElement("div");
    if (login) {
        close.className = "login-toast-close";
        close.innerHTML = '<i class="bi bi-x-lg" aria-hidden="true"></i>';
        content.append(title, body);
        element.append(icon, content, copy, close);
    } else {
        close.className = "btn-close btn-close-white";
        content.className = "toast-header";
        icon.classList.add("me-2");
        title.className = "me-auto";
        body.className = "toast-body";
        content.append(icon, title, copy, close);
        element.append(content, body);
    }
    const progress = document.createElement("span");
    progress.className = "toast-progress";
    progress.setAttribute("aria-hidden", "true");
    element.append(progress);

    while (container.childElementCount >= 3) {
        const oldest = container.firstElementChild;
        bootstrap.Tooltip.getInstance(oldest.querySelector('[data-bs-toggle="tooltip"]'))?.dispose();
        oldest.remove();
    }
    container.append(element);
    bootstrap.Tooltip.getOrCreateInstance(copy, { customClass: "app-tooltip", animation: false });
    const toast = bootstrap.Toast.getOrCreateInstance(element, { autohide: false });
    const duration = 3000;
    progress.style.animationDuration = duration + "ms";
    const timer = window.setTimeout(() => toast.hide(), duration);
    element.addEventListener(
        "hide.bs.toast",
        () => {
            window.clearTimeout(timer);
            close.disabled = true;
        },
        { once: true },
    );
    element.addEventListener(
        "hidden.bs.toast",
        () => {
            bootstrap.Tooltip.getInstance(copy)?.dispose();
            toast.dispose();
            element.remove();
        },
        { once: true },
    );
    toast.show();
}

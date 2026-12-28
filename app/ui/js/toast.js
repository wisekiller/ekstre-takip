export function showToast(scope, message, type = "success", undo) {
    const container = document.getElementById(scope + "ToastContainer");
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
        if (undo) {
            const action = document.createElement("button");
            action.type = "button";
            action.className = "btn btn-sm btn-modal-cancel ms-2";
            action.textContent = "Geri al";
            action.addEventListener("click", () => {
                action.disabled = true;
                toast.hide();
                undo();
            }, { once: true });
            body.append(action);
        }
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
    const duration = undo ? 8000 : 3000;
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

import { showToast } from "../toast.js?v=130";

function showAppFeedback(message, title = "İşlem tamamlanamadı", type = "error") {
    const modalElement = document.getElementById("appFeedbackModal");
    if (!modalElement) return;
    const titleElement = document.querySelector("#appFeedbackTitle span");
    const icon = document.getElementById("appFeedbackIcon");
    const body = document.getElementById("appFeedbackMessage");
    if (titleElement) titleElement.textContent = title;
    if (body) {
        body.textContent = String(message || "Beklenmeyen bir hata oluştu.");
        body.classList.toggle("is-success", type === "success");
    }
    if (icon) {
        icon.className = `bi ${type === "success" ? "bi-check-circle text-success" : "bi-exclamation-triangle text-warning"} me-2`;
    }
    modalElement.addEventListener(
        "shown.bs.modal",
        () => {
            modalElement.style.zIndex = "1200";
            const backdrops = document.querySelectorAll(".modal-backdrop");
            if (backdrops.length) backdrops[backdrops.length - 1].style.zIndex = "1190";
        },
        { once: true },
    );
    bootstrap.Modal.getOrCreateInstance(modalElement).show();
}

function setButtonLoading(button, loading, label = "İşleniyor...") {
    if (!button) return;
    if (loading) {
        if (!button.dataset.originalHtml) button.dataset.originalHtml = button.innerHTML;
        button.disabled = true;
        button.innerHTML = `<span class="spinner-border spinner-border-sm" aria-hidden="true"></span><span>${label}</span>`;
    } else {
        button.disabled = false;
        if (button.dataset.originalHtml) {
            button.innerHTML = button.dataset.originalHtml;
            delete button.dataset.originalHtml;
        }
    }
}

function setListMessage(container, message, loading = false, type = "neutral") {
    container.replaceChildren();
    const row = document.createElement("div");
    row.className = type === "error" ? "alert alert-danger app-inline-alert mb-0" : "scan-empty";
    if (loading)
        row.innerHTML = '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>';
    else if (type === "error")
        row.innerHTML = '<i class="bi bi-exclamation-circle me-2" aria-hidden="true"></i>';
    row.append(document.createTextNode(message));
    container.appendChild(row);
}

function showSettingsToast(message, type, undo) {
    showToast("settings", message, type, undo);
}

export { setButtonLoading, setListMessage, showAppFeedback, showSettingsToast };

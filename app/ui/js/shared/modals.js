import { apiRequest } from "../api.js";
import { setButtonLoading, showAppFeedback, showSettingsToast } from "./feedback.js";
import { redirectWithFlash, saveScrollPosition } from "../navigation.js";
import {
    appendElapsedTime,
    createCompletionButton,
    renderMailScanProgress,
    renderResultItems,
    startAndWait,
    renderDeferredJobStatus,
} from "../dashboard/jobs.js";

export function initializeModalFocus() {
    const openModals = new Set();
    document.querySelectorAll(".modal").forEach((modal, index) => {
        const title = modal.querySelector(".modal-title");
        if (!title) return;
        if (!title.id) title.id = `modalTitle-${modal.id || index}`;
        modal.setAttribute("aria-labelledby", title.id);
        modal.addEventListener("show.bs.modal", (event) => {
            modal._returnFocus =
                event.relatedTarget instanceof HTMLElement ? event.relatedTarget : document.activeElement;
        });
        modal.addEventListener("shown.bs.modal", () => {
            openModals.add(modal);
            if (!modal.contains(document.activeElement)) modal.focus();
        });
        modal.addEventListener("hidden.bs.modal", () => {
            openModals.delete(modal);
            const trigger = modal._returnFocus;
            if (!(trigger instanceof HTMLElement) || !document.contains(trigger)) return;
            // A menu item is hidden as soon as its modal opens.
            const target = trigger.getClientRects().length
                ? trigger
                : trigger.closest(".dropdown")?.querySelector('[data-bs-toggle="dropdown"]');
            target?.focus();
        });
    });
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Tab" || event.defaultPrevented || !openModals.size) return;
        if (event.target.closest("dialog[open]")) return;
        const modal = Array.from(openModals).at(-1);
        // Bootstrap's focus trap can be disabled for stacked settings dialogs.
        const tabbable = Array.from(
            modal.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex]"),
        ).filter(
            (element) =>
                element.tabIndex >= 0 &&
                !element.matches(":disabled") &&
                element.getClientRects().length &&
                getComputedStyle(element).visibility === "visible",
        );
        const active = tabbable.indexOf(document.activeElement);
        if (active !== -1 && (event.shiftKey ? active > 0 : active < tabbable.length - 1)) return;
        event.preventDefault();
        (tabbable.at(event.shiftKey ? -1 : 0) || modal).focus();
    });
}

export function configureNestedModal(element, zIndex, backdropZ) {
    element?.addEventListener("shown.bs.modal", () => {
        element.style.zIndex = String(zIndex);
        const backdrops = document.querySelectorAll(".modal-backdrop");
        if (backdrops.length) backdrops[backdrops.length - 1].style.zIndex = String(backdropZ);
    });
    element?.addEventListener("hidden.bs.modal", () => {
        if (document.querySelector(".modal.show")) document.body.classList.add("modal-open");
    });
}

// Aynı panel yeniden açılmışsa eski işin yanıtını yeni forma yazma.
export function watchDismissal(modal) {
    let dismissed = false;
    modal.addEventListener(
        "hide.bs.modal",
        () => {
            dismissed = true;
        },
        { once: true },
    );
    return () => dismissed;
}

export function finishImport(container, button) {
    const review = container.querySelector(".result-needs-review");
    if (review) button.textContent = "Kontrol edilecekleri göster";
    button.onclick = () => {
        if (review) {
            sessionStorage.removeItem("krediEkstreScrollPosition");
            window.history.replaceState(null, "", "#reviewStatements");
        } else saveScrollPosition();
        window.location.reload();
    };
}

export function initializeConfirmModal() {
    let pendingForm = null;
    const confirmModalEl = document.getElementById("confirmModal");
    const confirmModalInstance = confirmModalEl ? bootstrap.Modal.getOrCreateInstance(confirmModalEl) : null;
    confirmModalEl?.addEventListener("shown.bs.modal", () => {
        const backdrops = document.querySelectorAll(".modal-backdrop");
        if (backdrops.length) backdrops[backdrops.length - 1].style.zIndex = "1080";
    });
    const submitBtn = document.getElementById("confirmModalSubmitBtn");
    const cancelBtn = document.getElementById("confirmModalCancelBtn");
    const closeBtn = document.getElementById("confirmModalCloseBtn");
    const titleEl = document.getElementById("confirmModalTitle");
    const bodyEl = document.getElementById("confirmModalBody");
    const footerEl = document.getElementById("confirmModalFooter");
    function resetConfirmModal() {
        if (submitBtn) {
            setButtonLoading(submitBtn, false);
            submitBtn.style.display = "";
            submitBtn.className = "btn btn-modal-submit";
        }
        if (closeBtn) closeBtn.style.display = "";
        if (cancelBtn) {
            cancelBtn.onclick = null;
            cancelBtn.setAttribute("data-bs-dismiss", "modal");
            cancelBtn.textContent = "Vazgeç";
            cancelBtn.className = "btn btn-modal-cancel";
            cancelBtn.disabled = false;
            cancelBtn.style.display = "";
        }
        const existingDoneBtn = document.getElementById("scanDoneBtn");
        if (existingDoneBtn) existingDoneBtn.remove();
    }
    submitBtn?.addEventListener("click", runAction);
    async function runAction() {
        if (!pendingForm) return;
        const dismissed = watchDismissal(confirmModalEl);
        if (pendingForm.dataset.showLoading === "true") {
            confirmModalEl.focus({ preventScroll: true });

            if (submitBtn) submitBtn.style.display = "none";
            if (closeBtn) closeBtn.style.display = "none";
            let scanJobId = null;
            if (cancelBtn) {
                cancelBtn.style.display = "";
                cancelBtn.disabled = true;
                cancelBtn.innerHTML = '<i class="bi bi-stop-circle me-1"></i><span>Taramayı durdur</span>';
                cancelBtn.removeAttribute("data-bs-dismiss");
                cancelBtn.onclick = async () => {
                    if (!scanJobId) return;
                    cancelBtn.disabled = true;
                    cancelBtn.innerHTML =
                        '<i class="bi bi-stop-circle-fill me-1"></i><span>Durduruluyor...</span>';
                    try {
                        await apiRequest(
                            `/jobs/${encodeURIComponent(scanJobId)}/cancel`,
                            { method: "POST" },
                            "İptal isteği gönderilemedi.",
                        );
                    } catch {
                        if (dismissed()) return;
                        cancelBtn.disabled = false;
                        cancelBtn.innerHTML =
                            '<i class="bi bi-stop-circle me-1"></i><span>Taramayı durdur</span>';
                        showAppFeedback("İptal isteği gönderilemedi.");
                    }
                };
            }
            if (titleEl)
                titleEl.innerHTML =
                    '<i class="bi bi-envelope-arrow-down me-2" aria-hidden="true"></i><span>Mail Taraması Yapılıyor</span>';
            renderMailScanProgress(bodyEl, { status: "queued" });
            const scanStartedAt = performance.now();
            try {
                let data,
                    cancelled = false;
                try {
                    data = await startAndWait(
                        pendingForm,
                        (id) => {
                            scanJobId = id;
                            if (cancelBtn && !dismissed()) cancelBtn.disabled = false;
                        },
                        null,
                        (status) => {
                            if (dismissed()) return;
                            if (status.status === "deferred") renderDeferredJobStatus(bodyEl, status);
                            else renderMailScanProgress(bodyEl, status);
                        },
                    );
                } catch (error) {
                    if (!error.cancelled) throw error;
                    cancelled = true;
                    data = {
                        result_items: [
                            {
                                status: "error",
                                bank_name: "Tarama iptal edildi",
                                message: "Tarama durduruldu. Daha önce eklenen ekstreler korundu.",
                            },
                        ],
                    };
                }
                if (dismissed())
                    return showSettingsToast(
                        cancelled ? "Mail taraması durduruldu." : "Mail taraması tamamlandı.",
                    );
                if (cancelBtn) cancelBtn.style.display = "none";
                if (titleEl) {
                    titleEl.querySelector("i").className =
                        `bi ${cancelled ? "bi-stop-circle" : "bi-envelope-check"} me-2`;
                    titleEl.querySelector("span").textContent = cancelled
                        ? "Mail Taraması İptal Edildi"
                        : "Mail Taraması Tamamlandı";
                }
                renderResultItems(bodyEl, data.result_items || [], "Yeni ekstre bulunamadı.");
                appendElapsedTime(bodyEl, scanStartedAt);
                const done = createCompletionButton("scanDoneBtn", null);
                finishImport(bodyEl, done);
                footerEl.appendChild(done);
            } catch (error) {
                if (error.code === "JOB_CONTINUES" && !dismissed()) {
                    bodyEl.textContent = error.message;
                    const resume = createCompletionButton("scanDoneBtn", () => window.location.reload());
                    resume.textContent = "İzlemeye devam et";
                    footerEl.appendChild(resume);
                    return;
                }
                if (dismissed())
                    return showSettingsToast(error.message || "Mail taraması tamamlanamadı.", "danger");
                if (cancelBtn) cancelBtn.style.display = "none";
                if (titleEl)
                    titleEl.innerHTML = `<i class="bi bi-exclamation-triangle me-2 text-warning"></i>Mail Taraması Tamamlanamadı`;
                renderResultItems(
                    bodyEl,
                    [
                        {
                            status: "error",
                            bank_name: "Mail tarama hatası",
                            message: error.message || "Mail taraması sırasında bir hata oluştu.",
                        },
                    ],
                    "",
                );
                appendElapsedTime(bodyEl, scanStartedAt);
                footerEl.appendChild(
                    createCompletionButton("scanDoneBtn", () => {
                        saveScrollPosition();
                        window.location.reload();
                    }),
                );
            }
        } else if (new URL(pendingForm.action, window.location.href).pathname.startsWith("/delete/")) {
            const form = pendingForm;

            setButtonLoading(submitBtn, true, "Siliniyor...");
            try {
                const data = await apiRequest(
                    form.action,
                    {
                        method: "POST",
                        body: new FormData(form),
                        headers: { "X-Requested-With": "XMLHttpRequest" },
                    },
                    "Ekstre silinemedi.",
                );
                if (dismissed()) return showSettingsToast(data.message || "Ekstre silindi.");
                confirmModalInstance.hide();
                pendingForm = null;
                redirectWithFlash(
                    data.redirect || "/",
                    data.message || "Ekstre başarıyla silindi.",
                    "success",
                );
            } catch (error) {
                if (!dismissed()) confirmModalInstance.hide();
                showSettingsToast(error.message || "Ekstre silinemedi.", "danger");
            } finally {
                if (!dismissed()) setButtonLoading(submitBtn, false);
            }
        } else {
            saveScrollPosition();
            pendingForm.dataset.confirmed = "true";
            confirmModalInstance.hide();
            pendingForm.submit();
        }
    }
    document.addEventListener("submit", (e) => {
        const form = e.target;
        const confirmMsg = form.dataset.confirm;
        const isMailScan = form.id === "scanForm";
        if ((isMailScan || confirmMsg) && form.dataset.confirmed !== "true") {
            e.preventDefault();
            if (confirmModalEl.classList.contains("show")) return;
            pendingForm = form;
            resetConfirmModal();
            if (isMailScan) {
                submitBtn.style.display = "none";
                confirmModalInstance.show();
                runAction();
                return;
            }
            const title = form.dataset.confirmTitle || "İşlem Onayı";
            const btnText = form.dataset.confirmBtn || "Onayla";
            const isDestructive = form.dataset.confirmBtnClass === "btn-danger";

            if (titleEl) {
                const icon = document.createElement("i");
                icon.className = `bi ${form.dataset.showLoading === "true" ? "bi-envelope-check" : "bi-question-circle"} me-2`;
                icon.setAttribute("aria-hidden", "true");
                titleEl.replaceChildren(icon, document.createTextNode(title));
            }
            if (bodyEl) bodyEl.textContent = confirmMsg;
            if (submitBtn) {
                submitBtn.className = `btn ${isDestructive ? "btn-modal-danger" : "btn-modal-submit"}`;
                submitBtn.textContent = btnText;
            }
            confirmModalInstance.show();
        } else if (form.method.toLowerCase() === "post" && !form.dataset.confirm) saveScrollPosition();
    });
}

import { resetOnRelease } from "./dashboard/panel_controls.js?v=142";
import { initializeModalFocus } from "./dashboard/modals.js?v=140c";
import { initializeReviewForms } from "./dashboard/review.js?v=130";
import { initializeStatementEditor } from "./dashboard/statement_edit.js?v=130";
import { initializeHistory } from "./dashboard/history.js?v=143";
import { initializeLogs } from "./dashboard/logs.js?v=143";
import { apiRequest } from "./api.js?v=20261225-10";
import { initializeAccountSettings } from "./dashboard/account_settings.js?v=143";
import { setButtonLoading, showAppFeedback, showSettingsToast } from "./dashboard/feedback.js?v=132c";
import {
    ACTIVE_JOB_STORAGE_KEY,
    appendElapsedTime,
    createCompletionButton,
    rememberActiveJob,
    renderDeferredJobStatus,
    renderJobProgress,
    renderMailScanProgress,
    renderResultItems,
    startAndWait,
    waitForJob,
} from "./dashboard/jobs.js?v=130";
import { redirectWithFlash, saveScrollPosition } from "./dashboard/navigation.js?v=20261225-10";
import { initializeSettings } from "./dashboard/settings.js?v=143";
import {
    initializeSearch,
    paymentTooltip,
    sortTable,
    initializePrivacy,
} from "./dashboard/statements.js?v=131";
import { initializeCardHistory } from "./dashboard/card_history.js?v=20261226-2";
import { initializeTelegramChat } from "./dashboard/telegram.js?v=20261225-10";

// Aynı panel yeniden açılmışsa eski işin yanıtını yeni forma yazma.
function watchDismissal(modal) {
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
document.addEventListener("DOMContentLoaded", () => {
    // Bootstrap pencere ayarlarını ilk oluşturulduğunda okur.
    document.querySelectorAll('.modal[data-bs-backdrop="static"]').forEach((modal) => {
        modal.dataset.bsKeyboard = "false";
    });
    try {
        const savedJob = JSON.parse(sessionStorage.getItem(ACTIVE_JOB_STORAGE_KEY) || "null");
        if (savedJob?.jobId) {
            waitForJob(savedJob.jobId)
                .then(() => {
                    redirectWithFlash(
                        "/",
                        `${savedJob.kind === "mail-scan" ? "Mail taraması" : "Ekstre yükleme"} tamamlandı.`,
                        "success",
                        true,
                    );
                })
                .catch((error) => {
                    if (error.code !== "JOB_CONTINUES")
                        showAppFeedback(error.message || "Arka plan işi tamamlanamadı.");
                });
        }
    } catch {
        sessionStorage.removeItem(ACTIVE_JOB_STORAGE_KEY);
    }
    const firstYear = document.body.dataset.firstYear || "";
    const selectedYear = document.body.dataset.selectedYear || "";
    if (document.body.dataset.selectedYearInvalid === "true" && firstYear && firstYear !== selectedYear) {
        window.location.replace(`/?year=${encodeURIComponent(firstYear)}`);
        return;
    }
    const savedPos = sessionStorage.getItem("krediEkstreScrollPosition");
    if (savedPos !== null) {
        sessionStorage.removeItem("krediEkstreScrollPosition");
        requestAnimationFrame(() => window.scrollTo(0, parseInt(savedPos, 10) || 0));
    }
    let dashboardState = document.querySelector('meta[name="dashboard-state"]')?.content || "";
    let updatingPayment = false;
    async function changePayment(form, paid, expected) {
        if (updatingPayment) return showSettingsToast("Önceki ödeme işlemi sürüyor. Lütfen tekrar deneyin.", "danger");
        if (!expected || expected !== dashboardState)
            return showSettingsToast("Kayıtlar değişti. Lütfen sayfayı yenileyin.", "danger");
        updatingPayment = true;
        const button = form.querySelector("button");
        button.disabled = true;
        const data = new FormData(form);
        data.set("is_paid", String(paid));
        data.set("revision", expected);
        try {
            const result = await apiRequest(form.action, { method: "POST", body: data });
            if (!result.signature) throw new Error("Ödeme durumu alınamadı. Sayfayı yenileyin.");
            dashboardState = result.signature;
            form.elements.is_paid.value = String(!paid);
            form.closest("td").dataset.sort = paid ? "1" : "0";
            button.classList.toggle("btn-paid", paid);
            button.classList.toggle("btn-unpaid", !paid);
            const icon = document.createElement("i");
            icon.className = paid ? "bi bi-check-circle-fill" : "bi bi-exclamation-triangle-fill";
            const label = paid ? "Ödendi" : "Ödenmedi";
            button.replaceChildren(icon, label);
            showSettingsToast(form.dataset.label + " · " + label);
        } catch (error) {
            showSettingsToast(error.message, "danger");
        } finally {
            updatingPayment = button.disabled = false;
        }
    }
    document.querySelectorAll("[data-payment-toggle]").forEach(form => {
        form.addEventListener("submit", event => {
            event.preventDefault();
            event.stopPropagation();
            changePayment(form, form.elements.is_paid.value === "true", dashboardState);
        });
    });
    const searchInput = document.getElementById("statementSearch");
    initializeSearch(searchInput);
    if (location.hash === "#reviewStatements") {
        const review = document.getElementById("reviewStatements");
        review?.querySelector('.month-toggle[aria-expanded="false"]')?.click();
        review?.scrollIntoView();
        window.history.replaceState(null, "", location.pathname + location.search);
    }
    initializeCardHistory();
    const refreshDashboardWhenIdle = async () => {
        if (document.hidden || updatingPayment) return;
        const before = dashboardState;
        try {
            const data = await apiRequest(
                "/dashboard-state",
                { method: "GET", cache: "no-store" },
                "Dashboard durumu alınamadı.",
            );
            if (updatingPayment || dashboardState !== before) return;
            if (!dashboardState) {
                dashboardState = data.signature || "";
                return;
            }
            const hasDraft = Boolean(
                document.getElementById("telegramChatInput")?.value.trim() || searchInput?.value.trim(),
            );
            if (
                data.signature &&
                data.signature !== dashboardState &&
                !hasDraft &&
                !document.querySelector(".modal.show")
            ) {
                saveScrollPosition();
                window.location.reload();
            }
        } catch {
            /* Geçici bağlantı hatasında sonraki yenilemeyi bekle. */
        }
    };
    window.setInterval(refreshDashboardWhenIdle, 10000);
    initializeConfirmModal();
    const hideTip = (event) => bootstrap.Tooltip.getInstance(event.currentTarget)?.hide();
    const setupTooltips = (root = document) =>
        (Array.isArray(root)
            ? root
            : root.querySelectorAll('[data-bs-toggle="tooltip"],[data-panel-tooltip]')
        ).forEach((element) => {
            bootstrap.Tooltip.getInstance(element)?.dispose();
            const content = element.querySelector(".month-payment-tooltip-template")?.content
                .firstElementChild;
            // Satır yeniden çizildiğinde Bootstrap, kaldırılmış ipucunda geçiş bitişi beklememeli.
            const options = {
                trigger: "hover focus",
                container: "body",
                customClass: "app-tooltip",
                animation: root === document,
            };
            const hoverOnly = element.matches("#notificationButton, #privacyToggle");
            if (hoverOnly || element.closest(".owner-cell")) options.trigger = "hover";
            if (element.id === "privacyToggle") {
                options.title = () =>
                    element.getAttribute("aria-pressed") === "true"
                        ? "Hassas bilgileri göster"
                        : "Hassas bilgileri gizle";
                options.customClass += " privacy-tooltip";
            }
            if (element.classList.contains("source-mark")) options.customClass += " source-tooltip";
            if (content)
                Object.assign(options, {
                    html: true,
                    title: () => paymentTooltip(element, content),
                    customClass: "app-tooltip month-payment-tooltip",
                });
            bootstrap.Tooltip.getOrCreateInstance(element, options);
            if (hoverOnly || element.matches(".filter-toolbar .filter-reset")) {
                element.addEventListener("pointerdown", hideTip);
                resetOnRelease(element);
                element.addEventListener("show.bs.tooltip", event => {
                    if (element.matches(":active, .is-released")) event.preventDefault();
                });
            }
            element.addEventListener("click", hideTip);
        });
    setupTooltips();
    document
        .querySelectorAll(".year-filter-wrap .dropdown-item")
        .forEach((item) => item.addEventListener("click", saveScrollPosition));
    document.querySelectorAll("th.sortable[data-sort-index]").forEach((header) => {
        const activate = () => sortTable(header, Number(header.dataset.sortIndex), header.dataset.sortType);
        header.addEventListener("click", activate);
        header.addEventListener("keydown", (event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            activate();
        });
    });
    initializeModalFocus();
    const cardStatusModal = document.getElementById("cardStatusModal");
    const cardStatusForm = document.getElementById("cardStatusForm");
    const cardClosureModeField = document.getElementById("cardClosureModeField");
    const replacementCardField = document.getElementById("replacementCardField");
    const replacementCardLast4 = document.getElementById("replacementCardLast4");
    const cardStatusSubmit = cardStatusForm?.querySelector('button[type="submit"]');
    const updateCardClosureMode = () => {
        const closing = !cardClosureModeField.disabled;
        const transferring =
            closing && cardStatusForm.elements.namedItem("closure_mode").value === "transfer";
        replacementCardField.hidden = !transferring;
        replacementCardLast4.disabled = !transferring;
        cardStatusSubmit.textContent = transferring
            ? "Yeni karta aktar"
            : closing
              ? "Kartı kapat"
              : "Kartı yeniden aç";
    };
    cardStatusModal?.addEventListener("show.bs.modal", (event) => {
        const trigger = event.relatedTarget;
        if (!trigger?.dataset.cardStatusUrl) {
            event.preventDefault();
            return;
        }
        const closing = trigger.dataset.cardAction === "close";
        const actionLabel = closing ? "Kartı kapat" : "Kartı yeniden aç";
        cardStatusForm.reset();
        cardStatusForm.setAttribute("action", trigger.dataset.cardStatusUrl);
        cardStatusForm.elements.namedItem("action").value = trigger.dataset.cardAction;
        document.querySelector("#cardStatusTitle span").textContent = actionLabel;
        document.getElementById("cardStatusLabel").textContent = trigger.dataset.cardLabel;
        cardClosureModeField.hidden = !closing;
        cardClosureModeField.disabled = !closing;
        updateCardClosureMode();
        cardStatusSubmit.disabled = false;
    });
    cardClosureModeField?.addEventListener("change", updateCardClosureMode);
    cardStatusForm?.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (cardStatusSubmit.disabled) return;
        setButtonLoading(cardStatusSubmit, true, "Kaydediliyor...");
        try {
            const data = await apiRequest(
                cardStatusForm.getAttribute("action"),
                {
                    method: "POST",
                    body: new FormData(cardStatusForm),
                    headers: { "X-Requested-With": "XMLHttpRequest" },
                },
                "Kart durumu güncellenemedi.",
            );
            redirectWithFlash(data.redirect, data.message, "success");
        } catch (error) {
            showSettingsToast(error.message || "Kart durumu güncellenemedi.", "danger");
            setButtonLoading(cardStatusSubmit, false);
        }
    });
    initializeReviewForms();
    initializeStatementEditor();
    let diskUsageLoadingPromise = null;
    const loadDiskUsage = async () => {
        if (diskUsageLoadingPromise) return diskUsageLoadingPromise;
        const loading = document.getElementById("diskUsageLoading");
        const content = document.getElementById("diskUsageContent");
        const error = document.getElementById("diskUsageError");
        if (!loading || !content || !error) return;
        loading.classList.remove("d-none");
        content.classList.add("d-none");
        error.classList.add("d-none");
        const formatBytes = (bytes) => {
            if (!Number.isFinite(bytes) || bytes < 0) return "-";
            const units = ["B", "KB", "MB", "GB", "TB"];
            let value = bytes,
                index = 0;
            while (value >= 1024 && index < units.length - 1) {
                value /= 1024;
                index++;
            }
            return `${value.toLocaleString("tr-TR", { maximumFractionDigits: index >= 3 ? 1 : 0 })} ${units[index]}`;
        };
        diskUsageLoadingPromise = (async () => {
            try {
                const data = await apiRequest(
                    "/disk-usage",
                    { method: "GET", headers: { "Accept": "application/json" }, cache: "no-store" },
                    "Disk bilgisi alınamadı.",
                );
                document.getElementById("diskUsed").textContent = formatBytes(data.used);
                document.getElementById("diskFree").textContent = formatBytes(data.free);
                document.getElementById("diskTotal").textContent = formatBytes(data.total);
                document.getElementById("applicationSize").textContent =
                    data.application_size == null ? "Bilgi alınamadı" : formatBytes(data.application_size);
                document.getElementById("databaseSize").textContent = formatBytes(data.database_size);
                document.getElementById("uploadsSize").textContent = formatBytes(data.uploads_size);
                document.getElementById("uploadsPdfCount").textContent = Number(
                    data.uploads_pdf_count || 0,
                ).toLocaleString("tr-TR");
                const logs = data.logs;
                document.getElementById("diskLogsSize").textContent = logs
                    ? formatBytes(logs.active + logs.compressed) + " / " + formatBytes(logs.limit)
                    : "Bilgi alınamadı";
                const logoSize = data.accounts.reduce((total, account) => total + account.logo_size, 0);
                document.getElementById("diskLogoSize").textContent = formatBytes(logoSize);
                const accountRows = document.getElementById("diskAccountRows");
                const headers = accountRows.closest("table").tHead.rows[0].cells;
                accountRows.replaceChildren();
                for (const account of data.accounts) {
                    const row = document.createElement("tr");
                    const name = document.createElement("th");
                    name.scope = "row";
                    const icon = document.createElement("i");
                    icon.className = "bi bi-person-circle me-2 text-muted";
                    icon.setAttribute("aria-hidden", "true");
                    name.append(icon, account.username);
                    row.append(name);
                    for (const value of [
                        account.uploads_pdf_count.toLocaleString("tr-TR"),
                        formatBytes(account.uploads_size),
                        formatBytes(account.logo_size),
                        formatBytes(account.database_size),
                    ]) {
                        const cell = document.createElement("td");
                        cell.dataset.label = headers[row.cells.length].textContent;
                        cell.textContent = value;
                        row.append(cell);
                    }
                    accountRows.append(row);
                }
                document.getElementById("diskPath").textContent = data.path || "-";
                const percent = Math.min(100, Math.max(0, Number(data.used_percent) || 0));
                document.getElementById("diskUsagePercent").textContent =
                    `%${percent.toLocaleString("tr-TR")}`;
                const ring = document.getElementById("diskUsageRing");
                ring.setAttribute("aria-valuenow", String(percent));
                const arc = ring.querySelector(".disk-arc");
                arc.setAttribute("stroke-dashoffset", String(100 - percent));
                arc.classList.toggle("disk-warning", percent >= 75 && percent < 90);
                arc.classList.toggle("disk-danger", percent >= 90);
                loading.classList.add("d-none");
                content.classList.remove("d-none");
            } catch (fetchError) {
                console.error(fetchError);
                loading.classList.add("d-none");
                document.getElementById("diskUsageErrorText").textContent =
                    fetchError.message || "Disk bilgileri alınamadı.";
                error.classList.remove("d-none");
            } finally {
                diskUsageLoadingPromise = null;
            }
        })();
        return diskUsageLoadingPromise;
    };
    const delayedMailModals = Array.from(document.querySelectorAll('[id^="delayedMailModal-"]'));
    delayedMailModals.forEach((modal) => {
        modal.addEventListener("shown.bs.modal", () => {
            const warningItems = Array.from(modal.querySelectorAll("[data-delayed-mail-warning-key]"));
            const warningKeys = warningItems.map((item) => item.dataset.delayedMailWarningKey);
            if (!warningKeys.length) return;
            const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
            apiRequest(
                "/delayed-mail-warnings/read",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/x-www-form-urlencoded" },
                    body: new URLSearchParams({
                        warning_keys: JSON.stringify(warningKeys),
                        csrf_token: csrfToken,
                    }),
                },
                "Gecikme uyarıları okundu olarak işaretlenemedi.",
            )
                .then(() => {
                    warningItems.forEach((item) => item.removeAttribute("data-delayed-mail-warning-key"));
                })
                .catch(console.error);
        });
    });
    const firstUnreadDelayedModal = delayedMailModals.find((modal) =>
        modal.querySelector("[data-delayed-mail-warning-key]"),
    );
    if (firstUnreadDelayedModal && !document.documentElement.hasAttribute("data-private"))
        bootstrap.Modal.getOrCreateInstance(firstUnreadDelayedModal).show();
    initializeHistory();
    initializeLogs();
    initializeUpload();
    const telegramChat = initializeTelegramChat();
    initializePrivacy(telegramChat.closeTelegramChat);
    const telegramPreferences = initializeSettings({ closeTelegramChat: telegramChat.closeTelegramChat, setupTooltips, loadDiskUsage });
    initializeAccountSettings(telegramPreferences);
});
(() => {
    let lastActivitySent = 0;
    const touch = (event) => {
        if (
            !event.isTrusted ||
            document.visibilityState !== "visible" ||
            Date.now() - lastActivitySent < 60000
        )
            return;
        lastActivitySent = Date.now();
        apiRequest("/session/activity", { method: "POST" }, "Oturum etkinliği güncellenemedi.").catch(
            () => {},
        );
    };
    ["pointerdown", "keydown", "wheel", "touchstart"].forEach((name) =>
        document.addEventListener(name, touch, { passive: true }),
    );
})();

function finishImport(container, button) {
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

function initializeConfirmModal() {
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

function initializeUpload() {
    const uploadForm = document.getElementById("uploadForm");
    if (!uploadForm) return;
    const uploadModal = document.getElementById("uploadModal");
    const submitBtn = document.getElementById("uploadSubmitBtn");
    const cancelBtn = document.getElementById("uploadCancelBtn");
    const abortBtn = document.getElementById("uploadAbortBtn");
    const closeBtn = document.querySelector("#uploadModal .btn-close");
    const picker = document.getElementById("uploadPicker");
    const progressContainer = document.getElementById("uploadProgress");
    const fileInput = document.getElementById("fileInput");
    const uploadFileName = document.getElementById("uploadFileName");
    const dropZone = picker.querySelector(".upload-file-picker");
    const uploadError = document.getElementById("uploadError");
    const emptyLabel = uploadFileName.textContent;
    const limit = Number(dropZone.dataset.limit);

    function resetFile(error = "") {
        fileInput.value = "";
        submitBtn.disabled = true;
        uploadFileName.textContent = emptyLabel;
        uploadError.textContent = error;
        uploadError.hidden = !error;
        dropZone.classList.remove("has-file", "dragging");
    }

    async function validateFile() {
        submitBtn.disabled = true;
        const file = fileInput.files[0];
        if (!file) return resetFile();
        if (!/\.pdf$/i.test(file.name) || !["", "application/pdf", "application/octet-stream"].includes(file.type)) {
            return resetFile("Yalnızca PDF dosyası yükleyebilirsiniz.");
        }
        if (file.size > limit * 1024 * 1024) return resetFile(`Dosya boyutu ${limit} MB sınırını aşıyor.`);
        try {
            const header = await file.slice(0, 1024).text();
            if (file !== fileInput.files[0]) return;
            if (!header.trimStart().startsWith("%PDF-")) return resetFile("Geçerli bir PDF dosyası seçin.");
        } catch {
            if (file === fileInput.files[0]) resetFile("Dosya okunamadı. Tekrar seçin.");
            return;
        }
        uploadFileName.textContent = file.name;
        uploadError.hidden = true;
        uploadError.textContent = "";
        dropZone.classList.add("has-file");
        submitBtn.disabled = false;
    }
    fileInput.addEventListener("change", validateFile);
    dropZone.addEventListener("dragover", (event) => {
        event.preventDefault();
        if (!fileInput.disabled) dropZone.classList.add("dragging");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragging"));
    uploadModal.addEventListener("dragover", (event) => event.preventDefault());
    uploadModal.addEventListener("drop", (event) => {
        event.preventDefault();
        dropZone.classList.remove("dragging");
        if (fileInput.disabled || picker.hidden || !dropZone.contains(event.target)) return;
        const files = event.dataTransfer.files;
        if (files.length !== 1) return resetFile("Her seferinde tek bir PDF dosyası bırakın.");
        fileInput.files = files;
        validateFile();
    });
    const progressMessages = {
        queuedMessage: "Yükleme sırasını bekliyor...",
        preparingMessage: "Ekstre yüklemeye hazırlanıyor...",
    };
    uploadForm.addEventListener("submit", async (event) => {
        event.preventDefault();

        if (submitBtn.disabled) return;

        const dismissed = watchDismissal(uploadModal);
        uploadModal.focus({ preventScroll: true });

        const uploadData = new FormData(uploadForm);
        fileInput.disabled = true;

        let activeJobId = null;
        const uploadStartedAt = performance.now();
        const hideAbortButton = () => {
            abortBtn.hidden = true;
            abortBtn.style.display = "none";
            abortBtn.onclick = null;
        };
        const showSubmitButton = () => {
            submitBtn.disabled = false;
            submitBtn.style.display = "";
        };
        const showCompletionButton = () => {
            hideAbortButton();
            showSubmitButton();
            submitBtn.type = "button";
            submitBtn.innerHTML = '<i class="bi bi-check2 me-1"></i><span>Tamam</span>';
            finishImport(progressContainer, submitBtn);
        };
        picker.hidden = true;
        progressContainer.hidden = false;
        renderJobProgress(progressContainer, { status: "queued" }, progressMessages);
        submitBtn.disabled = true;
        submitBtn.style.display = "none";
        closeBtn.style.display = "none";
        cancelBtn.style.display = "none";
        abortBtn.hidden = false;
        abortBtn.style.display = "inline-flex";
        abortBtn.disabled = true;
        abortBtn.innerHTML = '<i class="bi bi-stop-circle me-1"></i><span>Yüklemeyi durdur</span>';
        abortBtn.onclick = async () => {
            if (!activeJobId) return;
            abortBtn.disabled = true;
            abortBtn.innerHTML = '<i class="bi bi-x-circle-fill me-1"></i><span>İptal ediliyor...</span>';
            submitBtn.innerHTML =
                '<i class="bi bi-stop-circle me-1"></i><span>Yükleme durduruluyor...</span>';
            try {
                await apiRequest(
                    `/jobs/${encodeURIComponent(activeJobId)}/cancel`,
                    { method: "POST" },
                    "İşlem iptal edilemedi.",
                );
            } catch {
                if (dismissed()) return;
                abortBtn.disabled = false;
                abortBtn.innerHTML = '<i class="bi bi-stop-circle me-1"></i><span>Yüklemeyi durdur</span>';
                showAppFeedback("İşlem iptal edilemedi. Tekrar deneyin.");
            }
        };
        try {
            const result = await startAndWait(
                uploadForm,
                (jobId) => {
                    activeJobId = jobId;
                    if (!dismissed()) abortBtn.disabled = false;
                },
                uploadData,
                (status) => {
                    if (dismissed()) return;
                    if (status.status === "deferred") {
                        renderDeferredJobStatus(progressContainer, status);
                    } else renderJobProgress(progressContainer, status, progressMessages);
                },
            );
            if (dismissed()) return showSettingsToast("Ekstre yükleme tamamlandı.");
            renderResultItems(progressContainer, result.result_items || [], "Ekstre işlenemedi.");
            appendElapsedTime(progressContainer, uploadStartedAt);
            showCompletionButton();
        } catch (error) {
            if (dismissed()) return showSettingsToast(error.message || "Yükleme tamamlanamadı.", "danger");
            if (error.cancelled) {
                renderResultItems(
                    progressContainer,
                    [
                        {
                            status: "error",
                            bank_name: "İşlem iptal edildi",
                            message: "Yüklenen dosya ve bu işleme ait kayıtlar silindi.",
                        },
                    ],
                    "",
                );
                appendElapsedTime(progressContainer, uploadStartedAt);
                showCompletionButton();
            } else if (error.canRetry && error.jobId) {
                renderResultItems(
                    progressContainer,
                    [
                        {
                            status: "error",
                            bank_name: "Yükleme tamamlanamadı",
                            message: `${error.message} Dosya korunuyor; yeniden deneyebilirsiniz.`,
                        },
                    ],
                    "",
                );
                appendElapsedTime(progressContainer, uploadStartedAt);
                hideAbortButton();
                cancelBtn.style.display = "";
                closeBtn.style.display = "";
                fileInput.disabled = false;
                showSubmitButton();
                submitBtn.type = "button";
                submitBtn.innerHTML = '<i class="bi bi-arrow-clockwise me-1"></i><span>Yeniden Dene</span>';
                submitBtn.onclick = async () => {
                    setButtonLoading(submitBtn, true, "Kuyruğa alınıyor...");
                    try {
                        await apiRequest(
                            `/jobs/${encodeURIComponent(error.jobId)}/retry`,
                            { method: "POST" },
                            "Yükleme yeniden başlatılamadı.",
                        );
                        rememberActiveJob(error.jobId, "upload");
                        if (dismissed()) return;
                        window.location.reload();
                    } catch (retryError) {
                        if (!dismissed()) setButtonLoading(submitBtn, false);
                        showSettingsToast(retryError.message || "Yükleme yeniden başlatılamadı.", "danger");
                    }
                };
            } else {
                showAppFeedback(error.message || "Ekstre yüklenirken bir hata oluştu.");
                progressContainer.hidden = true;
                progressContainer.replaceChildren();
                picker.hidden = false;
                fileInput.disabled = false;
                showSubmitButton();
                cancelBtn.style.display = "";
                closeBtn.style.display = "";
                hideAbortButton();
                submitBtn.innerHTML = '<i class="bi bi-upload me-1"></i><span>Yükle</span>';
            }
        }
    });
    const resetUploadModal = () => {
        if (fileInput) {
            fileInput.value = "";
            fileInput.disabled = false;
        }
        resetFile();
        if (picker) picker.hidden = false;
        if (progressContainer) {
            progressContainer.hidden = true;
            progressContainer.replaceChildren();
        }
        if (submitBtn) {
            submitBtn.type = "submit";
            submitBtn.disabled = true;
            submitBtn.style.display = "";
            submitBtn.onclick = null;
            submitBtn.innerHTML = '<i class="bi bi-upload me-1"></i><span>Yükle</span>';
            delete submitBtn.dataset.originalHtml;
        }
        if (cancelBtn) cancelBtn.style.display = "";
        if (closeBtn) closeBtn.style.display = "";
        if (abortBtn) {
            abortBtn.hidden = true;
            abortBtn.style.display = "none";
            abortBtn.disabled = false;
            abortBtn.onclick = null;
        }
    };
    uploadModal?.addEventListener("hidden.bs.modal", resetUploadModal);
}

import { setupTimePicker } from "../shared/time_picker.js";
import { element, createSettingsPagination } from "../shared/panel_controls.js";
import { configureNestedModal } from "../shared/modals.js";
import { initializePasswordForm } from "./password.js";
import { initializeSecurity } from "./security.js";
import { initializeStatistics } from "../dashboard/statistics.js";
import { initializeBanks, initializeCardMappings } from "./banks.js";
import { apiRequest } from "../api.js";
import {
    setButtonLoading,
    setListMessage,
    showAppFeedback,
    showSettingsToast,
} from "../shared/feedback.js";
import { APP_FLASH_STORAGE_KEY } from "../navigation.js";
import { registerDraft, guardSettings } from "./drafts.js";
import { initializeStatementSettings } from "../statements/statements.js";

function initializeVersionPanel(modal) {
    const panel = document.getElementById("versionPanel");
    if (!panel) return;
    const status = panel.querySelector("span");
    const link = panel.querySelector("a");
    let request = 0;
    modal.addEventListener("show.bs.modal", async () => {
        const current = ++request;
        link.hidden = true;
        status.className = "text-body-secondary";
        const spinner = element("span", "spinner-border spinner-border-sm");
        spinner.setAttribute("aria-hidden", "true");
        status.replaceChildren(spinner, element("span", "visually-hidden", "Sürüm kontrol ediliyor"));
        try {
            const data = await apiRequest("/settings/version", { method: "POST", cache: "no-store" });
            if (current !== request) return;
            if (!data.current || data.failed) throw new Error();
            if (data.available) {
                status.textContent = "";
                link.textContent = "Yeni Güncelleme v" + data.latest;
                link.href = "https://github.com/wisekiller/ekstre-takip/releases/tag/v" + encodeURIComponent(data.latest);
                link.hidden = false;
            } else {
                status.className = "text-success";
                status.textContent = "v" + data.current + " Güncel";
            }
        } catch {
            if (current === request) status.textContent = "Sürüm kontrol edilemedi.";
        }
    });
}

export function initializeSettings({ closeTelegramChat, setupTooltips, loadDiskUsage }) {
    const settingsModal = document.getElementById("settingsModal");
    const settingsModalInstance = settingsModal
        ? bootstrap.Modal.getOrCreateInstance(settingsModal, { focus: false })
        : null;
    const loadStatistics = initializeStatistics();
    const loadSecurity = initializeSecurity(setupTooltips);

    const telegramChatEnabledSetting = document.getElementById("telegramChatEnabledSetting");
    const telegramNotificationsEnabledSetting = document.getElementById(
        "telegramNotificationsEnabledSetting",
    );
    const parameterSettingsLoading = document.getElementById("parameterSettingsLoading");
    const parameterSettingsContent = document.getElementById("parameterSettingsContent");
    const parameterSettingsError = document.getElementById("parameterSettingsError");
    const editableParameterList = document.getElementById("editableParameterList");
    const saveParameterSettingsBtn = document.getElementById("saveParameterSettingsBtn");
    const failedNotificationsToggle = document.getElementById("failedNotificationsToggle");
    const failedNotificationsModalElement = document.getElementById("failedNotificationsModal");
    const failedNotificationsModal = failedNotificationsModalElement
        ? bootstrap.Modal.getOrCreateInstance(failedNotificationsModalElement, { focus: false })
        : null;
    const failedNotificationsList = document.getElementById("failedNotificationsList");
    const failedNotificationsPagination = document.getElementById("failedNotificationsPagination");
    const failedSelectedCount = document.getElementById("failedSelectedCount");
    const retryFailedNotificationsBtn = document.getElementById("retryFailedNotificationsBtn");
    const deleteFailedNotificationsBtn = document.getElementById("deleteFailedNotificationsBtn");
    const retryTargetElement = document.getElementById("retryTargetModal");
    const confirmRetryTarget = document.getElementById("confirmRetryTarget");
    let pendingRetry = null;
    const failedNotificationDeleteModalElement = document.getElementById("failedNotificationDeleteModal");
    const failedNotificationDeleteModal = failedNotificationDeleteModalElement
        ? bootstrap.Modal.getOrCreateInstance(failedNotificationDeleteModalElement)
        : null;
    const confirmFailedNotificationDeleteBtn = document.getElementById("confirmFailedNotificationDeleteBtn");
    const settingsTabs = Array.from(document.querySelectorAll("[data-settings-tab]"));
    const settingsPanels = Array.from(document.querySelectorAll("[data-settings-panel]"));
    let savedTelegramChatEnabled = Boolean(telegramChatEnabledSetting?.checked);
    let savedTelegramNotificationsEnabled = Boolean(telegramNotificationsEnabledSetting?.checked);
    const reminders = document.getElementById("reminderDays");
    const days = () =>
        Array.from(reminders?.querySelectorAll("input:checked") || [], (input) => Number(input.value));
    let savedDays = days();
    function telegramChanges() {
        if (!reminders) return [];
        const changes = [];
        if (telegramChatEnabledSetting.checked !== savedTelegramChatEnabled) changes.push("Telegram sohbet balonu");
        if (telegramNotificationsEnabledSetting.checked !== savedTelegramNotificationsEnabled) changes.push("Telegram gönderim izni");
        if (String(days()) !== String(savedDays)) changes.push("Ödeme hatırlatma günleri");
        return changes;
    }
    const telegramDirty = () => telegramChanges().length > 0;
    const updateReminderControls = () => {
        if (reminders) reminders.disabled = !telegramNotificationsEnabledSetting.checked;
    };
    let parameterSettingsLoaded = false;
    let savedParameterValues = {};
    let parameterSnapshot;
    const selectedFailedNotifications = new Set();
    let failedNotificationKeys = [];
    let currentFailedPage = 1;
    let failedSelectAllCheckbox = null;
    let failedNotificationsLoaded = false;
    try {
        const flash = JSON.parse(sessionStorage.getItem(APP_FLASH_STORAGE_KEY) || "null");
        sessionStorage.removeItem(APP_FLASH_STORAGE_KEY);
        if (flash?.message) showSettingsToast(flash.message, flash.type || "success");
    } catch {
        sessionStorage.removeItem(APP_FLASH_STORAGE_KEY);
    }
    const parameterFieldNames = {
        MAIL_SCAN_TIME: "mail_scan_time",
        DUE_REMINDER_TIME: "due_reminder_time",
        DELAYED_MAIL_NOTIFICATION_TIME: "delayed_mail_notification_time",
    };
    const changedTimes = () => Array.from(
        editableParameterList?.querySelectorAll("[data-parameter-key]") || [],
    ).filter(input => input.value !== savedParameterValues[input.dataset.parameterKey]);
    const timesChanged = () => changedTimes().length > 0;
    const updateParameterSaveButton = () => {
        saveParameterSettingsBtn.disabled = !timesChanged();
    };
    const appendDefaultNote = (container, value) => {
        if (value == null || value === "") return;
        const note = document.createElement("em");
        note.textContent = `Varsayılan: ${value}`;
        container.append(note);
    };
    let features = JSON.parse(document.body.dataset.features || "{}");
    const renderParameterSettings = (data) => {
        for (const input of editableParameterList.querySelectorAll("[data-parameter-key]")) {
            bootstrap.Dropdown.getInstance(input)?.dispose();
        }
        editableParameterList.replaceChildren();
        savedParameterValues = {};
        parameterSnapshot = data;
        const editable = (data.editable || []).filter(
            (item) => !features.clocks || features.clocks.includes(item.key),
        );
        saveParameterSettingsBtn.parentElement.classList.toggle("d-none", !editable.length);
        if (!editable.length) {
            const note = document.createElement("p");
            note.className = "settings-empty-note";
            note.textContent = features.can_schedule === false
                ? "Görüntüleme yetkiniz yok. Lütfen yöneticinizle görüşün."
                : "Saat ayarları için kullanabileceğiniz bir entegrasyonu etkinleştirin.";
            editableParameterList.append(note);
        }
        editable.forEach((item) => {
            savedParameterValues[item.key] = item.value;
            const row = document.createElement("div");
            row.className = "parameter-row editable";
            const copy = document.createElement("span");
            copy.className = "parameter-copy";
            const title = document.createElement("strong");
            title.textContent = item.label;
            const description = document.createElement("small");
            description.textContent = item.description;
            copy.append(title, description);
            const controlWrap = document.createElement("div");
            controlWrap.className = "parameter-time-control-wrap";
            const input = document.createElement("button");
            input.type = "button";
            input.className = "parameter-time-control";
            input.value = item.value;
            input.dataset.parameterKey = item.key;
            controlWrap.append(input);
            setupTimePicker(input, item.label);
            input.addEventListener("change", updateParameterSaveButton);
            appendDefaultNote(controlWrap, item.default);
            row.append(copy, controlWrap);
            editableParameterList.appendChild(row);
        });
        (data.readonly || []).forEach((item) => {
            const row = document.createElement("div");
            row.className = "parameter-row readonly";
            const copy = document.createElement("span");
            copy.className = "parameter-copy";
            const title = document.createElement("strong");
            title.textContent = item.label;
            copy.append(title);
            const value = document.createElement("span");
            value.className = "parameter-value";
            value.textContent = item.value;
            row.append(copy, value);
            editableParameterList.appendChild(row);
        });
        updateParameterSaveButton();
    };
    const loadParameterSettings = async () => {
        if (parameterSettingsLoaded) return;
        parameterSettingsLoading.hidden = false;
        parameterSettingsContent.hidden = true;
        parameterSettingsError.hidden = true;
        try {
            const data = await apiRequest(
                "/settings/parameters",
                { method: "GET" },
                "Çalışma tercihleri yüklenemedi.",
            );
            renderParameterSettings(data);
            parameterSettingsLoaded = true;
            parameterSettingsLoading.hidden = true;
            parameterSettingsContent.hidden = false;
        } catch (error) {
            parameterSettingsLoading.hidden = true;
            parameterSettingsError.querySelector("span").textContent =
                error.message || "Çalışma tercihleri yüklenemedi.";
            parameterSettingsError.hidden = false;
        }
    };
    const activateSettingsTab = async (tabName) => {
        settingsTabs.forEach((item) => {
            const active = item.dataset.settingsTab === tabName;
            item.classList.toggle("active", active);
            item.setAttribute("aria-selected", String(active));
        });
        settingsPanels.forEach((panel) => {
            panel.hidden = panel.dataset.settingsPanel !== tabName;
        });
        if (tabName === "parameters") await loadParameterSettings();
        if (tabName === "storage") await loadDiskUsage();
        if (tabName === "statistics") await loadStatistics();
        if (tabName === "security") await loadSecurity();
    };
    settingsTabs.forEach((button) =>
        button.addEventListener("click", () => activateSettingsTab(button.dataset.settingsTab)),
    );
    const geminiSetup = document.getElementById("geminiSetup");
    const applyFeatures = (state) => {
        if (!state?.default_tab) return;
        document.body.dataset.features = JSON.stringify(state);
        features = state;
        parameterSettingsLoaded = false;
        const show = (selector, visible) =>
            document
                .querySelectorAll(selector)
                .forEach((element) => element.classList.toggle("d-none", !visible));
        const reveal = (selector, visible) =>
            document.querySelectorAll(selector).forEach((element) => (element.hidden = !visible));
        reveal("#geminiSetup", !state.gemini_ready);
        reveal("#firstStatement", state.gemini_ready);
        reveal("#connectMail,#menuConnectMail", !state.mail_ready);
        reveal("#scanForm,#firstScan", state.can_scan);
        reveal('[data-bs-target="#uploadModal"]', state.can_upload);
        reveal('[data-scan-history="no"]', state.mail_ready);
        updateReminderControls();
        show("#failedNotificationsToggle", state.show_failed);
        reveal("#telegramChatToggle", state.chat_visible);
        reveal("#telegramChatForm", state.can_send);
        reveal("#telegramSendingDisabled", !state.can_send);
        if (!state.chat_visible && !document.getElementById("telegramChatPanel").hidden) closeTelegramChat();
        if (retryFailedNotificationsBtn)
            retryFailedNotificationsBtn.disabled = !state.can_send || !selectedFailedNotifications.size;
    };
    document.addEventListener("integrations:updated", (event) => applyFeatures(event.detail.features));
    const openIntegrations = () => settingsModal.querySelector('[data-settings-tab="integrations"]').click();
    async function highlightTelegram() {
        const toggle = document.getElementById("telegramEnabled");
        const card = toggle?.closest(".settings-option-row");
        if (!card?.getClientRects().length) return;
        const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
        toggle.focus({ preventScroll: true });
        await card.scrollIntoView({ block: "start", behavior: reduced ? "instant" : "smooth" });
        if (!reduced && settingsModal.classList.contains("show")) {
            card.animate([
                { boxShadow: "inset 0 0 0 2px var(--primary)", backgroundColor: "var(--hover)" },
                { boxShadow: "inset 0 0 0 2px transparent" },
            ], { duration: 1400, easing: "ease-in-out" });
        }
    }
    settingsModal?.addEventListener("shown.bs.modal", (event) => {
        if (["connectMail", "menuConnectMail"].includes(event.relatedTarget?.id))
            document.getElementById("mailEnabled")?.focus();
        if (event.relatedTarget?.id !== "telegramSettings") return;
        const form = document.getElementById("personalIntegrationsForm");
        if (!form?.inert) return highlightTelegram();
        form.addEventListener("integrations:loaded", highlightTelegram, { once: true });
        settingsModal.addEventListener("hidden.bs.modal", () => {
            form.removeEventListener("integrations:loaded", highlightTelegram);
        }, { once: true });
    });
    applyFeatures(features);
    const resetTelegram = () => {
        if (!reminders) return;
        if (telegramChatEnabledSetting) telegramChatEnabledSetting.checked = savedTelegramChatEnabled;
        if (telegramNotificationsEnabledSetting)
            telegramNotificationsEnabledSetting.checked = savedTelegramNotificationsEnabled;
        reminders
            .querySelectorAll("input")
            .forEach((input) => (input.checked = savedDays.includes(Number(input.value))));
        updateReminderControls();
    };
    settingsModal?.addEventListener("show.bs.modal", (event) => {
        resetTelegram();
        if (
            event.relatedTarget?.id === "telegramSettings" ||
            geminiSetup?.contains(event.relatedTarget) ||
            ["connectMail", "menuConnectMail"].includes(event.relatedTarget?.id)
        ) {
            settingsModal.querySelector('[data-settings-tab="integrations"]').click();
            return;
        }
        const tab =
            document.body.dataset.passwordError === "true"
                ? "security"
                : features.default_tab || "integrations";
        if (tab === "integrations" || tab === "telegram") openIntegrations();
        else activateSettingsTab(tab);
    });
    [
        failedNotificationsModalElement,
        document.getElementById("cardBankSettingsModal"),
        document.getElementById("statementSettingsModal"),
        document.getElementById("resetUserModal"),
        document.getElementById("managedUserActionsModal"),
        document.getElementById("bankManager"),
    ].forEach((element) => configureNestedModal(element, 1070, 1060));
    initializeBanks();
    initializeCardMappings(settingsModal, setupTooltips);
    initializeStatementSettings(settingsModal, setupTooltips);
    [
        document.getElementById("passwordApproval"),
        document.getElementById("userApproval"),
        document.getElementById("revokeModal"),
        document.getElementById("settingsDeleteModal"),
        document.getElementById("statementDeleteModal"),
        failedNotificationDeleteModalElement,
        retryTargetElement,
        document.getElementById("bankConfirm"),
        document.getElementById("bankDeleteModal"),
    ].forEach((element) => configureNestedModal(element, 1090, 1080));
    settingsModal?.addEventListener("hidden.bs.modal", () => {
        currentFailedPage = 1;
        failedNotificationsLoaded = false;
        selectedFailedNotifications.clear();
        updateFailedNotificationActions();
        parameterSettingsLoaded = false;
    });
    guardSettings(settingsModal);
    registerDraft("parameters", {
        dirty: timesChanged,
        changes: () => changedTimes().map(input => {
            const label = input.closest(".parameter-row").querySelector("strong").textContent;
            return label + " (" + savedParameterValues[input.dataset.parameterKey] + " → " + input.value + ")";
        }),
        save: saveTimes,
        discard: () => renderParameterSettings(parameterSnapshot),
    });
    saveParameterSettingsBtn?.addEventListener("click", saveTimes);
    async function saveTimes() {
        if (saveParameterSettingsBtn.disabled) return false;
        const inputs = Array.from(editableParameterList.querySelectorAll("[data-parameter-key]"));
        if (inputs.some((input) => !/^\d{2}:\d{2}$/.test(input.value))) return;
        const changes = changedTimes();
        if (!changes.length) return;
        const body = Object.fromEntries(changes.map(input => [parameterFieldNames[input.dataset.parameterKey], input.value]));
        setButtonLoading(saveParameterSettingsBtn, true, "Kaydediliyor...");
        try {
            const data = await apiRequest(
                "/settings/parameters",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body),
                },
                "Çalışma tercihleri kaydedilemedi.",
            );
            renderParameterSettings(data);
            showSettingsToast(data.message || "Çalışma tercihleri kaydedildi.", "success");
            return true;
        } catch (error) {
            showSettingsToast(error.message || "Çalışma tercihleri kaydedilemedi.", "danger");
        } finally {
            setButtonLoading(saveParameterSettingsBtn, false);
            updateParameterSaveButton();
        }
    }
    const updateFailedNotificationActions = () => {
        const disabled = selectedFailedNotifications.size === 0;
        if (retryFailedNotificationsBtn)
            retryFailedNotificationsBtn.disabled = disabled || !features.can_send;
        if (deleteFailedNotificationsBtn) deleteFailedNotificationsBtn.disabled = disabled;
        if (failedSelectedCount)
            failedSelectedCount.textContent = `${selectedFailedNotifications.size} seçili`;
        if (failedSelectAllCheckbox) {
            failedSelectAllCheckbox.checked =
                failedNotificationKeys.length > 0 &&
                selectedFailedNotifications.size === failedNotificationKeys.length;
            failedSelectAllCheckbox.indeterminate =
                selectedFailedNotifications.size > 0 &&
                selectedFailedNotifications.size < failedNotificationKeys.length;
        }
    };
    const loadFailedNotifications = async () => {
        if (!failedNotificationsList) return;
        setListMessage(failedNotificationsList, "Gönderilemeyen bildirimler yükleniyor...", true);
        if (failedNotificationsPagination) failedNotificationsPagination.replaceChildren();
        selectedFailedNotifications.clear();
        failedNotificationKeys = [];
        failedSelectAllCheckbox = null;
        updateFailedNotificationActions();
        try {
            const data = await apiRequest(
                `/settings/telegram/failed-notifications?page=${currentFailedPage}`,
                { method: "GET" },
                "Gönderilemeyen bildirimler alınamadı.",
            );
            currentFailedPage = Number(data.page) || 1;
            failedNotificationsList.replaceChildren();
            const items = data.items || [];
            if (!items.length) {
                setListMessage(failedNotificationsList, "Kalıcı olarak başarısız bildirim bulunmuyor.");
                failedNotificationsLoaded = true;
                return;
            }
            failedNotificationKeys = items.map((item) => item.key);
            const header = document.createElement("div");
            header.className = "settings-outbox-header";
            failedSelectAllCheckbox = document.createElement("input");
            failedSelectAllCheckbox.type = "checkbox";
            failedSelectAllCheckbox.className = "form-check-input";
            failedSelectAllCheckbox.setAttribute("aria-label", "Tüm başarısız bildirimleri seç");
            header.appendChild(failedSelectAllCheckbox);
            ["Bildirim", "Planlanan", "Başarısız Oldu", "Deneme", "Hata"].forEach((text) => {
                const cell = document.createElement("span");
                cell.textContent = text;
                header.appendChild(cell);
            });
            failedNotificationsList.appendChild(header);
            failedSelectAllCheckbox.addEventListener("change", () => {
                const checked = failedSelectAllCheckbox.checked;
                selectedFailedNotifications.clear();
                failedNotificationsList.querySelectorAll(".settings-outbox-row").forEach((row) => {
                    const checkbox = row.querySelector('input[type="checkbox"]');
                    checkbox.checked = checked;
                    row.classList.toggle("selected", checked);
                    if (checked) selectedFailedNotifications.add(checkbox.value);
                });
                updateFailedNotificationActions();
            });
            items.forEach((item) => {
                const label = document.createElement("div");
                label.className = "settings-outbox-row";
                const checkbox = document.createElement("input");
                checkbox.type = "checkbox";
                checkbox.className = "form-check-input";
                checkbox.value = item.key;
                const title = document.createElement("strong");
                title.className = "settings-outbox-title";
                title.textContent = (item.message || "Telegram bildirimi").split("\n")[0];
                title.title = item.message || "Telegram bildirimi";
                const planned = document.createElement("span");
                planned.className = "settings-outbox-time";
                planned.textContent = item.intended_at_display || "-";
                const failed = document.createElement("span");
                failed.className = "settings-outbox-time failed";
                failed.textContent = item.failed_at_display || "-";
                const attempts = document.createElement("span");
                attempts.className = "settings-outbox-attempts";
                attempts.textContent = `${item.attempts}`;
                const error = document.createElement("button");
                error.type = "button";
                error.className = "settings-outbox-error";
                error.setAttribute("aria-expanded", "false");
                error.setAttribute("title", "Hata detayını aç");
                const errorText = document.createElement("span");
                errorText.textContent =
                    item.status === "uncertain" ? "Teslimi belirsiz" : item.last_error || "Bilinmeyen hata";
                const errorIcon = document.createElement("i");
                errorIcon.className = "bi bi-chevron-down";
                error.append(errorText, errorIcon);
                const detail = document.createElement("div");
                detail.className = "settings-outbox-detail";
                detail.textContent = item.last_error || "Bilinmeyen hata";
                detail.hidden = true;
                if (item.status === "uncertain") {
                    const preview = document.createElement("p");
                    preview.textContent = item.message;
                    const confirm = document.createElement("button");
                    confirm.type = "button";
                    confirm.className = "btn btn-modal-submit";
                    confirm.textContent = "Teslim edildi olarak işaretle";
                    confirm.addEventListener("click", async () => {
                        confirm.disabled = true;
                        try {
                            const data = await apiRequest("/settings/telegram/failed-notifications/confirm", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ keys: [item.key] }),
                            });
                            showSettingsToast(data.message, "success");
                            await loadFailedNotifications();
                        } catch (error) {
                            showSettingsToast(error.message, "error");
                            confirm.disabled = false;
                        }
                    });
                    detail.append(preview, confirm);
                }
                error.addEventListener("click", (event) => {
                    event.stopPropagation();
                    const open = detail.hidden;
                    detail.hidden = !open;
                    label.classList.toggle("detail-open", open);
                    error.setAttribute("aria-expanded", String(open));
                    error.title = open ? "Hata detayını kapat" : "Hata detayını aç";
                    errorIcon.className = `bi bi-chevron-${open ? "up" : "down"}`;
                });
                label.addEventListener("click", (event) => {
                    if (event.target.closest("button,input")) return;
                    checkbox.checked = !checkbox.checked;
                    checkbox.dispatchEvent(new Event("change"));
                });
                label.append(checkbox, title, planned, failed, attempts, error, detail);
                failedNotificationsList.appendChild(label);
                checkbox.addEventListener("change", () => {
                    checkbox.checked
                        ? selectedFailedNotifications.add(item.key)
                        : selectedFailedNotifications.delete(item.key);
                    label.classList.toggle("selected", checkbox.checked);
                    updateFailedNotificationActions();
                });
            });
            failedNotificationsPagination?.appendChild(
                createSettingsPagination(data, async (page) => {
                    currentFailedPage = page;
                    failedNotificationsLoaded = await loadFailedNotifications();
                }),
            );
            failedNotificationsLoaded = true;
        } catch (error) {
            setListMessage(
                failedNotificationsList,
                error.message || "Gönderilemeyen bildirimler alınamadı.",
                false,
                "error",
            );
        }
    };
    failedNotificationsToggle?.addEventListener("click", async () => {
        failedNotificationsModal?.show();
        if (!failedNotificationsLoaded) await loadFailedNotifications();
    });
    failedNotificationsModalElement?.addEventListener("hidden.bs.modal", () => {
        currentFailedPage = 1;
        failedNotificationsLoaded = false;
        selectedFailedNotifications.clear();
        failedNotificationKeys = [];
        failedSelectAllCheckbox = null;
        updateFailedNotificationActions();
        if (failedNotificationsList) setListMessage(failedNotificationsList, "Bildirimler yükleniyor...");
        if (failedNotificationsPagination) failedNotificationsPagination.replaceChildren();
    });
    async function retryNotifications(payload, button) {
        setButtonLoading(button, true, "Kuyruğa alınıyor...");
        try {
            const data = await apiRequest(
                "/settings/telegram/failed-notifications/retry",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                },
                "Bildirimler yeniden kuyruğa alınamadı.",
            );
            bootstrap.Modal.getInstance(retryTargetElement)?.hide();
            showSettingsToast(data.message || "Bildirimler yeniden kuyruğa alındı.", "success");
            failedNotificationsLoaded = false;
            await loadFailedNotifications();
        } catch (error) {
            if (error.status === 409 && error.data?.confirmation) {
                pendingRetry = { keys: payload.keys, confirmation: error.data.confirmation };
                document.getElementById("retryTargetText").textContent = error.data.detail;
                bootstrap.Modal.getOrCreateInstance(retryTargetElement).show();
                if (retryTargetElement.classList.contains("show")) retryTargetElement.querySelector(".btn-modal-cancel").focus();
                return;
            }
            showSettingsToast(error.message || "Bildirimler yeniden kuyruğa alınamadı.", "danger");
        } finally {
            setButtonLoading(button, false);
            updateFailedNotificationActions();
        }
    }
    retryFailedNotificationsBtn?.addEventListener("click", () =>
        retryNotifications({ keys: Array.from(selectedFailedNotifications) }, retryFailedNotificationsBtn),
    );
    confirmRetryTarget?.addEventListener("click", () => {
        if (pendingRetry) retryNotifications(pendingRetry, confirmRetryTarget);
    });
    retryTargetElement?.addEventListener("shown.bs.modal", () => {
        retryTargetElement.querySelector(".btn-modal-cancel").focus();
    });
    retryTargetElement?.addEventListener("hidden.bs.modal", () => {
        pendingRetry = null;
        retryFailedNotificationsBtn?.focus();
    });
    deleteFailedNotificationsBtn?.addEventListener("click", () => failedNotificationDeleteModal?.show());
    confirmFailedNotificationDeleteBtn?.addEventListener("click", async () => {
        setButtonLoading(confirmFailedNotificationDeleteBtn, true, "Siliniyor...");
        try {
            const data = await apiRequest(
                "/settings/telegram/failed-notifications/delete",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ keys: Array.from(selectedFailedNotifications) }),
                },
                "Bildirimler silinemedi.",
            );
            failedNotificationDeleteModal?.hide();
            showSettingsToast(data.message || "Gönderilemeyen bildirimler silindi.", "success");
            failedNotificationsLoaded = false;
            await loadFailedNotifications();
        } catch (error) {
            showSettingsToast(error.message || "Bildirimler silinemedi.", "danger");
        } finally {
            setButtonLoading(confirmFailedNotificationDeleteBtn, false);
            updateFailedNotificationActions();
        }
    });
    if (
        document.body.dataset.passwordError === "true" &&
        !document.documentElement.hasAttribute("data-private")
    )
        settingsModalInstance?.show();
    async function saveTelegram() {
        try {
            const preferences = {
                telegram_chat_enabled: telegramChatEnabledSetting.checked,
                telegram_notifications_enabled: telegramNotificationsEnabledSetting.checked,
                telegram_reminder_days: days(),
            };
            const data = await apiRequest(
                "/settings/account",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(preferences),
                },
                "Hesap ayarları kaydedilemedi.",
            );
            const enabled = Boolean(data.telegram_chat_enabled);
            savedTelegramChatEnabled = enabled;
            savedTelegramNotificationsEnabled = data.telegram_notifications_enabled;
            savedDays = data.telegram_reminder_days;
            applyFeatures(data.features);
            showSettingsToast("Telegram ayarları kaydedildi.");
            return true;
        } catch (error) {
            showAppFeedback(error.message || "Hesap ayarları kaydedilemedi.", "Ayarlar kaydedilemedi");
        } finally {
            updateReminderControls();
        }
    }
    telegramNotificationsEnabledSetting?.addEventListener("change", updateReminderControls);
    initializeVersionPanel(settingsModal);
    initializePasswordForm();
    return { dirty: telegramDirty, changes: telegramChanges, save: saveTelegram, discard: resetTelegram };
}

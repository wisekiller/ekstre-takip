import { apiRequest } from "../api.js";
import { setListMessage, showSettingsToast } from "../shared/feedback.js";
import { formatDateDisplay, reviewLast, missingBankName, reviewLabel } from "./jobs.js";
import { initializeScanHistory } from "./scan_history.js";
import { initializeReminders } from "./reminders.js";

export function initializeHistory() {
    function createMoreButton(handler) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "load-more-logs";
        button.innerHTML = '<i class="bi bi-plus-circle me-1"></i>Daha fazla';
        button.addEventListener("click", handler);
        return button;
    }
    initializeScanHistory();
    function attachHistory(modal, listId, endpoint, title, emptyText, addItem, onLoaded) {
        if (!modal) return;
        const list = document.getElementById(listId);
        let request;
        modal.addEventListener("hide.bs.modal", () => request?.abort());
        const loadHistory = async () => {
            request?.abort();
            request = new AbortController();
            const { signal } = request;
            let offset = 0;
            setListMessage(list, title + " yükleniyor...", true);

            async function loadPage(more) {
                if (more) more.disabled = true;
                try {
                    const data = await apiRequest(
                        `${endpoint}?offset=${offset}`,
                        { method: "GET", signal },
                        title + " yüklenemedi.",
                    );
                    if (signal.aborted) return;
                    if (!more) list.replaceChildren();
                    for (const item of data.items) addItem(list, item, more);
                    offset += data.items.length;
                    if (!offset) setListMessage(list, emptyText);
                    else if (!data.has_more) more?.remove();
                    else if (!more) {
                        const button = createMoreButton(() => loadPage(button));
                        list.appendChild(button);
                    }
                    if (onLoaded) await onLoaded(data.items);
                } catch {
                    if (signal.aborted) return;
                    const message = title + " yüklenemedi. Tekrar deneyin.";
                    if (more) showSettingsToast(message, "danger");
                    else setListMessage(list, message, false, "error");
                } finally {
                    if (more) more.disabled = false;
                }
            }
            await loadPage(null);
        };
        let deferred = false;
        modal.addEventListener("show.bs.modal", event => {
            deferred = event?.relatedTarget?.id === "telegramReminders";
            if (!deferred) return loadHistory();
        });
        if (listId === "notificationList") {
            document.getElementById("inboxTab")?.addEventListener("shown.bs.tab", () => {
                if (deferred && modal.classList.contains("show")) {
                    deferred = false;
                    loadHistory();
                }
            });
        }
    }

    function addNotificationItem(container, item, before) {
        const row = document.createElement("div");
        row.className = `scan-list-item${item.is_read ? " notification-read" : ""}`;
        const heading = document.createElement("div");
        heading.className = "notification-item-heading";
        const title = document.createElement("div");
        title.className = "scan-item-title";
        title.textContent = `${item.scan_type} tarama — ${item.added_count || 0} yeni ekstre`;
        const date = document.createElement("div");
        date.className = "scan-item-meta notification-date";
        date.textContent = item.scanned_at;
        heading.append(title, date);
        const addedItems = Array.isArray(item.added_items) ? item.added_items : [];
        row.appendChild(heading);
        if (addedItems.length) {
            const statementList = document.createElement("div");
            statementList.className = "notification-statement-list";
            reviewLast(addedItems).forEach((entry) => {
                const statement = document.createElement("div");
                statement.className = `notification-statement${entry.needs_review ? " needs-review" : ""}`;
                const uid = entry.uid;
                const missingName = missingBankName(entry.bank_name);
                const entryName =
                    entry.needs_review && missingName
                        ? uid
                            ? `UID ${uid}`
                            : "Eksik verili ekstre"
                        : `${entry.bank_name || "Ekstre"}${entry.statement_date ? " · " + formatDateDisplay(entry.statement_date) : ""}`;
                const label = document.createElement("span");
                label.className = "notification-statement-name";
                label.textContent = `• ${entryName}`;
                statement.appendChild(label);
                if (entry.needs_review) statement.appendChild(reviewLabel("notification-review-label"));
                statementList.appendChild(statement);
            });
            row.appendChild(statementList);
        }
        container.insertBefore(row, before);
    }
    const notificationsModal = document.getElementById("notificationsModal");
    const notificationBadge = document.getElementById("notificationBadge");
    const updateNotificationBadge = (count) => {
        if (!notificationBadge) return;
        notificationBadge.textContent = count > 9 ? "9+" : String(count);
        notificationBadge.classList.toggle("d-none", count < 1);
    };
    let refreshing = false;
    let refreshPending = false;
    const refreshNotificationBadge = async () => {
        if (document.hidden) return;
        if (refreshing) {
            refreshPending = true;
            return;
        }
        refreshing = true;
        try {
            const data = await apiRequest(
                "/notifications/unread-count",
                { method: "GET" },
                "Bildirim sayısı alınamadı.",
            );
            updateNotificationBadge(Number(data.count) || 0);
        } catch {
            /* Son sayıyı koru. Bir sonraki sorguda tekrar denenecek. */
        } finally {
            refreshing = false;
            if (refreshPending) {
                refreshPending = false;
                void refreshNotificationBadge();
            }
        }
    };
    let timer;
    function followVisibility() {
        window.clearInterval(timer);
        if (!document.hidden) {
            timer = window.setInterval(refreshNotificationBadge, 60000);
            return refreshNotificationBadge();
        }
    }
    if (!document.hidden) timer = window.setInterval(refreshNotificationBadge, 60000);
    document.addEventListener("visibilitychange", followVisibility);

    async function markRead(items) {
        const keys = items.filter(item => !item.is_read)
            .flatMap(item => item.notification_keys ?? [item.notification_key].filter(Boolean));
        if (!keys.length) return;
        const batchSize = 100;
        try {
            for (let i = 0; i < keys.length; i += batchSize) {
                const batch = keys.slice(i, i + batchSize);
                await apiRequest("/notifications/read", {
                    method: "POST",
                    body: new URLSearchParams({ notification_keys: JSON.stringify(batch) }),
                }, "Bildirimler okundu olarak işaretlenemedi.");
            }
        } catch {
            showSettingsToast("Bildirimler okundu olarak işaretlenemedi.", "danger");
        }
        await refreshNotificationBadge();
    }
    if (notificationsModal) {
        initializeReminders(notificationsModal);
        attachHistory(
            notificationsModal, "notificationList", "/notifications",
            "Bildirimler", "Yeni ekstre bildirimi yok.", addNotificationItem, markRead,
        );
    }
}

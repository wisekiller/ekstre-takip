import { apiRequest } from "../api.js?v=20261225-10";
import { setListMessage } from "./feedback.js?v=20261225-10";
import { formatDateDisplay, reviewLast, missingBankName, reviewLabel } from "./jobs.js?v=20261225-10";
import { initializeReminders } from "./reminders.js?v=3";

export function initializeHistory() {
    function createMoreButton(handler) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "load-more-logs";
        button.innerHTML = '<i class="bi bi-plus-circle me-1"></i>Daha fazla';
        button.addEventListener("click", handler);
        return button;
    }
    function addScanHistoryItem(container, scan, before) {
        const row = document.createElement("div");
        row.className = "scan-list-item";
        const header = document.createElement("div");
        header.className = "d-flex justify-content-between align-items-center gap-2";
        const title = document.createElement("div");
        title.className = "scan-item-title";
        title.textContent = `${scan.scan_type} tarama — ${{ success: "Tamamlandı", partial: "Kısmen tamamlandı", error: "Başarısız", cancelled: "İptal edildi" }[scan.status] || scan.status || "Tamamlandı"}`;
        const date = document.createElement("div");
        date.className = "scan-item-meta";
        date.textContent = scan.scanned_at;
        header.append(title, date);
        const count = document.createElement("div");
        count.className = "scan-item-meta";
        count.textContent = `${scan.added_count} yeni ekstre eklendi`;
        row.append(header, count);
        if (scan.error) {
            const error = document.createElement("div");
            error.className = "text-warning small";
            error.textContent = scan.error;
            row.appendChild(error);
        }
        reviewLast(scan.added_items || []).forEach((entry) => {
            const detail = document.createElement("div");
            detail.className = `scan-history-entry${entry.needs_review ? " needs-review" : ""}`;
            const missingName = missingBankName(entry.bank_name);
            const entryUid = entry.uid;
            const htmlFailure = entry.source_type === "mail_body" && missingName;
            const entryName =
                entry.needs_review && missingName && entryUid
                    ? `UID ${entryUid}`
                    : entry.bank_name || "Ekstre";
            const label = document.createElement("span");
            label.className = "scan-history-entry-label";
            label.textContent = htmlFailure
                ? "• UID " + (entryUid || "-") + ": HTML ekstresi işlenemedi. Detaylar için loglara bakın."
                : "• " +
                  entryName +
                  (!entry.needs_review && entry.statement_date
                      ? " · " + formatDateDisplay(entry.statement_date)
                      : "");
            detail.appendChild(label);
            if (entry.needs_review) detail.appendChild(reviewLabel());
            row.appendChild(detail);
            if (!htmlFailure && entry.needs_review && entry.message) {
                const reason = document.createElement("div");
                reason.className = "scan-item-meta result-review-reason";
                reason.textContent = `• ${entryName}: ${entry.message}`;
                row.appendChild(reason);
            }
        });
        container.insertBefore(row, before);
    }
    const scanHistoryModal = document.getElementById("scanHistoryModal");
    if (scanHistoryModal) {
        let loaded = false;
        let offset = 0;
        scanHistoryModal.addEventListener("show.bs.modal", async () => {
            if (loaded) return;
            loaded = true;
            const list = document.getElementById("scanHistoryList");
            setListMessage(list, "Tarama geçmişi yükleniyor...", true);
            const load = () =>
                apiRequest(
                    `/scan-history?offset=${offset}`,
                    { method: "GET" },
                    "Tarama geçmişi yüklenemedi.",
                );
            try {
                const data = await load();
                list.replaceChildren();
                data.items.forEach((item) => addScanHistoryItem(list, item, null));
                offset += data.items.length;
                if (!data.items.length) setListMessage(list, "Henüz mail taraması yapılmadı.");
                else if (data.has_more) {
                    const more = createMoreButton(async () => {
                        more.disabled = true;
                        try {
                            const next = await load();
                            next.items.forEach((item) => addScanHistoryItem(list, item, more));
                            offset += next.items.length;
                            if (!next.has_more) more.remove();
                            else more.disabled = false;
                        } catch {
                            more.disabled = false;
                        }
                    });
                    list.appendChild(more);
                }
            } catch {
                loaded = false;
                setListMessage(list, "Tarama geçmişi yüklenemedi. Tekrar deneyin.", false, "error");
            }
        });
    }
    function addNotificationItem(container, item, before) {
        const row = document.createElement("div");
        row.className = `scan-list-item${item.is_read ? " notification-read" : ""}`;
        row.dataset.notificationKeys = JSON.stringify(
            item.notification_keys || [item.notification_key].filter(Boolean),
        );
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
    const refreshNotificationBadge = async () => {
        try {
            const data = await apiRequest(
                "/notifications/unread-count",
                { method: "GET" },
                "Bildirim sayısı alınamadı.",
            );
            updateNotificationBadge(Number(data.count) || 0);
        } catch {
            /* Son sayıyı koru. Bir sonraki sorguda tekrar denenecek. */
        }
    };
    window.setInterval(refreshNotificationBadge, 60000);
    if (notificationsModal) {
        initializeReminders(notificationsModal, refreshNotificationBadge);
        let offset = 0;
        notificationsModal.addEventListener("show.bs.modal", async () => {
            offset = 0;
            const list = document.getElementById("notificationList");
            setListMessage(list, "Bildirimler yükleniyor...", true);
            const load = () =>
                apiRequest(`/notifications?offset=${offset}`, { method: "GET" }, "Bildirimler yüklenemedi.");
            try {
                const data = await load();
                list.replaceChildren();
                data.items.forEach((item) => addNotificationItem(list, item, null));
                offset += data.items.length;
                const markRead = async () => {
                    const keys = Array.from(list.querySelectorAll("[data-notification-keys]"), (item) => {
                        try {
                            return JSON.parse(item.dataset.notificationKeys || "[]");
                        } catch {
                            return [];
                        }
                    }).flat();
                    if (!keys.length) return;
                    try {
                        await apiRequest(
                            "/notifications/read",
                            {
                                method: "POST",
                                headers: { "Content-Type": "application/x-www-form-urlencoded" },
                                body: new URLSearchParams({ notification_keys: JSON.stringify(keys) }),
                            },
                            "Bildirimler okundu olarak işaretlenemedi.",
                        );
                        await refreshNotificationBadge();
                    } catch (error) {
                        console.error(error);
                    }
                };
                markRead();
                if (!data.items.length) setListMessage(list, "Yeni ekstre bildirimi yok.");
                else if (data.has_more) {
                    const more = createMoreButton(async () => {
                        more.disabled = true;
                        try {
                            const next = await load();
                            next.items.forEach((item) => addNotificationItem(list, item, more));
                            offset += next.items.length;
                            markRead();
                            if (!next.has_more) more.remove();
                            else more.disabled = false;
                        } catch {
                            more.disabled = false;
                        }
                    });
                    list.appendChild(more);
                }
            } catch {
                setListMessage(list, "Bildirimler yüklenemedi. Tekrar deneyin.", false, "error");
            }
        });
    }
}

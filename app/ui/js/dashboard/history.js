import { apiRequest } from "../api.js";
import { setListMessage, showSettingsToast } from "../shared/feedback.js";
import { initializeTimeline } from "./scan_history.js";
import { initializeReminders } from "./reminders.js";

export function initializeHistory() {
    initializeTimeline(document.getElementById("scanHistoryModal"));
    const notificationsModal = document.getElementById("notificationsModal");
    const notificationBadge = document.getElementById("notificationBadge");
    const updateNotificationBadge = (count) => {
        if (!notificationBadge) return;
        notificationBadge.textContent = count > 9 ? "9+" : String(count);
        notificationBadge.classList.toggle("d-none", count < 1);
    };
    if (notificationBadge) updateNotificationBadge(Number(notificationBadge.textContent) || 0);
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
        const keys = items.flatMap(item => item.notification_keys || []);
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
        initializeTimeline(notificationsModal, markRead);
    }
}

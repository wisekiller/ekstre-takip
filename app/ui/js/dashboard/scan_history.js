import { apiRequest } from "../api.js";
import { setListMessage, showSettingsToast } from "../shared/feedback.js";
import { createSettingsPagination, element, icon } from "../shared/panel_controls.js";
import { missingBankName, reviewLast } from "./jobs.js";

const statuses = {
    success: ["Tamamlandı", "check-circle"],
    partial: ["Kısmen tamamlandı", "exclamation-triangle"],
    error: ["Başarısız", "x-circle"],
    cancelled: ["İptal edildi", "slash-circle"],
    running: ["Taranıyor", "arrow-repeat"],
};
const dateLabel = day => new Date(day + "T12:00:00Z").toLocaleDateString("tr-TR", {
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
});

function statementRow(entry, index) {
    const row = element("div", "timeline-bank");
    row.style.setProperty("--delay", Math.min(index, 5) * 40 + "ms");
    const unknown = missingBankName(entry.bank);
    const details = element("div", "timeline-name");
    const name = unknown ? (entry.uid ? "UID " + entry.uid : "Eksik verili ekstre") : entry.bank;
    details.append(element("span", "", name));
    if (entry.card) details.append(element("span", "timeline-card", "•••• " + entry.card));
    if (entry.owner) details.append(element("span", "timeline-owner", entry.owner));
    row.append(details);
    if (entry.needs_review) {
        const state = element("span", "timeline-result partial", "Kontrol gerekli");
        state.prepend(icon("exclamation-triangle"));
        row.append(state);
    } else if (entry.period) {
        row.append(element("span", "timeline-date", entry.period));
    }
    return row;
}

function scanRow(scan, time, inbox) {
    const status = Object.hasOwn(statuses, scan.status) ? scan.status : "success";
    const row = element("div", "timeline-row");
    const header = element("div", "timeline-heading");
    const marker = element("span", "timeline-dot" + (status === "running" ? " running" : ""));
    const title = element("span", "timeline-type", scan.scan_type + " tarama");
    if (scan.added_count) title.append(element("span", "timeline-summary", " (" + scan.added_count + " yeni ekstre)"));
    header.append(element("time", "", time), marker, title);
    if (inbox) {
        marker.classList.toggle("read", scan.is_read);
        marker.append(element("span", "visually-hidden", scan.is_read ? "Okundu" : "Okunmadı"));
    } else {
        const [label, glyph] = statuses[status];
        const badge = element("span", "timeline-status " + status, label);
        badge.prepend(icon(glyph));
        header.append(badge);
    }
    row.append(header);
    const list = element("div", "timeline-details");
    reviewLast(scan.added_items || []).forEach((item, i) => list.append(statementRow(item, i)));
    if (!inbox && scan.error && status !== "cancelled") {
        list.append(element("div", "timeline-note " + status, scan.error));
    }
    if (list.childElementCount) row.append(list);
    return row;
}

export function initializeTimeline(modal, markRead) {
    if (!modal) return;
    const inbox = Boolean(markRead);
    const prefix = inbox ? "notification" : "scanHistory";
    const endpoint = inbox ? "/notifications" : "/scan-history";
    const title = inbox ? "Bildirimler" : "Tarama geçmişi";
    const list = document.getElementById(prefix + "List");
    const footer = document.getElementById(prefix + "Footer");
    const pages = document.getElementById(prefix + "Pages");
    if (!list || !footer || !pages) return;
    const scroller = inbox ? list.closest(".modal-body") : list;
    const limit = 10;
    let request, timer, lastPage, runningPage;
    function resetPage() {
        lastPage = runningPage = null;
        footer.hidden = true;
        modal.classList.remove("has-pages");
    }
    function stop() {
        request?.abort();
        if (timer) clearTimeout(timer);
    }
    async function load(page, refresh = false) {
        stop();
        request = new AbortController();
        const { signal } = request;
        try {
            const data = await apiRequest(endpoint + "?limit=" + limit + "&offset=" + (page - 1) * limit,
                { method: "GET", signal }, title + " yüklenemedi.");
            if (signal.aborted) return;
            if (!data.items.length) {
                resetPage();
                setListMessage(list, inbox ? "Yeni ekstre bildirimi yok." : "Henüz mail taraması yapılmadı.");
                if (modal.classList.contains("show")) list.focus();
                return;
            }
            const current = Math.floor(data.offset / data.limit) + 1;
            runningPage = data.items.some(scan => scan.status === "running") ? current : null;
            if (runningPage) {
                timer = setTimeout(() => load(current, true), 10000);
            }
            const snapshot = inbox ? current : JSON.stringify([current, data.total, data.items]);
            if (refresh && snapshot === lastPage && pages.querySelector(".settings-pagination-info")?.dataset.stale !== "true") return;
            const scroll = scroller.scrollTop;
            let lastDay;
            const content = document.createDocumentFragment();
            for (const scan of data.items) {
                const [date, time] = scan.scanned_at.split(" ");
                const day = date.split("/").reverse().join("-");
                if (lastDay !== day) {
                    const heading = element("h3", "timeline-day", dateLabel(day));
                    heading.prepend(icon("calendar"));
                    content.append(heading);
                }
                lastDay = day;
                content.append(scanRow(scan, time, inbox));
            }
            list.classList.toggle("timeline-initial", !lastPage && !refresh);
            lastPage = snapshot;
            list.replaceChildren(content);
            scroller.scrollTop = refresh ? scroll : 0;
            footer.hidden = false;
            const pagination = { page: current, pages: Math.ceil(data.total / data.limit), total: data.total };
            modal.classList.toggle("has-pages", pagination.pages > 1);
            pages.replaceChildren(createSettingsPagination(pagination, load));
            if (!refresh && modal.classList.contains("show")) list.focus();
            if (inbox) await markRead(data.items);
        } catch {
            if (signal.aborted) return;
            if (refresh) {
                const info = pages.querySelector(".settings-pagination-info");
                if (info) {
                    info.dataset.stale = "true";
                    info.textContent = "Güncellenemedi. Tekrar denenecek.";
                }
                timer = setTimeout(() => load(page, true), 30000);
                return;
            }
            if (lastPage) {
                if (runningPage) timer = setTimeout(() => load(runningPage, true), 10000);
                showSettingsToast("Sayfa yüklenemedi. Tekrar deneyin.", "danger");
                return;
            }
            resetPage();
            setListMessage(list, title + " yüklenemedi.", false, "error");
            const retry = element("button", "btn btn-outline-primary btn-sm", "Tekrar dene");
            retry.type = "button";
            retry.addEventListener("click", () => load(page));
            list.append(retry);
        }
    }
    function open() {
        resetPage();
        setListMessage(list, title + " yükleniyor...", true);
        return load(1);
    }
    modal.addEventListener("show.bs.modal", event => {
        if (!inbox || event?.relatedTarget?.id !== "telegramReminders") return open();
        resetPage();
    });
    if (inbox) {
        const tab = document.getElementById("inboxTab");
        tab.addEventListener("hidden.bs.tab", stop);
        tab.addEventListener("shown.bs.tab", () => {
            if (modal.classList.contains("show") && !lastPage) open();
        });
    }
    modal.addEventListener("hide.bs.modal", stop);
}

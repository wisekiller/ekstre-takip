import { apiRequest } from "../api.js";
import { setListMessage } from "../shared/feedback.js";
import { bankImage, element, icon, renderPages } from "../shared/panel_controls.js";
import { missingBankName, reviewLast } from "./jobs.js";

const statuses = {
    success: ["Tamamlandı", "check-circle"],
    partial: ["Kısmen tamamlandı", "exclamation-triangle"],
    error: ["Başarısız", "x-circle"],
    cancelled: ["İptal edildi", "slash-circle"],
    running: ["Taranıyor", "arrow-repeat"],
};
const dateLabel = (day, month) => new Date(day + "T12:00:00Z").toLocaleDateString("tr-TR", {
    day: "numeric", month, year: "numeric", timeZone: "UTC",
});

function dayHeading(day, today) {
    const heading = element("h3", "timeline-day");
    const days = (Date.parse(today) - Date.parse(day)) / 86400000;
    if (days === 0 || days === 1) {
        heading.textContent = days ? "Dün" : "Bugün";
        heading.append(element("span", "", dateLabel(day, "long")));
    } else heading.textContent = dateLabel(day, "long");
    return heading;
}

function statementRow(entry, modal, index) {
    const row = element("div", "timeline-bank");
    row.style.setProperty("--delay", Math.min(index, 5) * 40 + "ms");
    const unknown = missingBankName(entry.bank_name);
    const details = element("div", "timeline-name");
    const name = unknown ? (entry.uid ? "UID " + entry.uid : "Eksik verili ekstre") : entry.bank;
    details.append(element("strong", "", name || entry.bank_name));
    if (entry.card) details.append(element("span", "timeline-card", "•••• " + entry.card));
    row.append(bankImage(unknown ? "" : entry.bank_icon), details);
    const review = entry.needs_review && !entry.reviewed;
    if (review) {
        const reason = unknown && entry.source_type === "mail_body"
            ? "HTML ekstresi işlenemedi. Detaylar için loglara bakın."
            : entry.message || "Ekstre bilgileri doğrulanamadı.";
        details.append(element("small", "", reason));
    }
    const date = entry.statement_date;
    if (date && /^\d{4}-\d\d-\d\d$/.test(date) && Number.isFinite(Date.parse(date))) {
        row.append(element("span", "timeline-date", dateLabel(date, "short")));
    }
    const target = document.getElementById("reviewModal-" + entry.statement_id);
    if (review && entry.review_identity && target?.dataset.identity === entry.review_identity) {
        const action = element("button", "timeline-review", "Kontrol et");
        action.type = "button";
        action.append(icon("arrow-right"));
        action.addEventListener("click", () => {
            modal.addEventListener("hidden.bs.modal", () => {
                bootstrap.Modal.getOrCreateInstance(target).show(modal._returnFocus);
            }, { once: true });
            bootstrap.Modal.getInstance(modal).hide();
        });
        row.append(action);
    } else {
        const label = review ? "Kontrol gerekli" : entry.reviewed ? "Kontrol edildi" : "Eklendi";
        const state = element("span", "timeline-result " + (review ? "partial" : "success"), label);
        state.prepend(icon(review ? "exclamation-triangle" : "check-circle"));
        row.append(state);
    }
    return row;
}

function scanRow(scan, time, modal, expanded) {
    const status = Object.hasOwn(statuses, scan.status) ? scan.status : "success";
    const [label, glyph] = statuses[status];
    const row = element("div", "timeline-row");
    const toggle = element("button", "timeline-toggle");
    toggle.type = "button";
    const marker = element("span", "timeline-dot" + (status === "running" ? " running" : ""));
    const type = element("span", "timeline-type", scan.scan_type + " tarama");
    type.prepend(icon(scan.scan_type === "Manuel" ? "cursor" : "clock-history"));
    const summary = scan.added_count ? scan.added_count + " yeni ekstre" : {
        error: "Tarama hatası", running: "Devam ediyor", cancelled: "Durduruldu",
    }[status] || "Yeni ekstre yok";
    const badge = element("span", "timeline-status " + status, label);
    badge.prepend(icon(glyph));
    toggle.append(element("time", "", time), marker, type, element("span", "timeline-summary", summary),
        badge, icon("chevron-down"));
    const region = element("div", "timeline-expand");
    region.id = "scanDetails-" + scan.id;
    toggle.setAttribute("aria-controls", region.id);
    const clip = element("div", "timeline-clip");
    const list = element("div", "timeline-details");
    reviewLast(scan.added_items || []).forEach((item, i) => list.append(statementRow(item, modal, i)));
    if (scan.error && status !== "cancelled") {
        list.append(element("div", "timeline-note " + status, scan.error));
    }
    if (!list.childElementCount) {
        const note = {
            success: scan.added_count ? "Bu tarama için ekstre ayrıntıları bulunmuyor." : "Yeni ekstre bulunamadı.",
            cancelled: "Tarama durduruldu. Önceden eklenen ekstreler korundu.",
            running: "Tarama tamamlandığında sonuçlar burada görünecek.",
        }[status] || "Ayrıntılar için işlem kayıtlarını kontrol edin.";
        list.append(element("div", "timeline-note", note));
    }
    clip.append(list);
    region.append(clip);
    row.append(toggle, region);
    function open(value) {
        toggle.setAttribute("aria-expanded", String(value));
        region.inert = !value;
    }
    open(expanded);
    toggle.addEventListener("click", () => open(region.inert));
    return row;
}

export function initializeScanHistory() {
    const modal = document.getElementById("scanHistoryModal");
    if (!modal) return;
    const list = document.getElementById("scanHistoryList");
    const footer = document.getElementById("scanHistoryFooter");
    const pages = document.getElementById("scanHistoryPages");
    const count = document.getElementById("scanHistoryCount");
    let request, timer, lastPage;
    function stop() {
        request?.abort();
        if (timer) clearTimeout(timer);
    }
    async function load(page, refresh = false) {
        stop();
        request = new AbortController();
        const { signal } = request;
        if (!refresh) {
            lastPage = null;
            if (footer) footer.hidden = true;
            setListMessage(list, "Tarama geçmişi yükleniyor...", true);
        }
        try {
            const data = await apiRequest("/scan-history?limit=4&offset=" + (page - 1) * 4,
                { method: "GET", signal }, "Tarama geçmişi yüklenemedi.");
            if (signal.aborted) return;
            if (!data.items.length) {
                if (footer) footer.hidden = true;
                return setListMessage(list, "Henüz mail taraması yapılmadı.");
            }
            const current = Math.floor(data.offset / data.limit) + 1;
            if (data.items.some(scan => scan.status === "running")) {
                timer = setTimeout(() => load(current, true), 10000);
            }
            const snapshot = JSON.stringify(data);
            if (refresh && snapshot === lastPage) return;
            lastPage = snapshot;
            const previous = new Set(Array.from(list.querySelectorAll('[aria-expanded="true"]'),
                button => button.getAttribute("aria-controls")));
            const active = document.activeElement?.getAttribute("aria-controls");
            const scroll = list.scrollTop;
            let lastDay;
            const content = document.createDocumentFragment();
            data.items.forEach((scan, index) => {
                const [date, time] = scan.scanned_at.split(" ");
                const day = date.split("/").reverse().join("-");
                if (lastDay !== day) content.append(dayHeading(day, data.today));
                lastDay = day;
                const expanded = refresh ? previous.has("scanDetails-" + scan.id) : index === 0 && !!(scan.added_count || scan.error);
                content.append(scanRow(scan, time, modal, expanded));
            });
            list.replaceChildren(content);
            list.scrollTop = refresh ? scroll : 0;
            count.textContent = `${data.total} taramadan ${data.offset + 1}–${data.offset + data.items.length} gösteriliyor`;
            footer.hidden = false;
            renderPages(pages, current, Math.ceil(data.total / data.limit), load, { compact: true });
            if (refresh && active) {
                Array.from(list.querySelectorAll(".timeline-toggle"))
                    .find(button => button.getAttribute("aria-controls") === active)?.focus({ preventScroll: true });
            } else if (!refresh && modal.classList.contains("show")) list.focus();
        } catch {
            if (signal.aborted) return;
            if (refresh) {
                count.textContent = "Güncellenemedi. Tekrar denenecek.";
                lastPage = null;
                timer = setTimeout(() => load(page, true), 30000);
                return;
            }
            footer.hidden = true;
            setListMessage(list, "Tarama geçmişi yüklenemedi.", false, "error");
            const retry = element("button", "btn btn-outline-primary btn-sm", "Tekrar dene");
            retry.type = "button";
            retry.addEventListener("click", () => load(page));
            list.append(retry);
        }
    }
    modal.addEventListener("show.bs.modal", () => load(1));
    modal.addEventListener("hide.bs.modal", stop);
}

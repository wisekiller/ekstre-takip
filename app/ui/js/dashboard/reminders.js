import { setupCalendar, parseDate } from "./review_calendar.js?v=132c";
import { setupTimePicker } from "./time_picker.js?v=2";
import { apiRequest } from "../api.js?v=20261225-10";
import { showSettingsToast } from "./feedback.js?v=132c";
import { money } from "../money.js?v=20261225-10";
import { initializeFilterMenus, setFilterValue } from "./filter_menu.js?v=20261225-10";
import { element, icon } from "./panel_controls.js?v=20261225-10";

const repeats = { once: "Tek sefer", daily: "Her gün", weekly: "Her hafta", monthly: "Her ay", yearly: "Her yıl" };
const actions = { edit: "Düzenle", delete: "Sil" };
const fieldDate = iso => iso.split("-").reverse().join(".");
function isoDate(input) {
    if (!parseDate(input.value)) return null;
    const date = input.value.split(".").reverse().join("-");
    return date >= input.min && date <= input.max ? date : null;
}
const isoDay = date => date.toISOString().slice(0, 10);
const utcDay = iso => new Date(iso + "T00:00Z");
const monthLabel = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric", timeZone: "UTC" });
const dayLabel = new Intl.DateTimeFormat("tr-TR", { dateStyle: "full", timeZone: "UTC" });

// Ay sonu ve artık yıl davranışı sunucudaki next_due ile aynı kalır.
function occurs(item, iso, lastDay) {
    if (item.paid) return false;
    const first = item.until || item.due;
    if (iso === first || iso === item.notified) return true;
    if (iso < first || item.paused) return false;
    switch (item.repeat) {
        case "daily": return true;
        case "weekly": return (utcDay(iso) - utcDay(item.due)) % (7 * 86400000) === 0;
        case "yearly":
            if (iso.slice(5, 7) !== item.due.slice(5, 7)) return false;
            // Yıllık kayıtlar da ayın son gününe göre uyarlanır.
        case "monthly":
            return Number(iso.slice(8)) === Math.min(item.anchor || Number(item.due.slice(8)), lastDay);
        default: return false;
    }
}

const post = (path, data) => apiRequest("/reminders" + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

function paymentRow(item, editor) {
    const row = element("div", "reminder-row");
    const copy = element("div", "reminder-copy");
    const detail = [repeats[item.repeat], item.amount ? money(item.amount) : "", item.paused ? "Duraklatıldı" : ""];
    copy.append(element("strong", "", item.title), element("small", "", detail.filter(Boolean).join(" · ")));
    row.append(element("time", "reminder-date", item.clock), copy, actionMenu(item, editor));
    return row;
}

function actionMenu(item, choose) {
    const menu = element("div", "dropdown statement-actions");
    const trigger = element("button", "btn action-menu-button");
    trigger.type = "button";
    trigger.dataset.bsToggle = "dropdown";
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-label", item.title + " işlemleri");
    trigger.append(icon("three-dots-vertical"));
    const list = element("div", "dropdown-menu dropdown-menu-end");
    for (const action of Object.keys(actions)) {
        const button = element("button", "dropdown-item", actions[action]);
        button.type = "button";
        const glyph = icon(action === "delete" ? "trash" : "pencil");
        glyph.classList.add("me-2");
        button.prepend(glyph);
        button.classList.toggle("text-danger", action === "delete");
        button.addEventListener("click", () => choose(item, action));
        list.append(button);
    }
    menu.append(trigger, list);
    bootstrap.Dropdown.getOrCreateInstance(trigger, {
        boundary: "viewport",
        popperConfig: defaults => ({ ...defaults, strategy: "fixed" }),
    });
    return menu;
}

export function initializeReminders(modal) {
    const get = id => document.getElementById(id);
    const dialog = get("reminderDialog");
    const form = get("reminderForm");
    const create = get("newReminder");
    const title = get("paymentTitle");
    const due = get("paymentDue");
    const clock = get("paymentClock");
    const repeat = form.querySelector(".filter-menu");
    const preview = get("paymentPreview");
    const submit = get("saveReminder");
    const editorFeedback = get("editorFeedback");
    const days = get("agendaDays");
    const upcoming = get("upcomingPayments");
    let activeDay;
    let state, selected, mode;
    let busy = false;
    let loadId = 0;
    initializeFilterMenus(form);
    const frequency = repeat.querySelector("input");
    // Sunucunun yerel saatini tarayıcının saat diliminden bağımsız ilerlet.
    let timeOffset;
    const now = () => new Date(Date.now() + timeOffset).toISOString().slice(0, 16);
    function minimumTime() {
        if (!state || frequency.value === "daily") return "00:00";
        const current = now();
        return isoDate(due) === current.slice(0, 10) ? current.slice(11) : "00:00";
    }
    const setTime = setupTimePicker(clock, "Bildirim saati", minimumTime);
    setupCalendar(due);
    let previousDate = "";
    function syncDate() {
        const daily = frequency.value === "daily";
        if (daily && due.value) {
            previousDate = due.value;
            due.value = "";
        } else if (!daily && !due.value) {
            due.value = previousDate;
        }
        due.disabled = daily || mode !== "edit";
        due.placeholder = daily ? "Her gün" : "gg.aa.yyyy";
    }
    frequency.addEventListener("change", syncDate);

    const pastTime = "Geçmiş bir saat seçtiniz. Bildirim tarihini ve saatini kontrol edin.";
    function validate() {
        get("titleCount").textContent = title.value.length + " / " + title.maxLength;
        const daily = frequency.value === "daily";
        const date = isoDate(due);
        const when = date + "T" + clock.value;
        const past = state && !daily && date && when < now() &&
            when !== selected?.due + "T" + selected?.clock;
        const tooLong = title.value.length > title.maxLength;
        get("titleCount").classList.toggle("text-danger", tooLong);
        preview.textContent = past ? pastTime : !daily && due.value.length === 10 && !date ?
            "Geçerli bir bildirim tarihi seçin." : "";
        submit.disabled = !state || (mode !== "delete" &&
            (tooLong || !title.value.trim() || !clock.value || (!daily && !date) || Boolean(preview.textContent)));
    }

    function showList() {
        for (const trigger of dialog.querySelectorAll('[data-bs-toggle="dropdown"]')) {
            bootstrap.Dropdown.getInstance(trigger)?.hide();
        }
        dialog.close();
        create.disabled = !state || activeDay < now().slice(0, 10);
    }

    function editor(item = null, action = "new") {
        if (!state) return;
        selected = item;
        mode = action;
        editorFeedback.textContent = "";
        form.reset();
        const confirm = mode === "delete";
        title.disabled = confirm;
        get("reminderFields").hidden = confirm;
        get("reminderAction").hidden = !confirm;
        get("reminderHeading").textContent = ({ new: "Yeni hatırlatma", edit: "Hatırlatmayı düzenle",
            delete: "Hatırlatmayı sil" })[mode];
        get("reminderQuestion").textContent = mode === "delete" ?
            "“" + item.title + "” kaydı kalıcı olarak silinsin mi?" : item?.title ?? "";
        submit.querySelector("span").textContent = confirm ? actions[mode] : "Kaydet";
        submit.className = "btn " + (mode === "delete" ? "btn-modal-danger" : "btn-modal-submit");
        const today = now().slice(0, 10);
        due.dataset.today = today;
        title.value = item?.title ?? "";
        due.min = item && item.due < today ? item.due : today;
        previousDate = "";
        due.max = "9998-12-31";
        due.value = fieldDate(item?.due ?? activeDay);
        setTime(item?.clock ?? now().slice(11));
        setFilterValue(repeat, item?.repeat ?? "once");
        syncDate();
        get("telegramHint").hidden = state.telegram;
        validate();
        dialog.showModal();
        dialog.scrollTop = 0;
        (confirm ? get("cancelReminder") : title).focus({ preventScroll: true });
    }

    function draw(day) {
        if (!state) return;
        const cursor = utcDay(day);
        if (cursor.getUTCFullYear() < 1000 || cursor.getUTCFullYear() > 9998) return;
        activeDay = day;
        const today = now().slice(0, 10);
        const first = utcDay(day.slice(0, 8) + "01");
        const lastDay = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
        create.disabled = day < today;
        get("agendaMonth").textContent = monthLabel.format(first);
        days.replaceChildren();
        for (const trigger of upcoming.querySelectorAll(".action-menu-button")) bootstrap.Dropdown.getInstance(trigger)?.dispose();
        upcoming.replaceChildren();
        for (let n = 1; n <= lastDay; n++) {
            const iso = day.slice(0, 8) + String(n).padStart(2, "0");
            const entries = state.items.filter(item => occurs(item, iso, lastDay));
            const button = element("button", "", n);
            button.type = "button";
            button.dataset.date = iso;
            button.tabIndex = iso === day ? 0 : -1;
            button.setAttribute("aria-pressed", String(iso === day));
            button.setAttribute("aria-label", dayLabel.format(utcDay(iso)) + ", " + entries.length + " hatırlatma");
            if (iso === today) button.setAttribute("aria-current", "date");
            if (n === 1) button.style.gridColumnStart = (first.getUTCDay() + 6) % 7 + 1;
            if (entries.length) button.classList.add("has-reminders");
            days.append(button);
            if (iso !== day) continue;
            get("agendaDate").textContent = dayLabel.format(cursor);
            entries.sort((a, b) => a.clock.localeCompare(b.clock));
            for (const item of entries) upcoming.append(paymentRow(item, editor));
            if (!entries.length) upcoming.append(element("p", "reminder-empty", "Bu gün için hatırlatma yok."));
        }
    }

    function selectDay(day) {
        draw(day);
        days.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
    }
    days.addEventListener("click", event => {
        const day = event.target.dataset.date;
        if (!day) return;
        selectDay(day);
    });
    days.addEventListener("keydown", event => {
        const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
        if (!step) return;
        event.preventDefault();
        const next = utcDay(activeDay);
        next.setUTCDate(next.getUTCDate() + step);
        selectDay(isoDay(next));
    });
    function moveMonth(step) {
        if (!state) return;
        const next = utcDay(activeDay);
        next.setUTCMonth(next.getUTCMonth() + step, 1);
        draw(isoDay(next));
    }
    get("previousReminderMonth").onclick = () => moveMonth(-1);
    get("nextReminderMonth").onclick = () => moveMonth(1);
    get("todayReminder").onclick = () => state && selectDay(now().slice(0, 10));
    create.addEventListener("click", () => editor());

    async function load(day) {
        const id = ++loadId;
        submit.disabled = true;
        const result = await apiRequest("/reminders", { cache: "no-store" });
        if (id !== loadId) return;
        state = result;
        get("agendaHint").textContent = result.telegram
            ? "Hatırlatmalar seçtiğiniz gün ve saatte Telegram üzerinden gönderilir."
            : "Hatırlatmaları Telegram’dan almak için Ayarlar → Entegrasyonlar bölümünden Telegram’ı etkinleştirin.";
        timeOffset = Date.parse(result.now.split("+")[0] + "Z") - Date.now();
        draw(day || now().slice(0, 10));
        showList();
    }

    async function mutate(path, payload, success) {
        if (busy) return;
        busy = true;
        form.inert = true;
        try {
            await post(path, payload);
            showList();
            try {
                await load(payload.due || (payload.repeat === "daily" ? undefined : activeDay));
            } catch {
                showSettingsToast(success + " Listeyi yenilemek için pencereyi yeniden açın.", "danger");
                return;
            }
            showSettingsToast(success);
        } catch (error) {
            if (error.message.startsWith("Geçmiş bir saat")) {
                preview.textContent = pastTime;
                submit.disabled = true;
            } else editorFeedback.textContent = error.message;
        } finally {
            busy = false;
            form.inert = false;
        }
    }

    function changed() {
        editorFeedback.textContent = "";
        validate();
    }
    form.addEventListener("input", changed);
    form.addEventListener("change", changed);
    due.addEventListener("change", () => {
        const day = isoDate(due);
        if (day && clock.value < minimumTime()) setTime(minimumTime());
    });
    form.addEventListener("submit", event => {
        event.preventDefault();
        validate();
        if (!state || busy || submit.disabled) return;
        if (mode === "delete") {
            return mutate("/" + selected.id, { action: mode, version: selected.version }, "Hatırlatma silindi.");
        }
        const description = title.value.trim().replace(/\s*\n\s*/g, " ");
        const daily = frequency.value === "daily";
        const date = daily ? undefined : isoDate(due);
        mutate("", {
            id: selected?.id, version: selected?.version, title: description,
            amount: selected?.amount ?? null, due: date, clock: clock.value, repeat: frequency.value,
            days: !daily && selected?.days?.length ? selected.days : undefined, telegram: selected?.telegram ?? true,
        }, "Hatırlatma kaydedildi.");
    });
    function cancel() {
        if (busy) return;
        editorFeedback.textContent = "";
        showList();
    }
    get("cancelReminder").addEventListener("click", cancel);
    get("closeReminder").addEventListener("click", cancel);
    dialog.addEventListener("cancel", event => {
        event.preventDefault();
        cancel();
    });
    dialog.addEventListener("keydown", event => {
        if (event.key === "Escape" && !dialog.querySelector(".dropdown-menu.show")) event.stopPropagation();
    });
    modal.addEventListener("show.bs.modal", () => {
        bootstrap.Tab.getOrCreateInstance(get("inboxTab")).show();
        state = null;
        showList();
        editorFeedback.textContent = "";
        days.replaceChildren();
        upcoming.replaceChildren();
        load().catch(error => showSettingsToast(error.message, "danger"));
    });
    modal.addEventListener("hide.bs.modal", event => {
        if (busy || dialog.open) event.preventDefault();
        else bootstrap.Dropdown.getInstance(clock)?.hide();
    });
}

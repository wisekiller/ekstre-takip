import { setupCalendar, parseDate } from "./review_calendar.js?v=132c";
import { setupTimePicker } from "./time_picker.js?v=1";
import { apiRequest } from "../api.js?v=20261225-10";
import { money } from "../money.js?v=20261225-10";
import { initializeFilterMenus, setFilterValue } from "./filter_menu.js?v=20261225-10";
import { element, icon } from "./panel_controls.js?v=20261225-10";

const repeats = { once: "Tek sefer", daily: "Her gün", weekly: "Her hafta", monthly: "Her ay", yearly: "Her yıl" };
const actions = { paid: "Ödendi", edit: "Düzenle", snooze: "Ertele", pause: "Duraklat", resume: "Devam ettir", delete: "Sil" };
const fieldDate = iso => iso.split("-").reverse().join(".");
function isoDate(input) {
    if (!parseDate(input.value)) return null;
    const date = input.value.split(".").reverse().join("-");
    return date >= input.min && date <= input.max ? date : null;
}
const dateText = iso => iso.split("-").reverse().join("/");
const moveDay = (iso, n) => {
    const day = new Date(iso + "T00:00Z");
    day.setUTCDate(day.getUTCDate() + n);
    return day.toISOString().slice(0, 10);
};
const post = (path, data) => apiRequest("/reminders" + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

function paymentRow(item, today, notice = false) {
    const row = element("div", "reminder-row");
    const date = notice ? item.notified : item.until && item.until >= today ? item.until : item.due;
    const tile = element("time", "reminder-date");
    tile.dateTime = date;
    tile.setAttribute("aria-label", dateText(date));
    const month = new Date(date + "T12:00Z").toLocaleString("tr-TR", { month: "short", timeZone: "UTC" });
    tile.append(element("strong", "", date.slice(8)), month.toLocaleUpperCase("tr"));
    const copy = element("div", "reminder-copy");
    const detail = [dateText(date) + " · " + item.clock, repeats[item.repeat], item.amount ? money(item.amount) : ""];
    copy.append(element("strong", notice && item.unread ? "unread" : "", item.title),
        element("small", "", detail.filter(Boolean).join(" · ")));
    if (!notice && !item.paid) {
        const status = item.paused ? "Duraklatıldı" : item.until && item.until >= today ?
            "Ertelendi · " + dateText(item.until) : item.notified === item.due ? "Hatırlatıldı" : item.due < today ? "Tarihi geçti" :
            item.due === today ? "Bugün" : "";
        if (status) copy.append(element("small", "text-warning-emphasis", status));
    }
    row.append(tile, copy);
    return row;
}

function actionMenu(item, choose) {
    const menu = element("div", "dropdown");
    const trigger = element("button", "btn action-menu-button");
    trigger.type = "button";
    trigger.dataset.bsToggle = "dropdown";
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-label", item.title + " işlemleri");
    trigger.append(icon("three-dots-vertical"));
    const list = element("div", "dropdown-menu dropdown-menu-end");
    const options = item.paid ? ["delete"] : [...(item.days?.length ? ["paid"] : []), "edit", "snooze", item.paused ? "resume" : "pause", "delete"];
    for (const action of options) {
        const button = element("button", "dropdown-item", actions[action]);
        button.type = "button";
        button.classList.toggle("text-danger", action === "delete");
        button.addEventListener("click", () => choose(item, action));
        list.append(button);
    }
    menu.append(trigger, list);
    return menu;
}

export function initializeReminders(modal, refreshBadge) {
    const get = id => document.getElementById(id);
    const layout = modal.querySelector(".reminder-layout");
    const form = get("reminderForm");
    const title = get("paymentTitle");
    const due = get("paymentDue");
    const clock = get("paymentClock");
    const repeat = form.querySelector(".filter-menu");
    const preview = get("paymentPreview");
    const snooze = get("snoozeDate");
    const submit = get("saveReminder");
    const feedback = get("reminderFeedback");
    const paid = get("paidPayments");
    const upcoming = get("upcomingPayments");
    const inbox = get("paymentNotices");
    let state, selected, mode;
    let busy = false;
    let dirty = false;
    let loadId = 0;
    initializeFilterMenus(form);
    const frequency = repeat.querySelector("input");
    const setTime = setupTimePicker(clock, "Bildirim saati");
    setupCalendar(due);
    setupCalendar(snooze);
    let previousDate = "";
    function syncDate() {
        const daily = frequency.value === "daily";
        if (daily && !due.disabled) {
            previousDate = due.value;
            due.value = "";
        } else if (!daily && due.disabled) {
            due.value = previousDate;
        }
        due.disabled = daily;
        due.placeholder = daily ? "Her gün" : "gg.aa.yyyy";
    }
    frequency.addEventListener("change", syncDate);

    function message(text = "", error = false) {
        feedback.className = "small mt-2 " + (error ? "text-danger" : "text-success");
        feedback.textContent = text;
    }

    function showPreview() {
        preview.textContent = mode === "snooze" ? "Bildirim saati " + selected.clock : "";
    }

    function editor(item = null, action = "new", focus = true) {
        selected = item;
        mode = action;
        dirty = false;
        message();
        form.reset();
        const confirm = mode === "delete" || mode === "snooze";
        get("reminderFields").hidden = confirm;
        get("reminderAction").hidden = !confirm;
        get("snoozeFields").hidden = snooze.disabled = mode !== "snooze";
        get("reminderHeading").textContent = ({ new: "Yeni hatırlatma", edit: "Hatırlatmayı düzenle",
            delete: "Hatırlatmayı sil", snooze: "Bildirimi ertele" })[mode];
        get("reminderQuestion").textContent = mode === "delete" ?
            "“" + item.title + "” kaydı kalıcı olarak silinsin mi?" : item?.title ?? "";
        submit.querySelector("span").textContent = confirm ? actions[mode] : "Kaydet";
        submit.className = "btn " + (mode === "delete" ? "btn-modal-danger" : "btn-modal-submit");
        const today = state.now.slice(0, 10);
        snooze.dataset.today = due.dataset.today = today;
        snooze.min = moveDay(today, 1);
        snooze.value = fieldDate(snooze.min);
        snooze.max = moveDay(today, 365);
        title.value = item?.title ?? "";
        due.min = item && item.due < today ? item.due : today;
        due.disabled = false;
        due.max = "9998-12-31";
        due.value = item ? fieldDate(item.due) : "";
        setTime(item?.clock ?? "09:00");
        setFilterValue(repeat, item?.repeat ?? "once");
        syncDate();
        get("telegramHint").hidden = state.telegram;
        showPreview();
        if (focus) {
            form.scrollIntoView({ block: "nearest" });
            const target = { delete: get("cancelReminder"), snooze }[mode] ?? title;
            target.focus();
        }
    }

    function draw() {
        const today = state.now.slice(0, 10);
        for (const trigger of layout.querySelectorAll(".action-menu-button")) bootstrap.Dropdown.getInstance(trigger)?.dispose();
        const history = paid.querySelector("div");
        history.replaceChildren();
        upcoming.replaceChildren();
        inbox.replaceChildren();
        for (const item of state.items) {
            const row = paymentRow(item, today);
            row.append(actionMenu(item, choose));
            if (item.paid) history.prepend(row);
            else upcoming.append(row);
        }
        paid.hidden = !history.childElementCount;
        if (!upcoming.childElementCount) upcoming.append(element("p", "reminder-empty", "Henüz hatırlatma eklemediniz."));
        const notices = state.items.filter(item => item.notified && !item.paid && !item.paused)
            .sort((a,b) => b.notified.localeCompare(a.notified));
        for (const item of notices) inbox.append(paymentRow(item, today, true));
    }

    async function acknowledge() {
        if (!state || !get("inboxPane").classList.contains("active") || !modal.classList.contains("show")) return;
        const unread = state.items.filter(item => item.unread);
        if (!unread.length) return;
        for (const item of unread) item.unread = false;
        try {
            await post("/read", Object.fromEntries(unread.map(item => [item.id, item.notified])));
            await refreshBadge();
        } catch {
            for (const item of unread) item.unread = true;
            message("Hatırlatmalar okundu olarak işaretlenemedi.", true);
        }
    }

    async function load() {
        const id = ++loadId;
        submit.disabled = true;
        const result = await apiRequest("/reminders", { cache: "no-store" });
        if (id !== loadId) return;
        state = result;
        draw();
        editor(null, "new", false);
        submit.disabled = false;
        await acknowledge();
    }

    async function mutate(path, payload, success) {
        if (busy) return;
        busy = true;
        layout.inert = true;
        try {
            await post(path, payload);
            dirty = false;
            try {
                await load();
            } catch {
                message(success + " Listeyi yenilemek için pencereyi yeniden açın.", true);
                return;
            }
            message(success);
            await refreshBadge();
        } catch (error) {
            message(error.message, true);
        } finally {
            busy = false;
            layout.inert = false;
        }
    }

    function choose(item, action) {
        if (dirty) {
            message("Önce değişiklikleri kaydedin veya Vazgeç’e basın.", true);
            return;
        }
        if (["edit", "delete", "snooze"].includes(action)) return editor(item, action);
        const success = action === "paid" && item.repeat !== "once" ?
            "Ödendi. Sonraki dönem oluşturuldu." : "Hatırlatma güncellendi.";
        mutate("/" + item.id, { action, version: item.version }, success);
    }

    function changed() {
        dirty = true;
        message();
        showPreview();
    }
    form.addEventListener("input", changed);
    form.addEventListener("change", changed);
    form.addEventListener("submit", event => {
        event.preventDefault();
        if (!state || busy) return;
        if (mode === "delete" || mode === "snooze") {
            const payload = { action: mode, version: selected.version };
            if (mode === "snooze") {
                payload.until = isoDate(snooze);
                if (!payload.until) return message("Önümüzdeki bir yıldan bir gün seçin.", true);
            }
            return mutate("/" + selected.id, payload, mode === "delete" ? "Hatırlatma silindi." : "Bildirim ertelendi.");
        }
        const description = title.value.trim().replace(/\s*\n\s*/g, " ");
        if (!description) return message("Açıklama girin.", true);
        const daily = frequency.value === "daily";
        const date = daily ? undefined : isoDate(due);
        if (!daily && !date) return message("Geçerli bir bildirim tarihi seçin.", true);
        const when = date + "T" + clock.value;
        if (!daily && when < state.now.slice(0, 16) && (!selected || when !== selected.due + "T" + selected.clock)) {
            return message("Geçmiş bir saat seçtiniz. Bildirim tarihini ve saatini kontrol edin.", true);
        }
        mutate("", {
            id: selected?.id, version: selected?.version, title: description,
            amount: selected?.amount ?? null, due: date, clock: clock.value, repeat: frequency.value,
            days: !daily && selected?.days?.length ? selected.days : undefined, telegram: selected?.telegram ?? true,
        }, "Hatırlatma kaydedildi.");
    });
    get("cancelReminder").addEventListener("click", () => {
        editor(null, "new", false);
        title.focus();
    });
    get("inboxTab").addEventListener("shown.bs.tab", acknowledge);
    modal.addEventListener("shown.bs.modal", acknowledge);
    modal.addEventListener("show.bs.modal", () => {
        bootstrap.Tab.getOrCreateInstance(get("inboxTab")).show();
        if (dirty) return;
        state = null;
        message();
        inbox.replaceChildren();
        upcoming.replaceChildren();
        paid.hidden = true;
        load().catch(error => message(error.message, true));
    });
    modal.addEventListener("hide.bs.modal", event => {
        if (busy) event.preventDefault();
    });
}

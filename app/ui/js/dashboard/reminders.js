import { setupCalendar, parseDate } from "../shared/date_picker.js";
import { setupTimePicker } from "../shared/time_picker.js";
import { apiRequest } from "../api.js";
import { showSettingsToast } from "../shared/feedback.js";
import { showToast } from "../toast.js";
import { initializeFilterMenus, setFilterValue, element, icon } from "../shared/panel_controls.js";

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

const statuses = {
    paused: "Duraklatıldı", pending: "Gönderim bekliyor", processing: "Gönderiliyor",
    sent: "Gönderildi", dead: "Gönderilemedi", uncertain: "Teslim durumu belirsiz",
    skipped: "Telegram kapalıydı", cancelled: "Gönderim iptal edildi", historical: "Geçmiş kayıt",
};

const post = (path, data) => apiRequest("/reminders" + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

function deadlineRow(statement) {
    const row = element("div", "reminder-row statement-deadline");
    const badge = element("span", "reminder-date");
    badge.append(icon("credit-card"));
    const copy = element("div", "reminder-copy");
    const card = statement.card ? " · •••• " + statement.card : "";
    copy.append(element("strong", "", statement.bank + card), element("small", "", "Ekstre son ödeme tarihi"));
    row.append(badge, copy);
    return row;
}

function reminderRow(item, editor, expired) {
    const row = element("div", "reminder-row");
    row.classList.toggle("expired", expired);
    const copy = element("div", "reminder-copy");
    const detail = [repeats[item.repeat], statuses[item.status]];
    copy.append(element("strong", "", item.title), element("small", "", detail.filter(Boolean).join(" · ")));
    row.append(element("time", "reminder-date", item.clock), copy, actionMenu(item, editor, expired));
    return row;
}

function actionMenu(item, choose, expired) {
    const menu = element("div", "dropdown statement-actions");
    const trigger = element("button", "btn action-menu-button");
    trigger.type = "button";
    trigger.dataset.bsToggle = "dropdown";
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-label", item.title + " işlemleri");
    trigger.append(icon("three-dots-vertical"));
    const list = element("div", "dropdown-menu dropdown-menu-end");
    for (const action of expired ? ["delete"] : Object.keys(actions)) {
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
    const title = get("reminderTitle");
    const due = get("reminderDate");
    const clock = get("reminderTime");
    const repeat = form.querySelector(".filter-menu");
    const preview = get("reminderValidation");
    const submit = get("saveReminder");
    const editorFeedback = get("editorFeedback");
    const days = get("agendaDays");
    const upcoming = get("selectedDayReminders");
    const deadlines = new Map();
    const entries = new Map();
    const scope = get("reminderScope");
    const following = get("reminderFollowing");
    let autoClock = false;
    let clockTimer;
    let warnedTime;
    let activeDay;
    let expiryTimer;
    let state, selected, mode;
    let busy = false;
    let loadId = 0;
    initializeFilterMenus(form);
    const frequency = repeat.querySelector("input");
    // Sunucunun yerel saatini tarayıcının saat diliminden bağımsız ilerlet.
    let timeOffset;
    const now = () => new Date(Date.now() + timeOffset).toISOString().slice(0, 16);
    function minimumTime() {
        if (!state) return "00:00";
        const current = now();
        return isoDate(due) === current.slice(0, 10) ? current.slice(11) : "00:00";
    }
    const setTime = setupTimePicker(clock, "Bildirim saati", minimumTime);
    setupCalendar(due);
    function syncScope() {
        const single = !scope.hidden && !following.checked;
        get("repeatField").hidden = single;
        due.disabled = mode !== "edit" || (!single && frequency.value === "daily");
        if (mode === "delete") {
            const target = following.checked ? "bu ve sonraki tüm tekrarları" : fieldDate(selected.due) + " tarihli kaydı";
            get("reminderQuestion").textContent = "“" + selected.title + "” için " + target + " silinsin mi?";
        }
    }
    frequency.addEventListener("change", syncScope);
    following.addEventListener("change", syncScope);
    clock.addEventListener("change", () => { autoClock = false; });

    let lastMinute;
    function updateClock() {
        const current = now();
        if (current === lastMinute) return;
        lastMinute = current;
        due.min = due.dataset.today = current.slice(0, 10);
        if (autoClock) setTime(current.slice(11));
        validate();
    }
    const pastTime = "Geçmiş bir saat seçtiniz. Bildirim tarihini ve saatini kontrol edin.";
    function warnPastTime(when) {
        if (warnedTime === when) return;
        warnedTime = when;
        showToast("settings", pastTime, "danger", get("reminderToasts"));
    }

    function validate() {
        get("titleCount").textContent = title.value.length + " / " + title.maxLength;
        const date = isoDate(due);
        const when = date + "T" + clock.value;
        const past = state && mode !== "delete" && date && when < now();
        if (past) warnPastTime(when);
        else warnedTime = null;
        const tooLong = title.value.length > title.maxLength;
        get("titleCount").classList.toggle("text-danger", tooLong);
        preview.textContent = due.value.length === 10 && !date ?
            "Geçerli bir bildirim tarihi seçin." : "";
        submit.disabled = !state || (mode !== "delete" &&
            (past || tooLong || !title.value.trim() || !clock.value || !date || Boolean(preview.textContent)));
    }

    function showList() {
        clearInterval(clockTimer);
        for (const trigger of dialog.querySelectorAll('[data-bs-toggle="dropdown"]')) {
            bootstrap.Dropdown.getInstance(trigger)?.hide();
        }
        for (const toast of get("reminderToasts").children) bootstrap.Toast.getInstance(toast)?.hide();
        dialog.close();
        create.disabled = !state || activeDay < now().slice(0, 10);
    }

    function isExpired(item, current = now()) {
        return item.due + "T" + item.clock < current ||
            Boolean(item.status && !["scheduled", "paused"].includes(item.status));
    }

    const denied = "Telegram yetkiniz yok. Lütfen yöneticinizle görüşün.";
    function editor(item = null, action = "new") {
        if (!state || busy) return;
        if (state.can_telegram === false) {
            showSettingsToast(denied, "danger");
            return;
        }
        ++loadId;
        if (action === "edit" && isExpired(item)) {
            showDay(activeDay);
            return;
        }
        selected = item;
        mode = action;
        editorFeedback.textContent = "";
        form.reset();
        const confirm = mode === "delete";
        title.disabled = confirm;
        get("reminderFields").hidden = confirm;
        get("reminderAction").hidden = !confirm;
        get("reminderHeading").querySelector("span").textContent = ({ new: "Yeni hatırlatma", edit: "Hatırlatmayı düzenle",
            delete: "Hatırlatmayı sil" })[mode];
        scope.hidden = !item || item.repeat === "once" || isExpired(item);
        submit.querySelector("span").textContent = confirm ? actions[mode] : item?.status === "paused" ? "Kaydet ve etkinleştir" : "Kaydet";
        submit.className = "btn " + (mode === "delete" ? "btn-modal-danger" : "btn-modal-submit");
        const today = now().slice(0, 10);
        due.dataset.today = today;
        title.value = item?.title ?? "";
        due.min = item && item.due < today ? item.due : today;
        autoClock = !item;
        lastMinute = now();
        due.max = "9998-12-31";
        due.value = fieldDate(item?.due ?? activeDay);
        setTime(item?.clock ?? now().slice(11));
        setFilterValue(repeat, item?.repeat ?? "once");
        syncScope();
        get("newReminderHint").hidden = mode !== "new";
        get("newReminderHint").textContent = get("agendaHint").textContent;
        get("telegramHint").hidden = state.telegram || mode === "new";
        validate();
        dialog.showModal();
        if (!confirm) clockTimer = setInterval(updateClock, 1000);
        dialog.scrollTop = 0;
        (confirm ? get("cancelReminder") : title).focus({ preventScroll: true });
    }

    function draw(day) {
        if (!state) return;
        const first = utcDay(day.slice(0, 8) + "01");
        const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
        get("agendaMonth").textContent = monthLabel.format(first);
        days.replaceChildren();
        for (let n = 1; n <= last; n++) {
            const iso = day.slice(0, 8) + String(n).padStart(2, "0");
            const count = entries.get(iso)?.length || 0;
            const bills = deadlines.get(iso)?.length || 0;
            const button = element("button", "", n);
            button.type = "button";
            button.dataset.date = iso;
            button.tabIndex = -1;
            button.setAttribute("aria-pressed", "false");
            const label = dayLabel.format(utcDay(iso)) + ", " + count + " hatırlatma";
            button.setAttribute("aria-label", bills ? label + ", " + bills + " ekstre" : label);
            if (n === 1) button.style.gridColumnStart = (first.getUTCDay() + 6) % 7 + 1;
            if (count || bills) button.classList.add("has-reminders");
            days.append(button);
        }
        showDay(day);
    }

    function showDay(day) {
        clearTimeout(expiryTimer);
        activeDay = day;
        const current = now();
        const today = current.slice(0, 10);
        create.disabled = day < today;
        const marked = days.querySelector("[aria-current]");
        if (marked?.dataset.date !== today) {
            marked?.removeAttribute("aria-current");
            days.querySelector('[data-date="' + today + '"]')?.setAttribute("aria-current", "date");
        }
        const previous = days.querySelector('[aria-pressed="true"]');
        if (previous) {
            previous.tabIndex = -1;
            previous.setAttribute("aria-pressed", "false");
        }
        const button = days.querySelector('[data-date="' + day + '"]');
        button.tabIndex = 0;
        button.setAttribute("aria-pressed", "true");
        for (const trigger of upcoming.querySelectorAll(".action-menu-button")) bootstrap.Dropdown.getInstance(trigger)?.dispose();
        upcoming.replaceChildren();
        get("agendaDate").textContent = dayLabel.format(utcDay(day));
        for (const statement of deadlines.get(day) || []) upcoming.append(deadlineRow(statement));
        let nextExpiry;
        for (const item of entries.get(day) || []) {
            const when = day + "T" + item.clock;
            const expired = isExpired(item, current);
            if (!expired && !nextExpiry) nextExpiry = when;
            upcoming.append(reminderRow(item, editor, expired));
        }
        const midnight = Date.parse(today + "T00:00Z") + 86400000;
        const refresh = nextExpiry && day === today ? Date.parse(nextExpiry + "Z") + 60000 : midnight;
        expiryTimer = setTimeout(() => showDay(day), refresh - (Date.now() + timeOffset));
        if (!upcoming.childElementCount) upcoming.append(element("p", "reminder-empty", "Bu gün için kayıt yok."));
    }

    async function selectDay(day) {
        if (!state || day < "1000-01-01" || day > "9998-12-31") return;
        if (day.slice(0, 7) === activeDay.slice(0, 7)) {
            ++loadId;
            showDay(day);
        } else {
            try {
                if (!await load(day)) return;
            } catch (error) {
                showSettingsToast(error.message, "danger");
                return;
            }
        }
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
        selectDay(isoDay(next));
    }
    get("previousReminderMonth").onclick = () => moveMonth(-1);
    get("nextReminderMonth").onclick = () => moveMonth(1);
    get("todayReminder").onclick = () => state && selectDay(now().slice(0, 10));
    create.addEventListener("click", () => editor());

    async function load(day) {
        const id = ++loadId;
        submit.disabled = true;
        const query = day ? "?month=" + day.slice(0, 7) : "";
        const result = await apiRequest("/reminders" + query, { cache: "no-store" });
        if (id !== loadId) return false;
        state = result;
        for (const [map, rows] of [[deadlines, result.statements], [entries, result.items]]) {
            map.clear();
            for (const row of rows) {
                if (!map.has(row.due)) map.set(row.due, []);
                map.get(row.due).push(row);
            }
        }
        for (const group of entries.values()) group.sort((a, b) => a.clock.localeCompare(b.clock));
        get("agendaHint").textContent = result.can_telegram === false ? denied : result.telegram
            ? "Hatırlatmalar seçtiğiniz gün ve saatte Telegram üzerinden gönderilir."
            : "Hatırlatmaları Telegram’dan almak için Ayarlar → Entegrasyonlar bölümünden Telegram’ı etkinleştirin.";
        timeOffset = Date.parse(result.now.split("+")[0] + "Z") - Date.now();
        draw(day || now().slice(0, 10));
        showList();
        return true;
    }

    async function mutate(path, payload, success) {
        if (busy) return;
        busy = true;
        form.inert = true;
        try {
            await post(path, payload);
            showList();
            try {
                await load(payload.due || activeDay);
            } catch {
                showSettingsToast(success + " Listeyi yenilemek için pencereyi yeniden açın.", "danger");
                return;
            }
            showSettingsToast(success);
        } catch (error) {
            if (error.message.startsWith("Geçmiş bir saat")) {
                warnPastTime(payload.due + "T" + payload.clock);
                submit.disabled = true;
            } else if (error.message === denied) {
                showToast("settings", denied, "danger", get("reminderToasts"));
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
        const change = selected ? {
            version: selected.version, occurrence: selected.due, following: following.checked,
        } : {};
        if (mode === "delete") return mutate("/" + selected.id, change, "Hatırlatma silindi.");
        const description = title.value.trim().replace(/\s*\n\s*/g, " ");
        mutate("", {
            ...change, id: selected?.id, title: description, due: isoDate(due),
            clock: clock.value, repeat: get("repeatField").hidden ? "once" : frequency.value,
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
    modal.addEventListener("show.bs.modal", event => {
        const direct = event.relatedTarget?.id === "telegramReminders";
        state = null;
        showList();
        editorFeedback.textContent = "";
        days.replaceChildren();
        upcoming.replaceChildren();
        const tab = get(direct ? "reminderTab" : "inboxTab");
        if (direct && tab.classList.contains("active")) loadCalendar();
        else bootstrap.Tab.getOrCreateInstance(tab).show();
    });
    function loadCalendar() {
        if (!state) load().catch(error => showSettingsToast(error.message, "danger"));
    }
    get("reminderTab").addEventListener("shown.bs.tab", loadCalendar);
    modal.addEventListener("hidden.bs.modal", () => {
        ++loadId;
        clearTimeout(expiryTimer);
    });
    modal.addEventListener("hide.bs.modal", event => {
        if (busy || dialog.open) event.preventDefault();
        else bootstrap.Dropdown.getInstance(clock)?.hide();
    });
}

import { initializeFilterMenus, setFilterValue, element, icon } from "../shared/panel_controls.js";
import { parseDate, setupCalendar } from "../shared/date_picker.js";
import { apiRequest } from "../api.js";
import { setListMessage } from "../shared/feedback.js";

function activity(log, today) {
    const row = element("div", "line act");
    const time = element("time", "", log.time);
    if (!today) time.prepend(element("small", "", log.created_at.split(" ")[0]));
    const who = element("span", "who", log.username);
    if (log.client_ip !== "-") who.append(element("small", "", log.client_ip));
    row.append(time, element("span", "action", log.action), who, element("span", "msg", log.details));
    return row;
}

function details(record) {
    const panel = element("div", "detail");
    if (record.reason || record.context) {
        const reason = element("div", "reason");
        reason.append(element("small", "", "Neden"), element("strong", "", record.reason || record.context));
        if (record.context && record.context !== record.reason)
            reason.append(element("small", "", record.context));
        panel.append(reason);
    }
    const fields = element("div", "detail-fields");
    const values = [
        ["Sürüm", record.version && "v" + record.version],
        ["Görev", record.task],
        ["Gecikme", record.delay_ms != null ? record.delay_ms + " ms" : null],
        ["Tolerans", record.tolerance_ms != null ? record.tolerance_ms + " ms" : null],
        ["Tarama", record.scan_type],
        ["Aşama", record.stage],
        ["İşlem", record.operation],
        ["Süre", record.duration_ms != null ? record.duration_ms + " ms" : null],
        ["API isteği süresi", record.api_duration_ms != null ? record.api_duration_ms + " ms" : null],
        ["Kuyrukta bekleme", record.wait_ms != null ? record.wait_ms + " ms" : null],
        ["Zaman aşımı", record.timeout_seconds != null ? record.timeout_seconds + " sn" : null],
        ["API denemesi", record.api_attempt && record.api_attempt + " / " + record.api_maximum],
        ["Gönderim kimliği", record.delivery_id],
        ["HTTP durumu", record.http_status],
        ["Hesap kimliği", record.account_id],
        ["Yeniden deneme", record.retry_after_seconds != null ? record.retry_after_seconds + " sn" : null],
        ["Hata türü", record.error],
        ["İş kimliği", record.job],
        [
            "Deneme",
            record.attempt && (record.maximum ? record.attempt + " / " + record.maximum : record.attempt),
        ],
        ["İş durumu", record.state],
        ["Kayıt sayısı", record.count],
    ];
    for (const [label, value] of values) {
        if (value == null) continue;
        const cell = element("div");
        cell.append(element("small", "", label), element("strong", "", value));
        fields.append(cell);
    }
    if (fields.childElementCount) panel.append(fields);
    const trace = element("div", "trace font-monospace");
    const chain = [record.error, ...(record.causes || [])].filter(Boolean).join(" → ");
    const location = record.source && record.line ? record.source + " · Satır " + record.line : record.source || (record.line ? "Satır " + record.line : null);
    trace.append(
        element("b", "", chain || record.module),
        element("div", "", record.message),
        element("small", "", location || record.time),
    );
    const origin = record.origin && record.origin + " · Satır " + record.origin_line;
    if (origin) trace.append(element("small", "", "Hata konumu · " + origin));
    const report = [
        ["Uygulama", "Ekstre Takip"],
        ["Zaman", record.time], ["Seviye", record.level], ["Modül", record.module],
        ["Olay kodu", record.code], ["Mesaj", record.message], ["Neden", record.reason],
        ["Bağlam", record.context], ...values, ["Hata zinciri", chain],
        ["Hata konumu", origin], ["Log konumu", location],
    ].filter(([, value]) => value != null && value !== "")
        .map(([label, value]) => label + ": " + value).join("\n");
    const actions = element("div", "detail-actions");
    const note = element("span");
    note.setAttribute("role", "status");
    note.append(icon("shield-lock"), " Hassas bilgiler gizlendi.");
    const copy = element("button", "tool");
    copy.append(icon("copy"), " Ayrıntıları kopyala");
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(report);
            note.textContent = "Ayrıntılar kopyalandı.";
        } catch {
            const fallback = panel.querySelector("textarea") || element("textarea", "form-control font-monospace small mt-2");
            fallback.readOnly = true;
            fallback.rows = 6;
            fallback.setAttribute("aria-label", "Kopyalanacak kayıt ayrıntıları");
            fallback.value = report;
            panel.append(fallback);
            fallback.select();
            note.textContent = "Seçili metni elle kopyalayabilirsiniz.";
        }
    });
    actions.append(note, copy);
    panel.append(trace, actions);
    return panel;
}

function technical(record, today, pause) {
    const wrap = element("div");
    const row = element("button", "line");
    row.setAttribute("aria-expanded", "false");
    const time = element("time", "", record.time.slice(11, 19));
    time.dateTime = record.time;
    if (!today) time.prepend(element("small", "", record.time.slice(0, 10).split("-").reverse().join(".")));
    const chevron = icon("chevron-down");
    row.append(
        time,
        element("span", "lev " + record.level, record.level),
        element("span", "", record.module),
        element("span", "msg", record.message),
        chevron,
    );
    row.addEventListener("click", () => {
        const expanded = row.classList.toggle("chosen");
        row.setAttribute("aria-expanded", String(expanded));
        chevron.className = "bi bi-chevron-" + (expanded ? "up" : "down");
        if (expanded) {
            pause();
            wrap.append(details(record));
        } else wrap.lastElementChild.remove();
    });
    wrap.append(row);
    return wrap;
}

export function initializeLogs() {
    const modal = document.getElementById("activityLogModal");
    if (!modal) return;
    const find = (s) => modal.querySelector(s);
    const tabs = modal.querySelectorAll("[data-view]");
    initializeFilterMenus(modal);
    const dates = modal.querySelectorAll("[data-dates] input");
    for (const input of dates) setupCalendar(input);
    function dateValue(name) {
        const value = find('input[name="' + name + '"]').value;
        return parseDate(value) ? value.split(".").reverse().join("-") : "";
    }
    const list = find("#activityLogList"),
        more = find(".pager"),
        status = find(".foot span");
    const search = find('[type="search"]'),
        period = find('[name="period"]');
    const live = find("[data-live]");
    let system = false,
        paused = false,
        open = false,
        timer,
        request,
        revision = "",
        offset = 0;
    function filters() {
        const data = { period: period.value, search: search.value.trim() };
        if (period.value === "custom") {
            data.start = dateValue("start");
            data.end = dateValue("end");
        }
        if (system) {
            data.page_only = period.value === "all";
            data.level = find('[name="level"]').value;
            data.module = find('[name="module"]').value;
        } else data.category = find('[name="category"]').value;
        return data;
    }
    function cancel() {
        clearTimeout(timer);
        request?.abort();
        request = null;
        more.disabled = false;
    }
    const canFollow = () => system && (period.value === "today" || period.value === "all");
    function updateLive() {
        if (!live) return;
        find(".log-live-controls").hidden = !canFollow();
        const label = find(".live");
        label.classList.toggle("paused", paused);
        label.replaceChildren(element("span"), paused ? "Takip duraklatıldı" : "Canlı takip");
        live.replaceChildren(icon(paused ? "play-fill" : "pause-fill"), paused ? "Devam et" : "Duraklat");
    }
    function pause() {
        if (!system || paused) return;
        paused = true;
        cancel();
        updateLive();
    }
    function paint(data, append) {
        if (!append) list.replaceChildren();
        const today = period.value === "today";
        for (const item of data.logs)
            list.append(system ? technical(item, today, pause) : activity(item, today));
        offset = list.childElementCount;
        if (!offset) setListMessage(list, "Bu filtrelerle eşleşen kayıt yok.");
        const count =
            data.total == null
                ? offset.toLocaleString("tr-TR") + " kayıt gösteriliyor"
                : data.total.toLocaleString("tr-TR") + (system ? " kayıt" : " işlem");
        status.textContent = count + " · " + find('[data-filter="period"] [data-selected]').textContent;
        more.hidden = !data.has_more;
        revision = data.revision || "";
    }
    async function load(mode = "reset") {
        cancel();
        if (!open) return;
        const url = system ? modal.dataset.systemUrl : modal.dataset.activityUrl;
        if (!url) {
            setListMessage(
                list,
                "Log servisi yüklü değil. Uygulama sunucusunu güncelleyip yeniden başlatın.",
                false,
                "error",
            );
            more.hidden = true;
            status.textContent = "";
            return;
        }
        const params = filters();
        if (params.period === "custom" && (!params.start || !params.end)) {
            setListMessage(list, "Başlangıç ve bitiş tarihini seçin.");
            more.hidden = true;
            status.textContent = "";
            return;
        }
        if (mode === "reset") {
            setListMessage(list, "Kayıtlar yükleniyor…", true);
            status.textContent = "";
            more.hidden = true;
            revision = "";
        }
        if (mode === "more") params.offset = offset;
        if (mode === "poll") params.revision = revision;
        const controller = new AbortController();
        request = controller;
        more.disabled = true;
        try {
            const data = await apiRequest(url, {
                method: "POST",
                signal: controller.signal,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(params),
            });
            if (request === controller && !data.unchanged) paint(data, mode === "more");
        } catch (error) {
            if (request !== controller) return;
            revision = "";
            if (error.status === 404) {
                pause();
                more.hidden = true;
                status.textContent = "";
                setListMessage(
                    list,
                    "Log servisi bulunamadı. Sunucu sürümünü kontrol edip sayfayı yenileyin.",
                    false,
                    "error",
                );
            } else if (mode === "reset") setListMessage(list, error.message, false, "error");
            else status.textContent = "Kayıtlar güncellenemedi.";
        } finally {
            if (request === controller) {
                request = null;
                more.disabled = false;
                if (canFollow() && !paused && !document.hidden) timer = setTimeout(() => load("poll"), 5000);
            }
        }
    }
    const ranges = new Map();
    function changeView(next) {
        if (open)
            ranges.set(system, { period: period.value, dates: Array.from(dates, (input) => input.value) });
        system = next;
        const range = ranges.get(system);
        setFilterValue(period.closest(".filter-menu"), range?.period || "all");
        dates.forEach((input, index) => (input.value = range?.dates[index] || ""));
        find("[data-dates]").hidden = period.value !== "custom";
        open = true;
        paused = false;
        tabs.forEach((tab) => {
            const on = system === (tab.dataset.view === "system");
            tab.classList.toggle("on", on);
            tab.setAttribute("aria-pressed", String(on));
        });
        find('[data-filter="category"]').hidden = system;
        find(".title.act").hidden = system;
        find(".line.title:not(.act)").hidden = !system;
        modal.querySelectorAll("[data-technical]").forEach((item) => (item.hidden = !system));
        search.placeholder = system ? "Sistem kayıtlarında ara..." : "İşlem kayıtlarında ara...";
        search.value = "";
        updateLive();
        load();
    }
    tabs.forEach((tab) => tab.addEventListener("click", () => changeView(tab.dataset.view === "system")));
    modal.querySelectorAll('.log-tools input:not([type="search"])').forEach((input) =>
        input.addEventListener("change", () => {
            find("[data-dates]").hidden = period.value !== "custom";
            updateLive();
            load();
        }),
    );
    search.addEventListener("input", () => {
        cancel();
        revision = "";
        more.hidden = true;
        if (search.value) timer = setTimeout(load, 300);
        else load();
    });
    find("[data-reset-logs]").addEventListener("click", () => {
        const filters = [...modal.querySelectorAll(".filter-menu:not([hidden])")];
        const isDefault = menu => menu.querySelector("input").value === menu.querySelector("[data-value]").dataset.value;
        if (!search.value && filters.every(isDefault) && ![...dates].some(input => input.value)) return;
        for (const menu of filters) {
            setFilterValue(menu, menu.querySelector("[data-value]").dataset.value);
        }
        search.value = "";
        dates.forEach((input) => (input.value = ""));
        ranges.delete(system);
        find("[data-dates]").hidden = true;
        updateLive();
        load();
    });
    more.addEventListener("click", () => {
        pause();
        load("more");
    });
    live?.addEventListener("click", () => {
        if (!paused) {
            pause();
            return;
        }
        paused = false;
        updateLive();
        load();
    });
    modal.addEventListener("show.bs.modal", () => {
        ranges.clear();
        changeView(false);
    });
    modal.addEventListener("hide.bs.modal", () => {
        open = false;
        cancel();
    });
    modal.addEventListener("hidden.bs.modal", () => list.replaceChildren());
    document.addEventListener("visibilitychange", () => {
        if (!open || !canFollow() || paused) return;
        if (document.hidden) cancel();
        else load("poll");
    });
}

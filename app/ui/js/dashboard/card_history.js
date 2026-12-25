import { apiRequest } from "../api.js?v=20261225-10";
import { money } from "../money.js?v=20261225-10";

const el = (id) => document.getElementById(id);
const period = (m) => m.label + " " + m.year;

function selectedPayments(months) {
    const records = months.flatMap((month) => month.records);
    const known = records.filter((record) => record.payment != null);
    return {
        count: records.length,
        missing: months
            .toReversed()
            .flatMap((month) =>
                month.records
                    .filter((record) => record.payment == null)
                    .map((record) => ({ period: period(month), cut: record.cut })),
            ),
        paid: known.length ? known.reduce((sum, record) => sum + record.payment, 0) : null,
    };
}

function showPaymentSummary(totals) {
    const missing = totals.missing;
    const hint = el("historyMissing");
    bootstrap.Tooltip.getInstance(hint)?.dispose();
    el("historyPaid").textContent = totals.paid === null ? "—" : money(totals.paid);
    el("historyCount").textContent = totals.count + " ekstre";
    el("historyMissingGroup").hidden = !missing.length;
    if (!missing.length) return;
    hint.textContent = missing.length + " ödeme tutarı eksik";
    // Uzun listelerde kesim tarihlerini ikişerli göster.
    const lines =
        missing.length <= 10
            ? missing.map((item) => item.period + " · " + item.cut)
            : Array.from({ length: Math.ceil(missing.length / 2) }, (_, i) =>
                  missing
                      .slice(i * 2, i * 2 + 2)
                      .map((item) => item.cut)
                      .join("  ·  "),
              );
    new bootstrap.Tooltip(hint, {
        trigger: "hover focus",
        container: "body",
        placement: "bottom",
        animation: false,
        customClass: "app-tooltip history-missing-tooltip",
        title: "Ödeme tutarı eksik ekstreler\n" + lines.join("\n"),
    });
}

function fitMonthLabels(bars) {
    const count = bars.childElementCount;
    if (!count || !bars.clientWidth) return;
    // Tüm aylar seçilebilir kalır. Dar alanda ilk ve son etiket daima görünür.
    const spacing = bars.clientWidth < 360 ? 26 : 32;
    const step = Math.ceil((spacing * count) / bars.clientWidth);
    const slots = Math.min(count, Math.max(2, 1 + Math.floor((count - 1) / step)));
    const visible = new Set([0]);
    for (let i = 1; i < slots; i++) visible.add(Math.round((i * (count - 1)) / (slots - 1)));
    bars.classList.toggle("compact-labels", slots < count);
    Array.from(bars.children).forEach((button, i) => (button.lastElementChild.hidden = !visible.has(i)));
}

function setChartView(trend) {
    el("historyBars").parentElement.classList.toggle("is-trend", trend);
    el("historyColumns").setAttribute("aria-pressed", String(!trend));
    el("historyTrend").setAttribute("aria-pressed", String(trend));
}

function renderHistory(months, paid, selectedMonth) {
    const values = months.map((month) => {
        if (!paid) return month.debt;
        const known = month.records.filter((item) => item.payment != null);
        return known.length ? known.reduce((sum, item) => sum + item.payment, 0) : null;
    });
    const bars = el("historyBars");
    const list = el("historyCardList");
    for (const button of bars.children) bootstrap.Tooltip.getInstance(button)?.dispose();
    bars.replaceChildren();
    list.replaceChildren();
    const peak = Math.max(0, ...values);
    const unit = 10 ** Math.floor(Math.log10(Math.max(1, peak / 4)));
    const step = Math.max(1, Math.ceil(peak / 4 / unit) * unit);
    const max = step * 4;
    const axis = el("historyAxis");
    axis.replaceChildren();
    for (let i = 0; i <= 4; i++) {
        const label = document.createElement("span");
        const tick = (step * i) / 100;
        label.textContent = tick
            .toLocaleString("tr-TR", { notation: "compact", maximumFractionDigits: 2 })
            .replace(/\s*B$/, " bin");
        label.style.top = 100 - i * 25 + "%";
        axis.append(label);
    }
    const width = Math.max(...Array.from(axis.children, (child) => child.offsetWidth));
    bars.parentElement.style.setProperty("--axis-space", width + 10 + "px");
    bars.setAttribute("aria-label", paid ? "Aylara göre ödenen tutar" : "Aylara göre ekstre borcu");
    const points = [];
    function select(column) {
        bars.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
        column.setAttribute("aria-pressed", "true");
        for (const row of list.rows) {
            const selected = row.dataset.month === column.dataset.month;
            row.classList.toggle("is-selected", selected);
            row.querySelector("button").setAttribute("aria-pressed", String(selected));
        }
    }
    for (const [index, month] of months.entries()) {
        const column = document.createElement("button");
        column.type = "button";
        column.dataset.month = month.key;
        const bar = document.createElement("span");
        const label = document.createElement("small");
        label.textContent =
            month.label.slice(0, 3) + (months.length > 12 ? "\n’" + String(month.year).slice(-2) : "");
        const value = values[index];
        const partial = paid && month.records.some((item) => item.payment == null);
        const missing = month.records.length ? "Ödeme bilgisi yok" : "Ekstre yok";
        const text =
            period(month) +
            " • " +
            (value === null ? missing : money(value) + (partial ? " (bilinen ödemeler)" : ""));
        column.setAttribute("aria-label", text);
        column.setAttribute("aria-pressed", "false");
        column.addEventListener("click", () => {
            bootstrap.Tooltip.getInstance(column)?.hide();
            select(column);
        });
        column.classList.toggle("history-missing", value === null);
        if (value !== null) {
            const ratio = value / max;
            const height = 100 * ratio;
            points.push({ x: (100 * (index + 0.5)) / months.length, y: 100 - height });
            bar.style.setProperty("--bar-height", 100 * ratio + "%");
            bar.style.setProperty("--dot-height", height + "%");
            bar.style.setProperty("--delay", index * Math.min(35, 390 / months.length) + "ms");
        }
        column.append(bar, label);
        bars.append(column);
        new bootstrap.Tooltip(column, {
            title: text,
            customClass: "app-tooltip",
            trigger: "hover focus",
            container: "body",
            animation: false,
        });
        const group = [];
        for (const item of month.records) {
            const row = document.createElement("tr");
            row.dataset.month = month.key;
            const date = document.createElement("button");
            date.type = "button";
            date.textContent = item.cut;
            row.insertCell().append(date);
            row.insertCell().textContent = item.due;
            const amount = row.insertCell();
            amount.className = "text-end fw-semibold";
            amount.textContent = money(item.amount);
            const payment = row.insertCell();
            payment.className = "text-end fw-semibold";
            if (item.payment == null) {
                payment.textContent = "—";
                payment.setAttribute("aria-label", "Ödeme tutarı bilinmiyor");
            } else {
                payment.textContent = money(item.payment);
                payment.classList.add("history-payment");
            }
            row.addEventListener("click", () => select(column));
            group.push(row);
        }
        list.prepend(...group);
    }
    fitMonthLabels(bars);
    // Eksik aylar için sıfır değer üretmeden, yalnız bilinen tutarları birleştir.
    const line = points.map(({ x, y }, i) => (i ? "L" : "M") + x + " " + y).join(" ");
    el("historyTrendLine").setAttribute("d", line);
    el("historyTrendArea").setAttribute(
        "d",
        points.length < 2 ? "" : line + " L" + points.at(-1).x + " 100 L" + points[0].x + " 100 Z",
    );
    const selected = months.findIndex((month) => month.key === selectedMonth);
    select(bars.children[selected >= 0 ? selected : months.findLastIndex((month) => month.records.length)]);
}

function monthNumber(value) {
    const [year, month] = value.split("-").map(Number);
    return year * 12 + month - 1;
}

function setupMonthPicker(modal, load) {
    const toggle = el("historyRange"),
        grid = el("historyMonths");
    const dropdown = bootstrap.Dropdown.getOrCreateInstance(toggle);
    const wide = window.matchMedia("(min-width: 576px)");
    // Ay seçimi için her takvim bir yılın 12 ayını gösterir.
    const calendarCount = () => (wide.matches ? Number(toggle.dataset.bsDisplayMonthsCount) : 1);
    const names = new Intl.DateTimeFormat("tr-TR", { month: "long" });
    let year, first, start, end;
    function draw() {
        grid.replaceChildren();
        for (let y = year; y < year + calendarCount(); y++) {
            const group = document.createElement("div");
            const label = document.createElement("strong");
            label.textContent = y;
            group.append(label);
            for (let i = 0; i < 12; i++) {
                const key = y + "-" + String(i + 1).padStart(2, "0");
                const button = document.createElement("button");
                button.type = "button";
                button.className = "btn btn-sm";
                button.dataset.period = key;
                button.textContent = names.format(new Date(y, i, 1));
                button.setAttribute("aria-label", button.textContent + " " + y);
                group.append(button);
            }
            grid.append(group);
        }
        refresh();
    }
    function refresh() {
        el("historyPrompt").textContent = (first ? "Bitiş" : "Başlangıç") + " ayını seçin · En fazla 24 ay";
        const limit = first ? monthNumber(first) : null;
        for (const button of grid.querySelectorAll("button")) {
            const key = button.dataset.period;
            button.disabled = first !== null && Math.abs(monthNumber(key) - limit) >= 24;
            button.setAttribute("aria-pressed", String(first ? key === first : key === start || key === end));
            button.classList.toggle("in-range", !first && key > start && key < end);
        }
        el("historyPrev").disabled = year <= 1000 || (first !== null && year * 12 <= limit - 23);
        const nextYear = year + calendarCount();
        el("historyNext").disabled = nextYear > 9999 || (first !== null && nextYear * 12 > limit + 23);
    }
    toggle.addEventListener("show.bs.dropdown", () => {
        first = null;
        year = Number(end.slice(0, 4)) - calendarCount() + 1;
        draw();
    });
    wide.addEventListener("change", () => {
        if (toggle.getAttribute("aria-expanded") !== "true") return;
        year += wide.matches ? -1 : 1;
        draw();
    });
    el("historyPrev").addEventListener("click", () => {
        year--;
        draw();
    });
    el("historyNext").addEventListener("click", () => {
        year++;
        draw();
    });
    grid.addEventListener("click", (event) => {
        const key = event.target.dataset.period;
        if (!key || event.target.disabled) return;
        if (!first) {
            first = key;
            refresh();
            return;
        }
        const [start, end] = [first, key].sort();
        dropdown.hide();
        toggle.focus();
        load("?" + new URLSearchParams({ start, end }));
    });
    modal.addEventListener("hide.bs.modal", () => dropdown.hide());
    return (months) => {
        start = months[0].key;
        end = months.at(-1).key;
        const text =
            months.length === 1 ? period(months[0]) : period(months[0]) + " - " + period(months.at(-1));
        el("historyCardRange").textContent = text;
        toggle.setAttribute("aria-label", "Kesim aylarını seç, " + text);
        toggle.hidden = false;
        return text;
    };
}

export function initializeCardHistory() {
    const modal = el("cardHistoryModal");
    const state = el("historyCardState");
    const body = el("historyCardBody");
    const summary = modal.querySelector(".history-paid");
    const setRange = setupMonthPicker(modal, load);
    const status = el("historyStatus");
    const reset = el("historyReset");
    const bars = el("historyBars");
    new ResizeObserver(() => fitMonthLabels(bars)).observe(bars);
    el("historyColumns").addEventListener("click", () => setChartView(false));
    el("historyTrend").addEventListener("click", () => setChartView(true));
    let pending,
        url,
        series,
        paid = false;
    function setMetric(showPaid) {
        paid = showPaid;
        el("historyDebt").setAttribute("aria-pressed", String(!paid));
        el("historyPaymentMode").setAttribute("aria-pressed", String(paid));
        if (series && !body.hidden)
            renderHistory(series, paid, bars.querySelector('[aria-pressed="true"]')?.dataset.month);
    }
    el("historyDebt").addEventListener("click", () => setMetric(false));
    el("historyPaymentMode").addEventListener("click", () => setMetric(true));
    async function load(query = "") {
        pending?.abort();
        const request = new AbortController();
        pending = request;
        body.hidden = true;
        state.hidden = false;
        state.textContent = "Ekstre geçmişi yükleniyor…";
        try {
            const { bank, card, closed, months, annual } = await apiRequest(
                url + query,
                { signal: request.signal, cache: "no-store" },
                "Kart geçmişi alınamadı.",
            );
            if (request.signal.aborted) return;
            el("cardHistoryTitle").textContent = bank + " ••••\u00a0" + card;
            status.textContent = closed ? "Kapalı" : "Açık";
            status.classList.toggle("history-settled", !closed);
            status.hidden = false;
            const range = setRange(months);
            const totals = query ? selectedPayments(months) : annual;
            el("historyPaidTitle").textContent = query
                ? "Seçili dönemde (" + range + ") toplam ödenen"
                : "Son 1 yılda toplam ödenen";
            showPaymentSummary(totals);
            reset.hidden = false;
            reset.disabled = !query;
            summary.hidden = false;
            if (!months.some((month) => month.records.length)) {
                state.textContent = "Seçili dönemde doğrulanmış ekstre bulunamadı.";
                return;
            }
            state.hidden = true;
            body.hidden = false;
            series = months;
            renderHistory(months, paid);
        } catch (error) {
            if (request.signal.aborted) return;
            body.hidden = true;
            state.hidden = false;
            state.textContent = "Kart geçmişi alınamadı. Lütfen tekrar deneyin.";
        }
    }
    reset.addEventListener("click", () => {
        el("historyRange").focus();
        load();
    });
    modal.addEventListener("hide.bs.modal", () => {
        pending?.abort();
        bootstrap.Tooltip.getInstance(el("historyMissing"))?.dispose();
    });
    modal.addEventListener("show.bs.modal", (event) => {
        series = null;
        setMetric(false);
        setChartView(false);
        const row = event.relatedTarget.closest(".statement-row");
        url = "/statements/" + row.dataset.statementId + "/year-history";
        el("cardHistoryTitle").textContent = "Kart geçmişi";
        el("historyOwner").textContent = row.querySelector(".card-owner")?.textContent || "";
        summary.hidden = status.hidden = reset.hidden = el("historyRange").hidden = true;
        load();
    });
}

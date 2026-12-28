import { apiRequest } from "../api.js?v=20261225-10";
import { initializeFilterMenus, setFilterValue } from "./filter_menu.js?v=20261225-10";
import { bankImage } from "./banks.js?v=20261225-10";
import { money } from "../money.js?v=20261225-10";

const months = "Oca Şub Mar Nis May Haz Tem Ağu Eyl Eki Kas Ara".split(" ");
const colors = ["#589dff", "#f87581", "#a78bfa", "#31c6aa", "#efb84c", "#46bddc", "#fc9264", "#a5b4cd"];
const color = (i) => colors[i] || `hsl(${(i * 137.5) % 360} 60% 58%)`;
const amount = (value) => (value === null ? "—" : money(value));

function chart(values) {
    const plot = document.createElement("div");
    plot.className = "payment-trend";
    const peak = Math.max(...values);
    const unit = 10 ** Math.floor(Math.log10(Math.max(1, peak / 4)));
    const step = Math.max(1, Math.ceil((Math.ceil(peak / 2 / unit) * unit) / 2));
    const top = 4 * step;
    const x = (i) => (i / 11) * 100,
        y = (v) => 100 - (v / top) * 100;
    const lines = [],
        labels = [],
        points = [];
    let curve = "",
        area = "",
        path = "",
        start;
    for (let i = 0; i <= 4; i++) {
        const tick = (step * i) / 100;
        const title = tick
            .toLocaleString("tr-TR", { notation: "compact", maximumFractionDigits: 2 })
            .replace(/\s*B$/, " bin");
        lines.push(`<path d="M0 ${i * 39}H800"/>`);
        labels.push(`<span class="trend-tick" style="top:${y(step * i)}%">${title}</span>`);
    }
    values.forEach((v, i) => {
        labels.push(`<span class="trend-month" style="left:${x(i)}%">${months[i]}</span>`);
        if (v === null) return;
        const a = x(i) * 8,
            b = y(v) * 1.56;
        if (!path) {
            start = a;
            path = `M${a} ${b}`;
        } else {
            path += ` C${x(i - 1) * 8 + 26} ${y(values[i - 1]) * 1.56} ${a - 26} ${b} ${a} ${b}`;
        }
        if (values[i + 1] == null) {
            curve += path;
            area += path + ` V156 H${start} Z`;
            path = "";
        }
        points.push(
            `<button type="button" class="trend-point" data-month="${i}" style="left:${x(i)}%;top:${y(v)}%" aria-label="${months[i]} · ${money(v)}"></button>`,
        );
    });
    plot.innerHTML = `<svg viewBox="0 0 800 156" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id="paymentShade" x1="0" x2="0" y1="0" y2="1"><stop stop-color="currentColor" stop-opacity=".26"/><stop offset="1" stop-color="currentColor" stop-opacity=".01"/></linearGradient></defs>
        <g stroke="var(--border-light)" stroke-dasharray="4 4">${lines.join("")}</g>
        <path d="${area}" fill="url(#paymentShade)"/><path d="${curve}" fill="none" stroke="currentColor" stroke-width="2.5" vector-effect="non-scaling-stroke"/>
        </svg>${labels.join("")}${points.join("")}<span class="trend-value"></span>`;
    const flag = plot.querySelector(".trend-value");
    function selectPoint(point) {
        plot.querySelector(".selected")?.classList.remove("selected");
        point.classList.add("selected");
        const i = Number(point.dataset.month);
        flag.textContent = months[i] + " · " + amount(values[i]);
        flag.style.left = `clamp(4.5rem, ${x(i)}%, 100% - 4.5rem)`;
        flag.style.setProperty("--point-y", y(values[i]) + "%");
    }
    for (const point of plot.querySelectorAll("button")) {
        for (const event of ["pointerenter", "focus", "click"])
            point.addEventListener(event, () => selectPoint(point));
    }
    selectPoint(plot.querySelector('[data-month="' + values.indexOf(peak) + '"]'));
    return plot;
}

function tip(element, text, scrollable = false) {
    const tooltip = new bootstrap.Tooltip(element, {
        title: text,
        customClass: scrollable ? "app-tooltip statistics-tip missing-tip" : "app-tooltip statistics-tip",
        animation: false,
        delay: { show: 0, hide: scrollable ? 200 : 0 },
        container: "body",
        trigger: "hover focus",
        placement: "top",
    });
    element.dataset.statsTip = "";
    const currentPanel = () => document.getElementById(element.getAttribute("aria-describedby"));
    let dismiss = false;
    if (scrollable) {
        element.addEventListener("hide.bs.tooltip", (event) => {
            if (!dismiss && currentPanel()?.matches(":hover")) event.preventDefault();
        });
        element.addEventListener("shown.bs.tooltip", () => {
            currentPanel().addEventListener("pointerleave", () => {
                if (!element.matches(":focus,:hover")) tooltip.hide();
            });
        });
        element.addEventListener("click", () => {
            element.focus();
            if (!currentPanel()) tooltip.show();
        });
    }
    element.addEventListener("keydown", (event) => {
        const panel = currentPanel();
        if (!panel) return;
        if (event.key === "Escape") {
            event.stopPropagation();
            dismiss = true;
            tooltip.hide();
            dismiss = false;
        }
        if (["ArrowDown", "ArrowUp"].includes(event.key)) {
            event.preventDefault();
            panel.querySelector(".tooltip-inner").scrollBy(0, event.key === "ArrowDown" ? 48 : -48);
        }
    });
}

function missingNote(data) {
    const note = document.createElement("div");
    note.className = "statistics-note";
    const button = document.createElement("button");
    button.type = "button";
    button.innerHTML =
        '<i class="bi bi-info-circle" aria-hidden="true"></i> ' +
        data.missing +
        " ekstrenin ödeme bilgisi eksik";
    const details = data.banks.flatMap((bank) =>
        bank.cards.flatMap((card) => card.missing.map((date) => ({ date, bank: bank.name, card }))),
    );
    const formatter = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric" });
    const lines = details
        .sort((a, b) => b.date.localeCompare(a.date))
        .map(
            ({ date, bank, card }) =>
                formatter.format(new Date(date + "T12:00:00")) +
                " · " +
                bank +
                " •" +
                card.number +
                " · " +
                card.owner,
        );
    tip(button, lines.join("\n"), true);
    note.append(button, "Toplam ve ortalama yalnızca bilinen ödemeleri içerir.");
    return note;
}

function sortableBanks(list, entries) {
    const header = list.querySelector(".bank-labels");
    const collator = new Intl.Collator("tr", { numeric: true, sensitivity: "base" });
    const byName = (a, b) => collator.compare(a.bank.name, b.bank.name) || collator.compare(a.owner, b.owner);
    let field = "",
        direction = 1;
    function sort(key) {
        direction = field === key ? -direction : key === "name" ? 1 : -1;
        field = key;
        for (const button of header.children) {
            const active = button.dataset.sort === field;
            const order = direction === 1 ? "artan" : "azalan";
            button.setAttribute(
                "aria-label",
                button.textContent + (active ? ", " + order + " sıralı" : "") + ", sırala",
            );
            button.classList.toggle("active", active);
            button.lastElementChild.className =
                "bi bi-" + (active ? (direction === 1 ? "arrow-up" : "arrow-down") : "arrow-down-up");
        }
        entries.sort((a, b) => {
            if (key === "name") return byName(a, b) * direction;
            // Her satırın payı aynı toplam üzerinden hesaplanır.
            const metric = key === "share" ? "count" : key;
            const left = a.bank[metric],
                right = b.bank[metric];
            if (left == null || right == null)
                return Number(left == null) - Number(right == null) || byName(a, b);
            return (left - right) * direction || byName(a, b);
        });
        list.append(...entries.map((item) => item.row));
    }
    for (const [key, label] of [
        ["name", "Banka"],
        ["count", "Ekstre"],
        ["share", "Payı"],
        ["paid", "Ödenen tutar"],
    ]) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.sort = key;
        const icon = document.createElement("i");
        icon.setAttribute("aria-hidden", "true");
        button.append(label, icon);
        button.addEventListener("click", () => sort(key));
        header.append(button);
    }
    sort("name");
}

function distribution(data, hidden) {
    const section = document.createElement("div");
    section.className = "bank-distribution";
    let offset = 0;
    const arcs = data.banks.map((bank, i) => {
        const length = (bank.count / data.total) * 100;
        const gap = Math.min(length * 0.12, 0.6);
        const arc = `<circle cx="90" cy="90" r="77" pathLength="100" stroke="${color(i)}" stroke-dasharray="${length - gap} 100" stroke-dashoffset="${-offset}"/>`;
        offset += length;
        return arc;
    });
    section.innerHTML = `<h6>Bankalara göre ekstre dağılımı</h6>
        <div class="distribution-ring"><svg viewBox="0 0 180 180" transform="rotate(-90)" fill="none" stroke-width="17" aria-hidden="true">${arcs.join("")}</svg>
        <div><b>${data.total}</b>Toplam ekstre</div></div>
        <div class="bank-list"><div class="bank-labels" role="group" aria-label="Banka dağılımını sırala"></div></div>`;
    const list = section.querySelector(".bank-list");
    const segments = section.querySelectorAll("circle");
    const entries = [];
    for (const [index, bank] of data.banks.entries()) {
        const row = document.createElement("div");
        row.className = "bank-stat";
        row.innerHTML = "<span><i></i></span><span></span><span></span><strong></strong>";
        const [name, count, share, paid] = row.children;
        name.firstChild.style.backgroundColor = color(index);
        const identity = document.createElement("span");
        const owners = document.createElement("small");
        owners.textContent = [...new Set(bank.cards.map((card) => card.owner))].join(", ");
        identity.append(bank.name, " — ", owners);
        name.append(bankImage(bank.logo), identity);
        count.textContent = bank.count;
        share.textContent =
            "%" + ((bank.count / data.total) * 100).toLocaleString("tr-TR", { maximumFractionDigits: 1 });
        paid.textContent = hidden ? "••••" : amount(bank.paid);
        const arc = segments[index];
        const summary =
            bank.name + " — " + owners.textContent + " · " + bank.count + " ekstre · " + share.textContent;
        const cards = bank.cards.map((card) => "•••• " + card.number);
        const text = [summary, ...cards, bank.missing ? bank.missing + " eksik ödeme bilgisi" : ""]
            .filter(Boolean)
            .join("\n");
        row.tabIndex = 0;
        tip(row, text);
        tip(arc, text);
        for (const target of [row, arc]) {
            const highlight = () => {
                const active = row.matches(":hover,:focus") || arc.matches(":hover");
                row.classList.toggle("current", active);
                arc.classList.toggle("current", active);
            };
            for (const event of ["pointerenter", "pointerleave", "focus", "blur"])
                target.addEventListener(event, highlight);
        }
        entries.push({ bank, row, owner: owners.textContent });
    }
    sortableBanks(list, entries);
    return section;
}

export function initializeStatistics() {
    const root = document.getElementById("statisticsContent");
    const loading = document.getElementById("statisticsLoading");
    const error = document.getElementById("statisticsError");
    const toolbar = document.getElementById("statisticsYears");
    const menu = toolbar.querySelector(".filter-menu");
    initializeFilterMenus(toolbar);
    let data,
        revision = 0;
    function clearTips() {
        for (const el of root.querySelectorAll("[data-stats-tip]"))
            bootstrap.Tooltip.getInstance(el)?.dispose();
    }
    root.closest(".modal").addEventListener("hidden.bs.modal", clearTips);
    new MutationObserver(() => {
        if (root.closest("[data-settings-panel]").hidden) clearTips();
    }).observe(root.closest("[data-settings-panel]"), { attributes: true, attributeFilter: ["hidden"] });
    function render() {
        const known = data.months.filter((v) => v !== null);
        const hidden = document.documentElement.hasAttribute("data-private");
        root.innerHTML = `<div class="payment-summary">
            <div>Toplam ödeme
            <strong>${hidden ? "••••" : amount(data.paid)}</strong></div>
            <div title="Ödeme tutarı bilinen ayların ortalaması">Aylık ortalama<strong>${hidden ? "••••" : amount(known.length ? Math.round(data.paid / known.length) : null)}</strong></div>
        </div>`;
        if (known.length && !hidden) root.append(chart(data.months));
        if (data.missing) root.append(missingNote(data));
        root.append(distribution(data, hidden));
    }
    async function load(year = "") {
        const request = ++revision;
        clearTips();
        loading.hidden = false;
        error.hidden = root.hidden = true;
        try {
            const result = await apiRequest("/settings/statistics" + (year ? "?year=" + year : ""), {
                cache: "no-store",
            });
            if (request !== revision) return;
            data = result;
            toolbar.hidden = !data.years.length;
            if (!data.total) {
                const note = document.createElement("p");
                note.className = "settings-empty-note";
                note.textContent = "Henüz işlenmiş ekstre bulunmuyor.";
                root.replaceChildren(note);
            } else {
                menu.querySelector(".dropdown-menu").replaceChildren(
                    ...data.years.map((value) => {
                        const item = document.createElement("button");
                        item.type = "button";
                        item.className = "dropdown-item";
                        item.dataset.value = value;
                        item.textContent = value;
                        return item;
                    }),
                );
                setFilterValue(menu, String(data.year));
                render();
            }
            root.hidden = false;
        } catch (err) {
            if (request === revision) {
                error.textContent = err.message;
                error.hidden = false;
            }
        } finally {
            if (request === revision) loading.hidden = true;
        }
    }
    menu.addEventListener("change", () => load(menu.querySelector("input").value));
    return load;
}

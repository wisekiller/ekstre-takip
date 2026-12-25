import { apiRequest } from "../api.js?v=20261225-10";

function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (className) el.className = className;
    return el;
}

const longDate = new Intl.DateTimeFormat("tr-TR", { day: "numeric", month: "long", year: "numeric" });
function dateLabel(value) {
    if (!value) return "Önceki düzeltme";
    const [date, time] = value.split(" ");
    const [day, month, year] = date.split("/");
    return longDate.format(new Date(year, month - 1, day)) + ", " + time;
}

function historyValue(value) {
    return /^\d{2}\/\d{2}\/\d{4}$/.test(value) ? value.replaceAll("/", ".") : value;
}

function historyEntry(entry, index) {
    const row = node("details");
    row.name = "statement-changes";
    row.open = index === 0;
    const summary = node("summary");
    const size = entry.changes.length;
    summary.append(
        node("i", null, "bi bi-clock-history"),
        node("strong", dateLabel(entry.date)),
        node("span", size === 1 ? entry.changes[0].field : size + " alan", size > 1 ? "edit-count" : ""),
        node("i", null, "bi bi-chevron-down ms-auto"),
    );
    const table = node("table");
    const head = table.createTHead().insertRow();
    for (const label of ["Alan", "Önceki değer", "Yeni değer"]) head.append(node("th", label));
    const body = table.createTBody();
    for (const item of entry.changes) {
        const line = body.insertRow();
        const title = node("th", item.field);
        title.scope = "row";
        line.append(title, node("td", historyValue(item.old)), node("td", historyValue(item.new)));
    }
    row.append(summary, table);
    return row;
}

export function statementHistory(panel, status) {
    const modal = panel.closest(".modal");
    const closeButton = modal.querySelector(".modal-header .btn-close");
    const back = modal.querySelector("[data-back]");
    const closeLabel = closeButton.getAttribute("aria-label");
    const sort = panel.querySelector("[data-history-sort]");
    let oldest = false;
    const entries = panel.querySelector("[data-entries]");
    const paging = panel.querySelector("[data-pages]");
    let url, controller;

    function paginate({ page, pages, total, offset, entries }) {
        paging.hidden = pages < 2;
        paging.querySelector("span").textContent =
            `${offset + 1}–${offset + entries.length} / ${total} kayıt`;
        const nav = paging.querySelector("nav");
        nav.replaceChildren();
        function add(number, label, icon) {
            const button = node(
                "button",
                icon ? null : number,
                number === page ? "btn btn-modal-submit" : "btn btn-modal-cancel",
            );
            button.type = "button";
            button.setAttribute("aria-label", label);
            if (icon) button.append(node("i", null, "bi bi-chevron-" + icon));
            if (number === page) button.setAttribute("aria-current", "page");
            button.disabled = number < 1 || number > pages;
            button.onclick = () => load(number);
            nav.append(button);
        }
        add(page - 1, "Önceki sayfa", "left");
        const first = Math.max(1, Math.min(page - 1, pages - 2));
        for (let i = first; i <= Math.min(first + 2, pages); i++) add(i, i + ". sayfa");
        add(page + 1, "Sonraki sayfa", "right");
    }

    async function load(page, keepSortFocus = false) {
        controller?.abort();
        controller = new AbortController();
        const { signal } = controller;
        status("Geçmiş yükleniyor…");
        entries.replaceChildren();
        paging.hidden = true;
        try {
            const data = await apiRequest(`${url}?page=${page}&oldest=${oldest}`, { signal });
            if (signal.aborted) return;
            panel.querySelector("strong").textContent = data.total + " kayıt";
            entries.replaceChildren(...data.entries.map(historyEntry));
            paginate(data);
            status(data.total ? "" : "Bu ekstrede henüz değişiklik yapılmadı.");
            panel.closest(".modal-body").scrollTop = 0;
            if (!keepSortFocus && data.entries.length)
                entries.querySelector("summary").focus({ preventScroll: true });
        } catch (error) {
            if (!signal.aborted) status(error.message, true);
        }
    }
    function setOrder(ascending) {
        oldest = ascending;
        sort.querySelector("span").textContent = oldest ? "Eskiden yeniye" : "Yeniden eskiye";
        sort.querySelector("i").className = oldest ? "bi bi-sort-up" : "bi bi-sort-down";
        sort.title = oldest ? "En yeni kaydı başa al" : "En eski kaydı başa al";
    }
    sort.onclick = () => {
        setOrder(!oldest);
        load(1, true);
    };
    return {
        open(path) {
            closeButton.removeAttribute("data-bs-dismiss");
            closeButton.setAttribute("aria-label", "Geçmişi kapat");
            closeButton.onclick = () => back.click();
            url = path;
            setOrder(false);
            panel.querySelector("strong").textContent = "";
            load(1);
        },
        close() {
            closeButton.onclick = null;
            closeButton.setAttribute("aria-label", closeLabel);
            closeButton.setAttribute("data-bs-dismiss", "modal");
            controller?.abort();
            entries.replaceChildren();
        },
    };
}

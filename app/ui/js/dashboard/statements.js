import { money } from "../money.js?v=20261225-10";

function fold(text) {
    return text
        .toLocaleLowerCase("tr-TR")
        .replaceAll("ı", "i")
        .normalize("NFD")
        .replace(/\p{M}/gu, "")
        .replace(/[^\p{L}\p{N}]+/gu, " ")
        .trim();
}

function expand(card, open) {
    card.querySelector(".month-content").classList.toggle("collapsed", !open);
    card.querySelector(".month-toggle-icon").classList.toggle("closed", !open);
    card.querySelector(".month-toggle").setAttribute("aria-expanded", String(open));
}

export function paymentTooltip(element, content) {
    const card = element.closest(".month-card");
    const visible = new Map(
        [...card.querySelectorAll(".statement-row:not([hidden])")].map((row) => [
            row.dataset.statementId,
            row,
        ]),
    );
    const copy = content.cloneNode(true);
    for (const section of copy.querySelectorAll(".month-payment-tooltip-section")) {
        for (const line of section.querySelectorAll("[data-payment-for]")) {
            const row = visible.get(line.dataset.paymentFor);
            if (!row) {
                line.remove();
                continue;
            }
            const name = row.querySelector(".card-owner")?.textContent;
            const owner = line.querySelector("[data-payment-owner]");
            if (owner && name) owner.textContent = " " + name;
        }
        const count = section.querySelectorAll("[data-payment-for]").length;
        if (count) section.querySelector("strong span").textContent = count;
        else section.remove();
    }
    return copy.childElementCount ? copy : "";
}

export function initializeSearch(input) {
    const cards = [...document.querySelectorAll(".month-card")];
    const openState = new Map();
    input.value = "";
    sessionStorage.removeItem("krediEkstreSearch");
    for (const card of cards) {
        const key = "month-" + card.dataset.month;
        const button = card.querySelector(".month-toggle");
        const open = localStorage.getItem(key) !== "closed";
        openState.set(card, open);
        expand(card, open);
        button.addEventListener("click", () => {
            const next = button.getAttribute("aria-expanded") !== "true";
            expand(card, next);
            if (!input.value.trim()) {
                openState.set(card, next);
                localStorage.setItem(key, next ? "open" : "closed");
            }
        });
    }
    function filter() {
        const query = input.value.trim();
        const terms = fold(query).split(" ").filter(Boolean);
        let count = 0;
        for (const card of cards) {
            const matches = [];
            for (const row of card.querySelectorAll(".statement-row")) {
                const search = fold(
                    row.dataset.search + " " + (row.querySelector(".card-owner")?.textContent || ""),
                );
                row.hidden = !!query && (!terms.length || !terms.every((term) => search.includes(term)));
                if (!row.hidden) matches.push(row);
            }
            count += matches.length;
            card.hidden = !!query && !matches.length;
            expand(card, query ? true : openState.get(card));
            card.querySelector(".month-count").textContent = matches.length + " ekstre";
            const figures = card.querySelectorAll(".month-figures strong");
            if (figures.length) {
                const sum = (key) => matches.reduce((total, row) => total + Number(row.dataset[key]), 0);
                figures[0].textContent = money(sum("debt"));
                figures[1].textContent = money(sum("paid"));
                const pending = card.querySelector("[data-payment-pending]");
                const template = card.querySelector(".month-payment-tooltip-template");
                if (pending && template) {
                    const ids = new Set(matches.map(row => row.dataset.statementId));
                    const count = [...template.content.querySelectorAll("[data-waiting]")].filter(line => ids.has(line.dataset.paymentFor)).length;
                    pending.hidden = count === 0;
                    pending.textContent = count + " ödeme bilgisi bekleniyor";
                }
                bootstrap.Tooltip.getInstance(card.querySelector(".month-payment-badge"))?.hide();
            }
        }
        document.getElementById("noFilterResults").style.display = query && !count ? "block" : "none";
    }
    input.addEventListener("input", filter);
    for (const button of document.querySelectorAll(".top-search-box .clear-search")) {
        button.addEventListener("click", () => {
            const field = button.closest(".top-search-box").querySelector("input");
            field.value = "";
            field.dispatchEvent(new Event("input", { bubbles: true }));
            field.focus();
        });
    }
    document.addEventListener("card-owner:updated", () => {
        if (input.value) filter();
    });
}

export function initializePrivacy(closeChat) {
    const root = document.documentElement;
    const toggle = document.getElementById("privacyToggle");
    const search = document.getElementById("statementSearch");
    function apply(on) {
        if (on) {
            if (search.value) {
                search.value = "";
                search.dispatchEvent(new Event("input"));
            }
            closeChat();
            document
                .querySelectorAll(".dropdown-toggle.show")
                .forEach((el) => bootstrap.Dropdown.getInstance(el)?.hide());
        }
        root.toggleAttribute("data-private", on);
        toggle.setAttribute("aria-pressed", String(on));
        toggle.firstElementChild.className = on ? "bi bi-eye-slash" : "bi bi-eye";
        search.disabled = on;
        const controls =
            ".statement-row button, .month-card [data-bs-toggle], #notificationButton, .history-link, #firstStatement, #geminiSetup, .user-menu li:not(:last-child)";
        document.querySelectorAll(controls).forEach((el) => {
            el.inert = on;
            const tip = bootstrap.Tooltip.getInstance(el);
            if (tip) {
                if (on) {
                    tip.hide();
                    tip.disable();
                } else tip.enable();
            }
        });
    }
    toggle.addEventListener("click", () => {
        const on = !root.hasAttribute("data-private");
        apply(on);
        try {
            sessionStorage.setItem("ekstre.private", on ? "1" : "0");
        } catch {
            /* Depolama kapalıysa seçim bu sayfada geçerli kalır. */
        }
    });
    apply(root.hasAttribute("data-private"));
}

function sortTable(header, colIndex, type) {
    const tbody = header.closest("table").querySelector("tbody");
    const table = header.closest("table");
    const rows = Array.from(tbody.querySelectorAll("tr"));
    const isAsc = header.getAttribute("data-asc") === "true";
    const dir = isAsc ? -1 : 1;
    const nextAsc = !isAsc;
    table.querySelectorAll("th.sortable").forEach((item) => {
        if (item !== header) {
            item.classList.remove("sort-active");
            item.removeAttribute("data-asc");
            item.setAttribute("aria-sort", "none");
            const itemIcon = item.querySelector(".sort-icon");
            if (itemIcon) itemIcon.className = "bi bi-arrow-down-up sort-icon";
        }
    });
    header.classList.add("sort-active");
    header.setAttribute("data-asc", nextAsc.toString());
    header.setAttribute("aria-sort", nextAsc ? "ascending" : "descending");
    const activeIcon = header.querySelector(".sort-icon");
    if (activeIcon) activeIcon.className = `bi bi-arrow-${nextAsc ? "up" : "down"} sort-icon`;
    const sortLabel = table.closest(".statement-list")?.querySelector(".mobile-sort-label");
    if (sortLabel) sortLabel.textContent = `${header.textContent.trim()} · ${nextAsc ? "Artan" : "Azalan"}`;
    rows.sort((a, b) => {
        const cellA = a.children[colIndex].dataset.sort ?? a.children[colIndex].innerText.trim();
        const cellB = b.children[colIndex].dataset.sort ?? b.children[colIndex].innerText.trim();
        if (!cellA || !cellB) return Number(!cellA) - Number(!cellB);
        let result;
        if (type === "number")
            result =
                (parseFloat(cellA.replace(/[^0-9.-]+/g, "")) || 0) -
                (parseFloat(cellB.replace(/[^0-9.-]+/g, "")) || 0);
        else if (type === "date") result = cellA.localeCompare(cellB);
        else result = cellA.localeCompare(cellB, "tr", { sensitivity: "base" });
        if (result !== 0) return result * dir;
        if (colIndex === 2)
            return (a.dataset.bankSort || "").localeCompare(b.dataset.bankSort || "", "tr", {
                sensitivity: "base",
            });
        return 0;
    });
    rows.forEach((row) => tbody.appendChild(row));
}

export { sortTable };

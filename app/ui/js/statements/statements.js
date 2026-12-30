import {
    element,
    disposeTips,
    bindSort,
    bankNameCell,
    rowSelection,
    selectionLimit,
    createSettingsPagination,
    initializeFilterMenus,
    setFilterValue,
} from "../shared/panel_controls.js";
import { setButtonLoading, setListMessage, showSettingsToast } from "../shared/feedback.js";
import { apiRequest } from "../api.js";
import { money } from "../money.js";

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

export function initializeStatementSettings(settingsModal, setupTooltips) {
    const statementSettingsToggle = document.getElementById("statementSettingsToggle");
    const statementSettingsModalElement = document.getElementById("statementSettingsModal");
    const statementSettingsModal = statementSettingsModalElement
        ? bootstrap.Modal.getOrCreateInstance(statementSettingsModalElement, { focus: false })
        : null;
    const statementSettingsList = document.getElementById("statementSettingsList");
    const deleteStatementsBtn = document.getElementById("deleteStatementsBtn");
    const statementDeleteModalElement = document.getElementById("statementDeleteModal");
    const statementDeleteModal = statementDeleteModalElement
        ? bootstrap.Modal.getOrCreateInstance(statementDeleteModalElement)
        : null;
    const statementDeleteSummary = document.getElementById("statementDeleteSummary");
    const confirmStatementDeleteBtn = document.getElementById("confirmStatementDeleteBtn");

    const statementPagination = document.getElementById("statementPagination");

    const statementSort = bindSort("[data-statement-sort]", "statementSort", () => loadStatementSettings());
    const selectedStatements = new Set();
    const selectedItems = new Map();
    let request;
    let searchTimer;
    let yearsLoaded = false;

    function resetSelection() {
        selectedStatements.clear();
        selectedItems.clear();
        updateStatementButtons();
    }

    const updateStatementButtons = () => {
        const count = selectedStatements.size;
        deleteStatementsBtn.disabled = !count;
        document.getElementById("selectionCount").textContent = count ? `${count} / ${selectionLimit} seçili` : "";
    };

    const yearMenu = document.querySelector('[data-filter="recordYear"]');
    initializeFilterMenus(yearMenu.parentElement);
    const recordYear = yearMenu.querySelector("input");
    const recordSearch = document.getElementById("recordSearch");
    const recordAmount = item => item.amount == null ? "Bilinmiyor" : money(item.amount);
    recordSearch.nextElementSibling.addEventListener("click", () => {
        recordSearch.value = "";
        recordSearch.focus();
        loadStatementSettings();
    });
    recordSearch.addEventListener("input", () => {
        clearTimeout(searchTimer);
        request?.abort();
        searchTimer = setTimeout(() => loadStatementSettings(), 200);
    });
    recordYear.addEventListener("change", () => loadStatementSettings());

    function renderStatementSettings(data) {
        statementSettingsList.replaceChildren();
        if (!data.total) {
            const filtered = recordYear.value || recordSearch.value.trim();
            setListMessage(statementSettingsList, filtered ? "Filtreyle eşleşen ekstre bulunamadı." : "Kayıtlı ekstre bulunmuyor.");
            return;
        }
        data.items.forEach((item) => {
            if (selectedStatements.has(item.id) && selectedItems.get(item.id)?.identity !== item.identity) {
                selectedStatements.delete(item.id);
                selectedItems.delete(item.id);
                updateStatementButtons();
            }
            const row = document.createElement("div");
            row.className = "settings-statement-row";
            const [checkbox, recordId] = rowSelection(
                row,
                item.id,
                selectedStatements,
                (limitReached) => {
                    if (limitReached) return showSettingsToast(`En fazla ${selectionLimit} ekstre seçebilirsiniz.`, "danger");
                    if (selectedStatements.has(item.id)) selectedItems.set(item.id, item);
                    else selectedItems.delete(item.id);
                    updateStatementButtons();
                },
                `#${item.id} numaralı ekstreyi seç`,
            );
            const bankCell = bankNameCell(item.bank_icon, item.bank_name || "-", true);
            const number = item.card_last_4;
            const card = element(
                "span",
                "settings-card-number",
                number && number !== "-" ? `•••• ${number}` : "-",
            );
            const created = element("span", "settings-created-date", item.created_at || "—");
            const period = element("span", "record-period", item.period);
            if (item.needs_review) period.append(element("small", "d-block text-warning", "Kontrol gerekli"));
            row.append(checkbox, recordId, bankCell, card, period, element("span", "record-amount", recordAmount(item)), created);
            statementSettingsList.appendChild(row);
        });
        setupTooltips(statementSettingsList);
        statementPagination?.appendChild(
            createSettingsPagination(data, loadStatementSettings),
        );
    }

    async function loadStatementSettings(page = 1) {
        clearTimeout(searchTimer);
        request?.abort();
        request = new AbortController();
        const { signal } = request;
        const params = new URLSearchParams({
            page, include_years: !yearsLoaded, sort_by: statementSort.key, direction: statementSort.direction,
            year: recordYear.value, search: recordSearch.value.trim(),
        });
        disposeTips(statementSettingsList);
        setListMessage(statementSettingsList, "Ekstre kayıtları yükleniyor...", true);
        if (statementPagination) statementPagination.replaceChildren();
        try {
            const data = await apiRequest(
                "/settings/statements?" + params,
                { method: "GET", signal },
                "Ekstre kayıtları alınamadı.",
            );
            if (signal.aborted) return;
            if (data.years) {
                const years = data.years;
                const options = yearMenu.querySelector(".dropdown-menu");
                const all = options.firstElementChild;
                options.replaceChildren(all, ...years.map(year => {
                    const option = all.cloneNode(false);
                    option.dataset.value = year;
                    option.textContent = year;
                    return option;
                }));
                setFilterValue(yearMenu, params.get("year"));
                yearsLoaded = true;
            }
            renderStatementSettings(data);
        } catch (error) {
            if (signal.aborted) return;
            setListMessage(
                statementSettingsList,
                error.message || "Ekstre kayıtları alınamadı.",
                false,
                "error",
            );
            return false;
        }
    }

    statementSettingsToggle?.addEventListener("click", () => {
        statementSettingsModal?.show();
        loadStatementSettings();
    });

    statementSettingsModalElement?.addEventListener("hidden.bs.modal", () => {
        clearTimeout(searchTimer);
        request?.abort();
        disposeTips(statementSettingsList);
        resetSelection();
        recordSearch.value = "";
        setFilterValue(yearMenu, "");
        yearsLoaded = false;
        statementSort.reset();
        if (statementSettingsList) setListMessage(statementSettingsList, "Ekstre kayıtları yükleniyor...");
        if (statementPagination) statementPagination.replaceChildren();
    });

    deleteStatementsBtn?.addEventListener("click", () => {
        if (!selectedStatements.size) return;
        statementDeleteSummary.replaceChildren();
        selectedItems.forEach((item) => {
                const row = document.createElement("div");
                row.className = "settings-save-summary-item";
                const id = document.createElement("strong");
                id.textContent = `#${item.id}`;
                const info = document.createElement("span");
                info.textContent = `${item.bank_name || "-"} · ${item.card_last_4 && item.card_last_4 !== "-" ? `•••• ${item.card_last_4}` : "Kart bilgisi yok"}`;
                info.append(element("small", "d-block", item.period + " · " + recordAmount(item)));
                row.append(id, info);
                statementDeleteSummary.appendChild(row);
            });
        confirmStatementDeleteBtn.textContent = selectedStatements.size + " ekstreyi sil";
        statementDeleteModal?.show();
    });
    confirmStatementDeleteBtn?.addEventListener("click", async () => {
        if (!selectedStatements.size) return;
        setButtonLoading(confirmStatementDeleteBtn, true, "Siliniyor...");
        try {
            const ids = Array.from(selectedStatements);
            const data = await apiRequest(
                "/settings/statements/delete",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ records: Object.fromEntries(ids.map(id => [id, selectedItems.get(id).identity])) }),
                },
                "Ekstreler silinemedi.",
            );
            statementDeleteModal?.hide();
            resetSelection();
            yearsLoaded = false;
            await loadStatementSettings();
            showSettingsToast(data.message || `${ids.length} ekstre silindi.`, "success");
        } catch (error) {
            statementDeleteModal?.hide();
            const detail = error.data?.detail;
            if (error.status === 409 && Array.isArray(detail?.conflicts)) {
                for (const id of detail.conflicts) {
                    selectedStatements.delete(id);
                    selectedItems.delete(id);
                }
                await loadStatementSettings();
            }
            showSettingsToast(detail?.message || error.message || "Ekstreler silinemedi.", "danger");
            updateStatementButtons();
        } finally {
            setButtonLoading(confirmStatementDeleteBtn, false);
        }
    });

    settingsModal?.addEventListener("hidden.bs.modal", resetSelection);
}

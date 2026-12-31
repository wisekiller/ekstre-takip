
export function resetOnRelease(button) {
    button.addEventListener("pointerup", () => button.classList.add("is-released"));
    button.addEventListener("pointerleave", () => button.classList.remove("is-released"));
}

export function element(tag, className = "", text = "") {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
}

export function icon(name) {
    const node = element("i", "bi bi-" + name);
    node.setAttribute("aria-hidden", "true");
    return node;
}

// Dinamik satırlarda yerel title yerine ortak Bootstrap ipucunu kullan.
export function panelTip(element, text) {
    element.dataset.bsToggle = "tooltip";
    element.dataset.bsTitle = text;
    bootstrap.Tooltip.getInstance(element)?.setContent({ ".tooltip-inner": text });
}

export function disposeTips(root) {
    root.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((el) =>
        bootstrap.Tooltip.getInstance(el)?.dispose(),
    );
}

export function renderPages(nav, current, total, go, { compact = false } = {}) {
    if (!compact) nav.classList.add("panel-pages");
    nav.replaceChildren();
    const add = (page, label, glyph) => {
        const button = document.createElement("button");
        button.className = "btn btn-sm";
        button.type = "button";
        button.setAttribute("aria-label", label);
        if (glyph) {
            const icon = document.createElement("i");
            icon.className = "bi bi-chevron-" + glyph;
            icon.setAttribute("aria-hidden", "true");
            button.append(icon);
            button.disabled = page < 1 || page > total || page === current;
        } else {
            button.textContent = page;
            if (page === current) button.setAttribute("aria-current", "page");
        }
        button.addEventListener("click", () => {
            if (page !== current) go(page);
        });
        nav.append(button);
    };
    if (!compact) add(1, "İlk sayfa", "double-left");
    add(current - 1, "Önceki sayfa", "left");
    const size = compact || isNarrow(nav) ? 3 : 9;
    const start = Math.max(1, Math.min(current - Math.floor(size / 2), total - size + 1));
    const range = Array.from({ length: Math.min(total, size) }, (_, i) => start + i);
    let previous = 0;
    for (const page of compact ? range : new Set([1, ...range, total])) {
        if (!compact && page > previous + 1) nav.append("…");
        add(page, page + ". sayfa");
        previous = page;
    }
    add(current + 1, "Sonraki sayfa", "right");
    if (!compact) add(total, "Son sayfa", "double-right");
}

// Ortak Bootstrap filtreleri seçimi gizli alana aktarır ve tek bir change olayı üretir.
export function initializeFilterMenus(root) {
    for (const menu of root.querySelectorAll(".filter-menu")) {
        const trigger = menu.querySelector(".dropdown-toggle");
        const input = menu.querySelector("input");
        bootstrap.Dropdown.getOrCreateInstance(trigger, {
            boundary: "viewport",
            popperConfig: (defaults) => ({ ...defaults, strategy: "fixed" }),
        });
        menu.addEventListener("click", (event) => {
            const item = event.target.closest("[data-value]");
            if (!item) return;
            trigger.focus({ preventScroll: true });
            if (input.value === item.dataset.value) return;
            setFilterValue(menu, item.dataset.value);
            input.dispatchEvent(new Event("change", { bubbles: true }));
        });
    }
}

export function setFilterValue(menu, value) {
    const selected = Array.from(menu.querySelectorAll("[data-value]")).find(
        (item) => item.dataset.value === value,
    );
    if (!selected) return;
    for (const option of menu.querySelectorAll("[data-value]")) {
        option.classList.toggle("active", option === selected);
        option.setAttribute("aria-pressed", String(option === selected));
    }
    menu.querySelector("[data-selected]").textContent = selected.textContent;
    menu.querySelector("input").value = value;
}

export function bankImage(url) {
    const icon = document.createElement("span");
    icon.className = "bank-thumb";
    icon.setAttribute("aria-hidden", "true");
    const fallback = () => {
        icon.className = "bank-thumb bi bi-bank2";
        icon.replaceChildren();
    };
    if (!url) fallback();
    else {
        const img = new Image();
        img.alt = "";
        img.onerror = fallback;
        img.src = url;
        icon.append(img);
    }
    return icon;
}

export function infoTooltip(button, title) {
    const tooltip = new bootstrap.Tooltip(button, {
        title,
        customClass: "app-tooltip",
        container: "body",
        trigger: "hover focus",
    });
    button.addEventListener("keydown", (event) => {
        if (event.key === "Escape") tooltip.hide();
    });
    return tooltip;
}

export const SETTINGS_PAGE_SIZE = 10;
export const sortCachedSettingsItems = (items, sortBy, direction) => {
    if (sortBy === "id") return direction === "desc" ? items : items.toReversed();
    return items.toSorted((left, right) => {
        let result = 0;
        if (sortBy === "status")
            result = Number(left.status !== "active") - Number(right.status !== "active");
        else if (sortBy === "closed_at") {
            if (Boolean(left.closed_at_sort) !== Boolean(right.closed_at_sort))
                return left.closed_at_sort ? -1 : 1;
            result = (left.closed_at_sort || "").localeCompare(right.closed_at_sort || "");
        } else if (sortBy === "owner")
            result = left.owner.localeCompare(right.owner, "tr", { sensitivity: "base" });
        else if (sortBy === "bank")
            result = String(left.bank_name || "").localeCompare(String(right.bank_name || ""), "tr", {
                sensitivity: "base",
                numeric: true,
            });
        else
            result = String(left.card_last_4 || "").localeCompare(String(right.card_last_4 || ""), "tr", {
                numeric: true,
            });
        if (result === 0) result = (Number(left.id) || 0) - (Number(right.id) || 0);
        return direction === "asc" ? result : -result;
    });
};
export const cachedPageData = (items, page) => {
    const total = items.length,
        pages = Math.max(1, Math.ceil(total / SETTINGS_PAGE_SIZE)),
        safePage = Math.min(Math.max(1, page), pages);
    return {
        page: safePage,
        pages,
        total,
        items: items.slice((safePage - 1) * SETTINGS_PAGE_SIZE, safePage * SETTINGS_PAGE_SIZE),
    };
};

export function bankNameCell(image, name, showTip = false) {
    const cell = element("div", "settings-bank-cell");
    const bank = element("span", "settings-bank-name", name);
    if (showTip) panelTip(bank, name);
    cell.append(bankImage(image), bank);
    return cell;
}

export function bindSort(selector, dataKey, onChange) {
    const buttons = document.querySelectorAll(selector);
    const sort = {
        key: "id",
        direction: "desc",
        reset() {
            sort.key = "id";
            sort.direction = "desc";
            draw();
        },
    };
    function draw() {
        buttons.forEach((item) => {
            const active = item.dataset[dataKey] === sort.key;
            item.classList.toggle("active", active);
            item.setAttribute("aria-pressed", String(active));
            const icon = item.querySelector(".sort-icon");
            if (icon)
                icon.className = `bi ${active ? (sort.direction === "asc" ? "bi-arrow-up" : "bi-arrow-down") : "bi-arrow-down-up"} sort-icon`;
            const tip = active
                ? `${sort.direction === "asc" ? "Artan" : "Azalan"} sıralama · yönü değiştirmek için tekrar tıklayın`
                : "Bu sütuna göre sırala";
            item.dataset.bsTitle = tip;
            item.setAttribute("aria-label", item.textContent.trim() + ", " + tip);
            bootstrap.Tooltip.getOrCreateInstance(item, {
                trigger: "hover focus",
                container: "body",
                customClass: "app-tooltip sort-tooltip",
                title: () => item.dataset.bsTitle,
                animation: false,
            }).hide();
        });
    }
    for (const button of buttons) {
        button.addEventListener("click", () => {
            const key = button.dataset[dataKey];
            if (key === sort.key) sort.direction = sort.direction === "asc" ? "desc" : "asc";
            else sort.direction = key === "id" ? "desc" : "asc";
            sort.key = key;
            draw();
            onChange();
        });
    }
    draw();
    return sort;
}

const isNarrow = nav => nav.clientWidth < 560;

export const createSettingsPagination = (data, onPage) => {
    const page = Number(data.page) || 1,
        pages = Number(data.pages) || 1,
        total = Number(data.total) || 0;
    const footer = document.createElement("div");
    footer.className = "settings-pagination";
    const info = document.createElement("span");
    info.className = "settings-pagination-info";
    info.textContent = `${total.toLocaleString("tr-TR")} kayıt · ${page}/${pages}`;
    const controls = document.createElement("nav");
    controls.setAttribute("aria-label", "Kayıt sayfaları");
    footer.append(info, controls);
    let narrow;
    const draw = () => {
        const next = isNarrow(controls);
        if (next === narrow) return;
        narrow = next;
        const focus = controls.contains(document.activeElement)
            ? document.activeElement.getAttribute("aria-label") : null;
        renderPages(controls, page, pages, onPage);
        if (focus) {
            const target = [...controls.children].find(button => button.getAttribute("aria-label") === focus);
            (target || controls.querySelector("[aria-current]"))?.focus({ preventScroll: true });
        }
    };
    draw();
    new ResizeObserver(draw).observe(controls);
    return footer;
};

export const selectionLimit = 50;

export function rowSelection(row, id, selected, updateButtons, label) {
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = String(id);
    checkbox.className = "form-check-input";
    checkbox.setAttribute("aria-label", label);
    checkbox.checked = selected.has(id);
    row.classList.toggle("selected", checkbox.checked);
    checkbox.addEventListener("change", () => {
        if (checkbox.checked && selected.size >= selectionLimit) {
            checkbox.checked = false;
            updateButtons(true);
            return;
        }
        checkbox.checked ? selected.add(id) : selected.delete(id);
        row.classList.toggle("selected", checkbox.checked);
        updateButtons();
    });
    row.addEventListener("click", (event) => {
        if (!event.target.closest("button,input")) checkbox.click();
    });
    const recordId = document.createElement("span");
    recordId.className = "settings-record-id";
    recordId.textContent = "#" + id;
    return [checkbox, recordId];
}

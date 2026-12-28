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
}

export function disposeTips(root) {
    root.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((el) =>
        bootstrap.Tooltip.getInstance(el)?.dispose(),
    );
}

export function renderPages(nav, current, total, go) {
    nav.classList.add("panel-pages");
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
    add(1, "İlk sayfa", "double-left");
    add(current - 1, "Önceki sayfa", "left");
    const size = nav.clientWidth < 560 ? 3 : 9;
    const start = Math.max(1, Math.min(current - Math.floor(size / 2), total - size + 1));
    let previous = 0;
    for (const page of new Set([
        1,
        ...Array.from({ length: Math.min(total, size) }, (_, i) => start + i),
        total,
    ])) {
        if (page > previous + 1) nav.append("…");
        add(page, page + ". sayfa");
        previous = page;
    }
    add(current + 1, "Sonraki sayfa", "right");
    add(total, "Son sayfa", "double-right");
}

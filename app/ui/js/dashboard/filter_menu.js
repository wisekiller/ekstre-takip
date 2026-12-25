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

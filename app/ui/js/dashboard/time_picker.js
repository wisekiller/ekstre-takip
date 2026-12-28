import { element, icon } from "./panel_controls.js?v=20261225-10";

export function setupTimePicker(trigger, label) {
    const text = element("span");
    const panel = element("div", "parameter-time-panel dropdown-menu dropdown-menu-end");
    trigger.replaceChildren(text, icon("clock"));
    trigger.dataset.bsToggle = "dropdown";
    trigger.setAttribute("aria-expanded", "false");
    trigger.after(panel);
    const dropdown = bootstrap.Dropdown.getOrCreateInstance(trigger, {
        autoClose: "outside",
        boundary: "viewport",
        popperConfig: defaults => ({
            strategy: "fixed",
            modifiers: [...defaults.modifiers,
                { name: "preventOverflow", options: { altAxis: true, tether: false, padding: 8 } }],
        }),
    });

    function setTime(value) {
        trigger.value = text.textContent = value;
        trigger.setAttribute("aria-label", label + ": " + value);
    }

    function select(column, index) {
        const previous = column.querySelector(".selected");
        previous?.classList.remove("selected");
        previous?.setAttribute("aria-pressed", "false");
        if (previous) previous.tabIndex = -1;
        const option = column.children[index];
        option.classList.add("selected");
        option.setAttribute("aria-pressed", "true");
        option.tabIndex = 0;
    }

    const columns = [24, 60].map((count, index) => {
        const column = element("div", "parameter-time-column");
        column.setAttribute("role", "group");
        column.setAttribute("aria-label", index ? "Dakika" : "Saat");
        for (let i = 0; i < count; i++) {
            const option = element("button", "parameter-time-option", String(i).padStart(2, "0"));
            option.type = "button";
            option.tabIndex = -1;
            option.setAttribute("aria-pressed", "false");
            column.append(option);
        }
        column.addEventListener("click", event => {
            const option = event.target.closest("button");
            if (!option) return;
            select(column, Number(option.textContent));
            if (!index) return;
            setTime(columns.map(part => part.querySelector(".selected").textContent).join(":"));
            dropdown.hide();
            trigger.focus({ preventScroll: true });
            trigger.dispatchEvent(new Event("change", { bubbles: true }));
        });
        column.addEventListener("keydown", event => {
            if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            const step = event.key === "ArrowUp" ? -1 : 1;
            column.children[(Number(event.target.textContent) + step + count) % count].focus();
        });
        panel.append(column);
        return column;
    });

    trigger.addEventListener("shown.bs.dropdown", () => {
        trigger.value.split(":").forEach((part, index) => {
            const column = columns[index];
            select(column, Number(part));
            const option = column.querySelector(".selected");
            column.scrollTop = option.offsetTop - column.offsetTop - (column.clientHeight - option.offsetHeight) / 2;
        });
    });
    trigger.parentElement.addEventListener("focusout", event => {
        if (event.relatedTarget && !trigger.parentElement.contains(event.relatedTarget)) dropdown.hide();
    });
    setTime(trigger.value);
    return setTime;
}

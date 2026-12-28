import { element, icon, resetOnRelease } from "./panel_controls.js?v=142";

export function setupTimePicker(trigger, label, minimum) {
    const text = element("span");
    const panel = element("div", "parameter-time-panel dropdown-menu dropdown-menu-end");
    trigger.replaceChildren(text, icon("clock"));
    trigger.dataset.bsToggle = "dropdown";
    trigger.setAttribute("aria-expanded", "false");
    trigger.after(panel);
    resetOnRelease(trigger);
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
            if (!option || option.disabled) return;
            applyMinimum();
            if (option.disabled) return;
            select(column, Number(option.textContent));
            if (!index) applyMinimum();
            setTime(columns.map(part => part.querySelector(".selected").textContent).join(":"));
            trigger.dispatchEvent(new Event("change", { bubbles: true }));
            if (!index) return;
            dropdown.hide();
            trigger.focus({ preventScroll: true });
        });
        column.addEventListener("keydown", event => {
            if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            const step = event.key === "ArrowUp" ? -1 : 1;
            let next = Number(event.target.textContent);
            do {
                next = (next + step + count) % count;
            } while (column.children[next].disabled);
            column.children[next].focus();
        });
        panel.append(column);
        return column;
    });

    function applyMinimum() {
        if (!minimum) return;
        const [hour, minute] = minimum().split(":").map(Number);
        columns.forEach((column, index) => {
            const limit = index === 0 ? hour :
                Number(columns[0].querySelector(".selected").textContent) === hour ? minute : 0;
            Array.from(column.children).forEach((option, i) => { option.disabled = i < limit; });
            if (column.querySelector(".selected").disabled) select(column, limit);
        });
    }

    let timer;
    trigger.addEventListener("hidden.bs.dropdown", () => clearInterval(timer));
    trigger.addEventListener("shown.bs.dropdown", () => {
        trigger.value.split(":").forEach((part, index) => select(columns[index], Number(part)));
        applyMinimum();
        if (minimum) timer = setInterval(applyMinimum, 1000);
        for (const column of columns) {
            const option = column.querySelector(".selected");
            column.scrollTop = option.offsetTop - column.offsetTop - (column.clientHeight - option.offsetHeight) / 2;
        }
    });
    trigger.parentElement.addEventListener("focusout", event => {
        if (event.relatedTarget && !trigger.parentElement.contains(event.relatedTarget)) dropdown.hide();
    });
    setTime(trigger.value);
    return setTime;
}

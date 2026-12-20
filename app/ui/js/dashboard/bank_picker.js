// Kart sahipleri kalıcı banka anahtarını, ekstreler görünen adı kullanır.
export function initializeBankPicker(container, initial) {
    const picker = container.querySelector(".review-bank-picker");
    const bank = picker.querySelector('input[type="hidden"]');
    const toggle = picker.querySelector(".review-bank-toggle");
    const menu = picker.querySelector(".dropdown-menu");
    const options = menu.querySelectorAll("[data-bank]");
    if (initial) {
        toggle.id = initial.id;
        bank.value = initial.selection;
    }
    menu.id = toggle.id + "-list";
    menu.setAttribute("aria-labelledby", toggle.id);
    toggle.setAttribute("aria-controls", menu.id);

    const start = Array.from(options).find(option => option.dataset.bank === bank.value);
    function choose(option) {
        bank.value = option?.dataset.bank || "";
        const choice = toggle.querySelector(".review-bank-choice");
        if (option) choice.replaceChildren(...option.cloneNode(true).childNodes);
        else choice.textContent = "Banka seçin";
        if (initial) toggle.setAttribute("aria-label", "Banka adı, " + choice.textContent.trim());
        toggle.classList.remove("is-invalid");
        toggle.removeAttribute("aria-invalid");
        for (const button of options) {
            button.classList.toggle("active", button === option);
            button.setAttribute("aria-pressed", String(button === option));
        }
    }

    function sizeMenu() {
        const bounds = picker.closest("#statementSettingsList, .modal-body").getBoundingClientRect();
        const button = toggle.getBoundingClientRect();
        const below = bounds.bottom - button.bottom;
        const space = below >= 190 ? below : Math.max(button.top - bounds.top, below);
        menu.style.setProperty("--bank-menu-space", Math.floor(Math.max(64, space - 10)) + "px");
    }
    picker.addEventListener("show.bs.dropdown", () => {
        sizeMenu();
        window.addEventListener("resize", sizeMenu);
    });
    picker.addEventListener("shown.bs.dropdown", () => {
        const selected = menu.querySelector(".active");
        menu.scrollTop = selected ? Math.max(0, selected.offsetTop + selected.offsetHeight + 6 - menu.clientHeight) : 0;
    });
    picker.addEventListener("hidden.bs.dropdown", () => window.removeEventListener("resize", sizeMenu));
    choose(start);
    for (const option of options) {
        option.addEventListener("click", () => {
            choose(option);
            bank.dispatchEvent(new Event("change", {bubbles:true}));
            toggle.focus({preventScroll:true});
        });
    }
    function set(value) {
        const option = Array.from(options).find(item => item.dataset.bank === value);
        choose(option);
        if (!option && value) {
            bank.value = value;
            toggle.querySelector(".review-bank-choice").textContent = value;
            toggle.setAttribute("aria-label", "Banka adı, " + value);
        }
    }
    return {bank, toggle, set, reset: () => choose(start)};
}


export function disposeBankPickers(container) {
    for (const button of container.querySelectorAll(".review-bank-toggle")) {
        const dropdown = bootstrap.Dropdown.getInstance(button);
        dropdown?.hide();
        dropdown?.dispose();
    }
}

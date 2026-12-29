
const monthLabel = new Intl.DateTimeFormat("tr-TR", { month: "long", year: "numeric" });
const fullDate = new Intl.DateTimeFormat("tr-TR", { dateStyle: "long" });
const pad = (value) => String(value).padStart(2, "0");
const display = (date) => [pad(date.getDate()), pad(date.getMonth() + 1), date.getFullYear()].join(".");

// Yerel takvim gününü UTC'ye çevirmeden doğrula. JS geçersiz günleri sonraki aya taşır.
export function parseDate(value) {
    const parts = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(value);
    if (!parts) return null;
    const date = new Date(+parts[3], +parts[2] - 1, +parts[1]);
    return display(date) === value ? date : null;
}

export function setupCalendar(input, form) {
    const control = input.closest(".review-control");
    const panel = control.querySelector(".review-calendar");
    // Açılır takvim modalın kaydırma alanından bağımsız olarak ekrana sığar.
    const dropdown = bootstrap.Dropdown.getOrCreateInstance(input, {
        boundary: "viewport",
        popperConfig: (defaults) => ({
            strategy: "fixed",
            modifiers: [
                ...defaults.modifiers,
                // Kısa ekranlarda iki yönde de yer yoksa takvimi görünür alana kaydır.
                { name: "preventOverflow", options: { altAxis: true, tether: false, padding: 8 } },
            ],
        }),
    });
    let cursor;
    const bound = value => value ? parseDate(value.split("-").reverse().join(".")) : null;
    const todayDate = () => bound(input.dataset.today) || new Date();
    const clamp = date => {
        const min = bound(input.min), max = bound(input.max);
        if (min && date < min) return min;
        if (max && date > max) return max;
        return date;
    };

    function render() {
        cursor = clamp(cursor);
        const year = cursor.getFullYear(),
            month = cursor.getMonth();
        const today = display(todayDate());
        const first = new Date(year, month, 1);
        const count = new Date(year, month + 1, 0).getDate();
        panel.querySelector("strong").textContent = monthLabel.format(first);
        const days = panel.querySelector(".calendar-days");
        const min = bound(input.min), max = bound(input.max);
        panel.querySelector('[data-step="-1"]').disabled = !!min && first <= min;
        panel.querySelector('[data-step="1"]').disabled = !!max && new Date(year, month, count) >= max;
        panel.querySelector("[data-today]").disabled = display(clamp(todayDate())) !== today;
        days.replaceChildren();
        for (let day = 1; day <= count; day++) {
            const date = new Date(year, month, day);
            const button = document.createElement("button");
            button.type = "button";
            button.disabled = !!((min && date < min) || (max && date > max));
            button.dataset.day = day;
            button.textContent = day;
            button.tabIndex = day === cursor.getDate() ? 0 : -1;
            button.setAttribute("aria-label", fullDate.format(date));
            button.setAttribute("aria-pressed", String(display(date) === input.value));
            if (display(date) === today) button.setAttribute("aria-current", "date");
            if (day === 1) button.style.gridColumnStart = ((first.getDay() + 6) % 7) + 1;
            days.append(button);
        }
        dropdown.update();
    }

    function select(value) {
        input.value = value;
        input.dispatchEvent(new Event("change", { bubbles: true }));
        dropdown.hide();
        input.focus({ preventScroll: true });
    }

    input.addEventListener("show.bs.dropdown", () => {
        if (!panel.childElementCount) {
            panel.innerHTML =
                '<div class="calendar-heading">' +
                '<button type="button" data-step="-1" aria-label="Önceki ay"><i class="bi bi-chevron-left"></i></button>' +
                '<strong aria-live="polite"></strong>' +
                '<button type="button" data-step="1" aria-label="Sonraki ay"><i class="bi bi-chevron-right"></i></button></div>' +
                '<div class="calendar-week" aria-hidden="true"><span>Pt</span><span>Sa</span><span>Ça</span><span>Pe</span><span>Cu</span><span>Ct</span><span>Pa</span></div>' +
                '<div class="calendar-days"></div>' +
                '<div class="calendar-actions"><button type="button" data-clear>Temizle</button><button type="button" data-today>Bugün</button></div>';
        }
        cursor = parseDate(input.value) || parseDate(form?.elements.statement_date?.value) || todayDate();
        if (
            !input.value &&
            input.name === "next_statement_date" &&
            parseDate(form?.elements.statement_date?.value)
        ) {
            cursor = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1);
        }
        panel.scrollTop = 0;
        render();
    });
    panel.addEventListener("click", (event) => {
        const button = event.target.closest("button");
        if (!button) return;
        if (button.hasAttribute("data-step")) {
            cursor = new Date(cursor.getFullYear(), cursor.getMonth() + Number(button.dataset.step), 1);
            render();
        } else if (button.hasAttribute("data-day")) {
            cursor.setDate(Number(button.dataset.day));
            select(display(cursor));
        } else if (button.hasAttribute("data-clear")) select("");
        else if (button.hasAttribute("data-today")) select(display(todayDate()));
    });
    panel.addEventListener("keydown", (event) => {
        if (!event.target.hasAttribute("data-day")) return;
        const shift = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
        if (!shift) return;
        event.preventDefault();
        event.stopPropagation();
        cursor.setDate(cursor.getDate() + shift);
        render();
        panel.querySelector('[tabindex="0"]').focus();
    });
    control.addEventListener("focusout", (event) => {
        if (event.relatedTarget && !control.contains(event.relatedTarget)) dropdown.hide();
    });
    input.addEventListener("click", (event) => {
        event.stopPropagation();
        if (!panel.classList.contains("show")) dropdown.show();
        input.focus({ preventScroll: true });
    });
    input.addEventListener("input", () => {
        dropdown.hide();
        if (/^\d{8}$/.test(input.value)) input.value = input.value.replace(/^(..)(..)(....)$/, "$1.$2.$3");
    });
    input.addEventListener("keydown", (event) => {
        if (event.key === "ArrowDown") {
            event.preventDefault();
            event.stopPropagation();
            dropdown.show();
            panel.querySelector('[tabindex="0"]')?.focus({ preventScroll: true });
        }
        if (event.key === "Escape" && panel.classList.contains("show")) {
            event.stopPropagation();
            dropdown.hide();
        }
    });
}

export function initializeReviewDates(form, { compact = false } = {}) {
    const dates = Array.from(form.querySelectorAll("[data-review-date]"));
    const { statement_date: statement, due_date: due, next_statement_date: next } = form.elements;
    function validate() {
        for (const field of dates) {
            field.setCustomValidity(
                !field.value || parseDate(field.value) ? "" : "Geçerli bir tarih girin (gg.aa.yyyy).",
            );
        }
        for (const [first, last, message] of [
            [
                statement,
                due,
                compact
                    ? "Son ödeme, kesimden önce olamaz."
                    : "Son ödeme tarihi, hesap kesim tarihinden önce olamaz.",
            ],
            [
                statement,
                next,
                compact
                    ? "Sonraki kesim, ilk kesimden önce olamaz."
                    : "Hesap kesim tarihi sonraki hesap kesim tarihinden sonra olamaz.",
            ],
            [
                due,
                next,
                compact
                    ? "Son ödeme, sonraki kesimden sonra olamaz."
                    : "Son ödeme tarihi, sonraki hesap kesim tarihinden sonra olamaz.",
            ],
        ]) {
            const a = parseDate(first.value),
                b = parseDate(last.value);
            if (a && b && a > b) first.setCustomValidity(message);
        }
    }
    for (const input of dates) {
        setupCalendar(input, form);
        input.addEventListener("input", validate);
        input.addEventListener("change", validate);
    }
    form.addEventListener("formdata", (event) => {
        for (const input of dates) {
            if (parseDate(input.value))
                event.formData.set(input.name, input.value.split(".").reverse().join("-"));
        }
    });
    return validate;
}

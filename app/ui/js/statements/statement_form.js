import { validateForm } from "../toast.js";
import { statementHistory } from "./statement_history.js";
import { initializeReviewDates } from "../shared/date_picker.js";
import { infoTooltip } from "../shared/panel_controls.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, showSettingsToast } from "../shared/feedback.js";
import { redirectWithFlash } from "../navigation.js";

function paymentHint(period, changed) {
    if (changed) return "Ödemenin yansıyacağı dönem kaydetmeden önce yeniden kontrol edilecek.";
    return period
        ? `Ödenen tutar ${period} ekstresine yansır.`
        : "Eşleşen önceki ekstre bulunamadı. Tutar eşleşme sağlandığında hesaba katılır.";
}

export function statementControls(form, editing = false) {
    const picker = initializeBankPicker(form, editing ? { id: "edit-bank_name", selection: "" } : undefined);
    const card = form.elements.card_last_4;
    card.addEventListener("input", () => {
        card.value = card.value.replace(/\D/g, "").slice(0, 4);
    });
    const validateDates = initializeReviewDates(form, { compact: editing });
    const note = form.querySelector("[data-payment-note]");
    let hint = "";
    const paymentInfo = infoTooltip(form.querySelector("[data-payment-info]"), () => {
        const unknown = !editing && !form.elements.manual_payment.value;
        const message = unknown ? "Ödenen tutar okunamadı. Boş bırakırsanız tutar bilinmiyor olarak kalır. " : "";
        return message + hint;
    });
    const updatePayment = (period, changedFields) => {
        const changed = ["bank_name", "card_last_4", "statement_date"].some(name => changedFields.includes(name));
        hint = paymentHint(period, changed);
        if (note) {
            note.textContent = changed ? "" : hint;
            note.hidden = changed;
        }
    };
    const hideControls = () => {
        paymentInfo.hide();
        for (const toggle of form.querySelectorAll('[data-bs-toggle="dropdown"]')) {
            bootstrap.Dropdown.getInstance(toggle)?.hide();
        }
    };
    form.closest(".review-modal").addEventListener("hidden.bs.modal", hideControls);
    return { picker, validateDates, updatePayment, hideControls };
}

function initializeReviewHistory(form, { updatePayment, hideControls }, setupTooltips) {
    const find = (selector) => form.querySelector(selector);
    const modal = form.closest(".review-modal");
    const title = find(".modal-title");
    const subtitle = find(".modal-subtitle-sm");
    const icon = find(".review-heading-icon i");
    const body = find(".modal-body");
    const editor = find("[data-review-fields]");
    const panel = find("[data-history]");
    const status = find("[data-status]");
    const open = find("[data-history-open]");
    const back = find("[data-back]");
    const draft = find("[data-draft]");
    const originalTitle = title.textContent;
    const originalDescription = modal.getAttribute("aria-describedby");
    const initial = Array.from(editor.querySelectorAll("input[name]"), (input) => [input, input.value]);
    const info = find("[data-payment-info]");
    const changedFields = () => initial.filter(([input, value]) => input.value !== value).map(([input]) => input.name);
    const save = find('[type="submit"]');
    const verified = find("[data-verified]");
    const refreshForm = () => {
        const fields = changedFields();
        if (verified) {
            verified.closest("label").hidden = fields.length > 0;
            if (fields.length) verified.checked = false;
        }
        save.disabled = form.hasAttribute("aria-busy") || (!fields.length && !verified?.checked);
        updatePayment(info.dataset.period, fields);
    };
    refreshForm();
    form.addEventListener("input", refreshForm);
    form.addEventListener("change", refreshForm);
    form.addEventListener("reset", () => queueMicrotask(refreshForm));
    const history = statementHistory(panel, (message, error) => {
        status.hidden = !message;
        status.textContent = message;
        status.classList.toggle("edit-error", !!error);
    }, setupTooltips);
    let scrollTop = 0;

    function setHistory(visible) {
        title.textContent = visible ? "Değişiklik geçmişi" : originalTitle;
        icon.className = visible ? "bi bi-clock-history" : "bi bi-clipboard2-check";
        if (visible) modal.removeAttribute("aria-describedby");
        else modal.setAttribute("aria-describedby", originalDescription);
        subtitle.hidden = editor.hidden = open.hidden = visible;
        panel.hidden = back.hidden = !visible;
        for (const button of form.querySelectorAll(".modal-footer [data-bs-dismiss], [type=submit]")) {
            button.hidden = visible;
        }
        const count = changedFields().length;
        find(".modal-footer").hidden = visible && !count;
        draft.hidden = !visible || !count;
        draft.textContent = count + " alan değişti";
    }

    open.onclick = () => {
        hideControls();
        scrollTop = body.scrollTop;
        form.style.height = form.offsetHeight + "px";
        setHistory(true);
        body.scrollTop = 0;
        back.focus({ preventScroll: true });
        history.open(open.dataset.historyOpen);
    };
    function closeHistory() {
        history.close();
        status.hidden = true;
        setHistory(false);
        form.style.removeProperty("height");
        body.scrollTop = scrollTop;
    }
    back.onclick = () => {
        closeHistory();
        open.focus({ preventScroll: true });
    };
    modal.addEventListener("hidden.bs.modal", () => {
        if (!panel.hidden) closeHistory();
    });
    return refreshForm;
}

function initializeAmount(input, allowCredit) {
    let warned = false;
    const pattern = allowCredit
        ? /^(?:-[0-9]{0,6}|[0-9]{0,9})(?:[.,][0-9]{0,2})?$/
        : /^[0-9]{0,9}(?:[.,][0-9]{0,2})?$/;
    let valid = input.value;
    input.addEventListener("input", () => {
        if (input.value.startsWith("−")) input.value = "-" + input.value.slice(1);
        if (!pattern.test(input.value)) {
            input.value = valid;
            if (!warned) {
                const minimum = allowCredit ? "−999.999,99 TL" : "0 TL";
                showSettingsToast(`${minimum} ile 999.999.999,99 TL arasında, en fazla iki ondalık basamak girin.`, "danger");
                warned = true;
            }
            return;
        }
        valid = input.value;
        warned = false;
    });
    return () => {
        valid = input.value;
        warned = false;
    };
}

export function initializeReviewForms(setupTooltips) {
    document.querySelectorAll(".review-form").forEach((form) => {
        form.noValidate = true;
        const controls = statementControls(form);
        const { bank, toggle, reset } = controls.picker;
        const refreshForm = initializeReviewHistory(form, controls, setupTooltips);
        const paid = form.elements.manual_payment;
        const resetDebt = initializeAmount(form.elements.total_debt, true);
        const resetPayment = initializeAmount(paid, false);
        form.addEventListener("formdata", (event) => {
            // Değişmemiş otomatik tutarı elle girilmiş bir ödemeye dönüştürme.
            if (!paid.value || paid.value === paid.defaultValue) event.formData.delete("manual_payment");
        });
        form.addEventListener("keydown", (event) => {
            if (event.key === "Enter" && event.target.matches(".review-input")) event.preventDefault();
        });
        const modal = form.closest(".review-modal");
        modal.addEventListener("hide.bs.modal", (event) => {
            if (form.hasAttribute("aria-busy")) event.preventDefault();
        });
        modal.addEventListener("hidden.bs.modal", () => {
            form.reset();
            reset();
            resetDebt();
            resetPayment();
            for (const field of form.querySelectorAll(".review-input")) field.setCustomValidity("");
            for (const detail of form.querySelectorAll("details[open]")) detail.open = false;
            form.querySelector(".modal-body").scrollTop = 0;
        });
        form.addEventListener("submit", async (event) => {
            const submitButton = form.querySelector('button[type="submit"]');
            if (submitButton.disabled || !form.querySelector("[data-history]").hidden) {
                event.preventDefault();
                return;
            }
            if (!bank.value) {
                event.preventDefault();
                toggle.classList.add("is-invalid");
                toggle.setAttribute("aria-invalid", "true");
                toggle.focus();
                showSettingsToast("Banka seçin.", "danger");
                return;
            }
            controls.validateDates();
            event.preventDefault();
            if (!validateForm(form)) return;
            form.setAttribute("aria-busy", "true");
            form.inert = true;
            setButtonLoading(submitButton, true, "Kaydediliyor...");
            try {
                const data = await apiRequest(
                    form.action,
                    {
                        method: "POST",
                        body: new FormData(form),
                        headers: { "X-Requested-With": "XMLHttpRequest" },
                    },
                    "Ekstre bilgileri kaydedilemedi.",
                );
                if (!data.ok) throw new Error("Ekstre kaydedilemedi. Oturumunuzu kontrol edin.");
                redirectWithFlash(
                    data.redirect || "/",
                    data.message || "Ekstre bilgileri başarıyla güncellendi.",
                    "success",
                );
            } catch (error) {
                showSettingsToast(error.message || "Ekstre bilgileri kaydedilemedi.", "danger");
            } finally {
                form.inert = false;
                form.removeAttribute("aria-busy");
                setButtonLoading(submitButton, false);
                refreshForm();
            }
        });
    });
}

function initializeBankPicker(container, initial) {
    const picker = container.querySelector(".review-bank-picker");
    const bank = picker.querySelector('input[type="hidden"]');
    const toggle = picker.querySelector(".review-bank-toggle");
    const menu = picker.querySelector(".dropdown-menu");
    const options = () => Array.from(menu.querySelectorAll("[data-bank]"));
    if (initial) {
        toggle.id = initial.id;
        bank.value = initial.selection;
    }
    menu.id = toggle.id + "-list";
    menu.setAttribute("aria-labelledby", toggle.id);
    toggle.setAttribute("aria-controls", menu.id);

    const start = options().find((option) => option.dataset.bank === bank.value);
    function choose(option) {
        bank.value = option?.dataset.bank || "";
        const choice = toggle.querySelector(".review-bank-choice");
        if (option) choice.replaceChildren(...option.cloneNode(true).childNodes);
        else choice.textContent = "Banka seçin";
        if (initial) toggle.setAttribute("aria-label", "Banka adı, " + choice.textContent.trim());
        toggle.classList.remove("is-invalid");
        toggle.removeAttribute("aria-invalid");
        for (const button of options()) {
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
        menu.scrollTop = selected
            ? Math.max(0, selected.offsetTop + selected.offsetHeight + 6 - menu.clientHeight)
            : 0;
    });
    picker.addEventListener("hidden.bs.dropdown", () => window.removeEventListener("resize", sizeMenu));
    choose(start);
    function select(option) {
        if (!option) return;
        choose(option);
        bank.dispatchEvent(new Event("change", { bubbles: true }));
        toggle.focus({ preventScroll: true });
    }
    menu.addEventListener("click", (event) => select(event.target.closest("[data-bank]")));
    picker.addEventListener("bank-added", ({ detail }) => select(detail));
    function set(value) {
        const option = options().find((item) => item.dataset.bank === value);
        choose(option);
        if (!option && value) {
            bank.value = value;
            toggle.querySelector(".review-bank-choice").textContent = value;
            toggle.setAttribute("aria-label", "Banka adı, " + value);
        }
    }
    return { bank, toggle, set, reset: () => choose(start) };
}

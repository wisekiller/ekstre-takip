import { statementHistory } from "./statement_history.js?v=20261225-10";
import { initializeReviewDates } from "./review_calendar.js?v=20261225-10";
import { initializeBankPicker } from "./bank_picker.js?v=20261225-10";
import { apiRequest } from "../api.js?v=20261225-10";
import { setButtonLoading, showSettingsToast } from "./feedback.js?v=20261225-10";
import { redirectWithFlash } from "./navigation.js?v=20261225-10";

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

export function paymentHint(period, changed) {
    if (changed) return "Ödemenin yansıyacağı dönem kaydetmeden önce yeniden kontrol edilecek.";
    return period
        ? `Ödenen tutar ${period} ekstresine yansır.`
        : "Eşleşen önceki ekstre bulunamadı. Tutar eşleşme sağlandığında hesaba katılır.";
}

function initializeReviewHistory(form) {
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
    const initial = Array.from(editor.querySelectorAll("input"), (input) => [input, input.value]);
    const info = find("[data-payment-info]");
    const paid = form.elements.manual_payment;
    const identity = initial.filter(([input]) =>
        ["bank_name", "card_last_4", "statement_date"].includes(input.name),
    );
    const paymentInfo = infoTooltip(info, () => {
        const changed = identity.some(([input, value]) => input.value !== value);
        const hint = paymentHint(info.dataset.period, changed);
        return paid.value
            ? hint
            : "Ödenen tutar okunamadı. Boş bırakırsanız tutar bilinmiyor olarak kalır. " + hint;
    });
    const history = statementHistory(panel, (message, error) => {
        status.hidden = !message;
        status.textContent = message;
        status.classList.toggle("edit-error", !!error);
    });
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
        const count = initial.filter(([input, value]) => input.value !== value).length;
        draft.hidden = !visible || !count;
        draft.textContent = count + " alan değişti";
    }

    open.onclick = () => {
        paymentInfo.hide();
        scrollTop = body.scrollTop;
        for (const toggle of editor.querySelectorAll('[data-bs-toggle="dropdown"]')) {
            bootstrap.Dropdown.getInstance(toggle)?.hide();
        }
        setHistory(true);
        body.scrollTop = 0;
        back.focus({ preventScroll: true });
        history.open(open.dataset.historyOpen);
    };
    function closeHistory() {
        history.close();
        status.hidden = true;
        setHistory(false);
        body.scrollTop = scrollTop;
    }
    back.onclick = () => {
        closeHistory();
        open.focus({ preventScroll: true });
    };
    modal.addEventListener("hidden.bs.modal", () => {
        paymentInfo.hide();
        if (!panel.hidden) closeHistory();
    });
}

function initializeAmount(input, allowCredit) {
    const help = input.closest(".review-field").querySelector(".review-amount-help");
    const pattern = allowCredit
        ? /^(?:-[0-9]{0,6}|[0-9]{0,9})(?:[.,][0-9]{0,2})?$/
        : /^[0-9]{0,9}(?:[.,][0-9]{0,2})?$/;
    let valid = input.value;
    input.addEventListener("input", () => {
        if (input.value.startsWith("−")) input.value = "-" + input.value.slice(1);
        if (!pattern.test(input.value)) {
            input.value = valid;
            help.textContent =
                (allowCredit ? "−999.999,99 TL" : "0 TL") +
                " ile 999.999.999,99 TL arasında, en fazla iki ondalık basamak girin.";
            return;
        }
        valid = input.value;
        help.textContent = "";
    });
    return () => {
        valid = input.value;
        help.textContent = "";
    };
}

export function initializeReviewForms() {
    document.querySelectorAll(".review-numeric").forEach((input) =>
        input.addEventListener("input", () => {
            input.value = input.value.replace(/\D/g, "").slice(0, 4);
        }),
    );
    document.querySelectorAll(".review-form").forEach((form) => {
        const { bank, toggle, reset } = initializeBankPicker(form);
        const validateDateOrder = initializeReviewDates(form);
        initializeReviewHistory(form);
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
        form.closest(".review-modal").addEventListener("hidden.bs.modal", () => {
            for (const trigger of form.querySelectorAll('[data-bs-toggle="dropdown"]')) {
                bootstrap.Dropdown.getInstance(trigger)?.hide();
            }
            form.reset();
            reset();
            resetDebt();
            resetPayment();
            for (const field of form.querySelectorAll(".review-input")) field.setCustomValidity("");
            for (const detail of form.querySelectorAll("details[open]")) detail.open = false;
            form.querySelector(".modal-body").scrollTop = 0;
        });
        form.addEventListener("submit", async (event) => {
            if (!form.querySelector("[data-history]").hidden) {
                event.preventDefault();
                return;
            }
            if (!bank.value) {
                event.preventDefault();
                toggle.classList.add("is-invalid");
                toggle.setAttribute("aria-invalid", "true");
                toggle.focus();
                return;
            }
            validateDateOrder();
            if (!form.checkValidity()) {
                event.preventDefault();
                event.stopPropagation();
                form.reportValidity();
                return;
            }
            event.preventDefault();
            const submitButton = form.querySelector('button[type="submit"]');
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
                redirectWithFlash(
                    data.redirect || "/",
                    data.message || "Ekstre bilgileri başarıyla güncellendi.",
                    "success",
                );
            } catch (error) {
                showSettingsToast(error.message || "Ekstre bilgileri kaydedilemedi.", "danger");
            } finally {
                setButtonLoading(submitButton, false);
            }
        });
    });
}

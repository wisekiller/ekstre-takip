import { apiRequest } from "../api.js?v=20261225-10";
import { initializeBankPicker } from "./bank_picker.js?v=20261225-10";
import { initializeReviewDates } from "./review_calendar.js?v=20261225-10";
import { redirectWithFlash } from "./navigation.js?v=20261225-10";
import { statementHistory } from "./statement_history.js?v=20261225-10";
import { infoTooltip, paymentHint } from "./review.js?v=20261225-10";

import { displayAmount } from "../money.js?v=20261225-10";

const shortLabels = {
    bank_name: "Banka",
    card_last_4: "Kart",
    total_debt: "Borç",
    manual_payment: "Ödenen",
    statement_date: "Kesim",
    due_date: "Son ödeme",
    next_statement_date: "Sonraki kesim",
};
const displayDate = (value) => value.split("-").reverse().join(".");

function parseAmount(input) {
    let text = input.value.trim().replace(/^−/, "-");
    if (!text) return "";
    if (/^-?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?$/.test(text)) text = text.replaceAll(".", "");
    const value = text.replace(",", ".");
    if (!/^(?:\d{1,9}|-\d{1,6})(?:\.\d{1,2})?$/.test(value)) return null;
    if (input.name === "manual_payment" && value.startsWith("-")) return null;
    return Number(value).toFixed(2);
}

export function initializeStatementEditor() {
    const modal = document.getElementById("statementEditModal");
    const find = (selector) => modal.querySelector(selector);
    const form = find("form");
    const fields = form.elements;
    const body = find(".modal-body");
    const source = find(".review-source-bar");
    const save = find('[type="submit"]');
    const back = find("[data-back]");
    const accept = find("[data-accept]");
    const question = find("[data-question]");
    const summary = find(".edit-summary");
    const historyButton = find("[data-history-open]");
    const draft = find("[data-draft]");
    const history = statementHistory(find("[data-history]"), status);
    const picker = initializeBankPicker(form, { id: "edit-bank_name", selection: "" });
    const validateDates = initializeReviewDates(form, { compact: true });
    const groups = Array.from(form.querySelectorAll("[data-edit-field]"));
    let state,
        url,
        controller,
        mode,
        saving = false,
        dirty = [],
        automatic = false;
    let scroll = 0,
        returnFocus,
        paymentMessage = "";
    const paymentInfo = infoTooltip(find("[data-payment-info]"), () => paymentMessage);
    const changesInfo = infoTooltip(find("[data-changes-info]"), () => dirty.join(", "));

    function status(message, error = false) {
        const notice = find("[data-status]");
        notice.hidden = !message;
        notice.classList.toggle("edit-error", error);
        notice.textContent = message;
        if (error) {
            body.scrollTop = 0;
            notice.focus({ preventScroll: true });
        }
    }

    function view(next) {
        mode = next;
        const editing = mode === "edit",
            past = mode === "history";
        const asking = mode === "confirm";
        find("#edit-title").textContent = past ? "Değişiklik geçmişi" : "Ekstreyi Düzenle";
        find(".review-heading-icon i").className = past ? "bi bi-clock-history" : "bi bi-pencil-square";
        find("[data-editor]").hidden = !editing;
        find(".edit-summary-area").hidden = !editing;
        find("[data-history]").hidden = !past;
        source.hidden = !state;
        historyButton.hidden = !editing;
        draft.hidden = !past || !dirty.length;
        save.hidden = !editing;
        find("[data-cancel]").hidden = past || asking;
        back.hidden = !past && !asking;
        back.classList.toggle("btn-modal-submit", past);
        back.classList.toggle("btn-modal-cancel", !past);
        question.hidden = accept.hidden = !asking;
        status("");
        body.scrollTop = 0;
    }

    function setSource(data) {
        const { bank_name, card_last_4 } = data.values;
        find("[data-subtitle]").textContent = `${bank_name} •••• ${card_last_4} · ${data.period}`;
        const icon = data.is_mail ? "bi-envelope" : "bi-file-earmark-pdf";
        source.querySelector("i").className = "bi " + icon;
        find(".review-filename").textContent = data.file_name || "Kaynak dosya";
        const link = source.querySelector("a");
        link.hidden = data.file_missing;
        link.querySelector("span").textContent = data.is_mail ? "Maili Aç" : "PDF’i Aç";
        link.href = "/view/" + url.split("/").at(-2) + "/" + encodeURIComponent(data.file_name);
        find(".review-unavailable").hidden = !data.file_missing;
        find(".review-unavailable").textContent = (data.is_mail ? "Mail" : "PDF") + " bulunamadı";
        find(".edit-count").textContent = data.history_count;
        find(".edit-count").hidden = !data.history_count;
    }

    function resetField(name) {
        const input = fields[name];
        const value = state.values[name];
        if (name === "bank_name") picker.set(value);
        else if (input.hasAttribute("data-review-date")) input.value = displayDate(value);
        else if (name === "manual_payment") {
            automatic = value == null;
            input.value = displayAmount(value ?? state.automatic_payment);
        } else if (name === "total_debt") input.value = displayAmount(value);
        else input.value = value;
        find(`[data-undo="${name}"]`).title = "Kayıtlı değer: " + (input.value || "Okunamadı");
    }

    function values() {
        const data = Object.fromEntries(new FormData(form));
        data.total_debt = parseAmount(fields.total_debt);
        data.manual_payment = automatic ? null : parseAmount(fields.manual_payment);
        return data;
    }

    function update() {
        if (!state || mode !== "edit") return;
        validateDates();
        const card = fields.card_last_4;
        card.setCustomValidity(/^[0-9]{4}$/.test(card.value) ? "" : "Kartın son 4 hanesini girin.");
        const data = values();
        const paid = fields.manual_payment;
        const debt = fields.total_debt;
        debt.setCustomValidity(data.total_debt ? "" : "−999.999,99 ile 999.999.999,99 TL arasında girin.");
        paid.setCustomValidity(
            automatic || data.manual_payment ? "" : "0 ile 999.999.999,99 TL arasında girin.",
        );
        dirty = [];
        const names = [];
        for (const group of groups) {
            const key = group.dataset.editField;
            const changed =
                data[key] !== state.values[key] || (key === "manual_payment" && !automatic && !data[key]);
            group.classList.toggle("is-changed", changed);
            group.querySelector("[data-undo]").hidden = !changed;
            if (changed) {
                dirty.push(group.querySelector(".review-label").textContent);
                names.push(key);
            }
        }
        summary.classList.toggle("is-empty", !dirty.length);
        draft.textContent = summary.querySelector("strong").textContent = dirty.length + " alan değişti";
        summary.querySelector("span").textContent = (
            names.length > 3 ? names.map((name) => shortLabels[name]) : dirty
        ).join(", ");
        paymentMessage = paymentHint(
            state.payment_period,
            names.some((key) => ["bank_name", "card_last_4", "statement_date"].includes(key)),
        );
        const invalid = form.querySelector("input:invalid");
        save.disabled = saving || !dirty.length || !!invalid || !data.bank_name;
        for (const input of form.querySelectorAll("input.review-input")) {
            const invalidField = !input.validity.valid;
            input.setAttribute("aria-invalid", String(invalidField));
            input.closest(".review-field").querySelector("[data-field-error]").textContent = invalidField
                ? input.validity.valueMissing && input.hasAttribute("data-review-date")
                    ? "Tarih girin."
                    : input.validationMessage
                : "";
        }
        if (!find("[data-status]").hidden) status("");
    }

    function resetAll() {
        for (const name of Object.keys(state.values)) resetField(name);
        update();
    }

    function leaveEditor(next) {
        paymentInfo.hide();
        changesInfo.hide();
        scroll = body.scrollTop;
        returnFocus = document.activeElement;
        for (const toggle of form.querySelectorAll('[data-bs-toggle="dropdown"]')) {
            bootstrap.Dropdown.getInstance(toggle)?.hide();
        }
        view(next);
    }

    function confirmSave(message) {
        leaveEditor("confirm");
        question.querySelector("span").textContent = message;
        question.focus();
    }

    function resume() {
        history.close();
        view("edit");
        body.scrollTop = scroll;
        returnFocus?.focus({ preventScroll: true });
        update();
    }

    async function submit(confirmed) {
        if (saving || !state || save.disabled) return;
        const payload = { ...values(), version: state.version, confirmed };
        saving = true;
        save.disabled = accept.disabled = back.disabled = true;
        body.inert = true;
        form.setAttribute("aria-busy", "true");
        try {
            const data = await apiRequest(url, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (!data.ok) throw new Error("Ekstre kaydedilemedi. Oturumunuzu kontrol edin.");
            dirty = [];
            redirectWithFlash(data.redirect, data.message, "success");
        } catch (error) {
            body.inert = false;
            if (error.data?.code === "confirmation") confirmSave(error.message);
            else {
                if (confirmed) resume();
                status(error.message, true);
            }
        } finally {
            body.inert = false;
            saving = false;
            save.disabled = !dirty.length;
            accept.disabled = back.disabled = false;
            form.removeAttribute("aria-busy");
        }
    }

    modal.addEventListener("show.bs.modal", async (event) => {
        url = event.relatedTarget.dataset.editUrl;
        view("loading");
        status("Ekstre yükleniyor…");
        controller = new AbortController();
        const { signal } = controller;
        try {
            const data = await apiRequest(url, { signal });
            if (signal.aborted) return;
            if (!data.values) throw new Error("Ekstre yüklenemedi. Sayfayı yenileyin.");
            state = data;
            setSource(data);
            view("edit");
            resetAll();
        } catch (error) {
            if (!signal.aborted) status(error.message, true);
        }
    });
    modal.addEventListener("hide.bs.modal", (event) => {
        if (saving) {
            event.preventDefault();
            return;
        }
        controller?.abort();
        history.close();
    });
    modal.addEventListener("hidden.bs.modal", () => {
        dirty = [];
        paymentMessage = "";
        state = null;
        for (const toggle of form.querySelectorAll('[data-bs-toggle="dropdown"]')) {
            bootstrap.Dropdown.getInstance(toggle)?.hide();
        }
        form.reset();
        find("[data-subtitle]").textContent = "";
        view("loading");
    });
    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (mode === "edit") submit(false);
    });
    form.addEventListener("input", (event) => {
        if (event.target === fields.manual_payment) {
            automatic =
                state.values.manual_payment == null &&
                (parseAmount(event.target) === state.automatic_payment ||
                    (!event.target.value && state.automatic_payment == null));
        }
        update();
    });
    form.addEventListener("change", update);
    for (const input of form.querySelectorAll("[data-money]")) {
        input.addEventListener("blur", () => {
            const value = parseAmount(input);
            if (value) input.value = displayAmount(value);
        });
    }
    for (const button of form.querySelectorAll("[data-undo]")) {
        button.onclick = () => {
            resetField(button.dataset.undo);
            update();
            (button.dataset.undo === "bank_name" ? picker.toggle : fields[button.dataset.undo]).focus();
        };
    }
    find("[data-reset]").onclick = resetAll;
    historyButton.onclick = () => {
        leaveEditor("history");
        history.open(url.replace(/\/edit$/, "/history"));
    };
    back.onclick = resume;
    accept.onclick = () => submit(true);
}

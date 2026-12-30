import { bankImage, infoTooltip, panelTip } from "../shared/panel_controls.js";
import { showSettingsToast } from "../shared/feedback.js";
import { apiRequest } from "../api.js";
import { saveScrollPosition } from "../navigation.js";

function tagField(input, container, onChange, valid) {
    let fixed = [],
        values = [];
    function render() {
        container.replaceChildren();
        for (const label of [...fixed, ...values]) {
            const chip = document.createElement("span");
            chip.className = "bank-chip";
            chip.textContent = label;
            if (fixed.includes(label)) {
                const mark = document.createElement("i");
                mark.className = "bi bi-check2-circle";
                mark.setAttribute("role", "img");
                mark.setAttribute("aria-label", "Sabit");
                chip.prepend(mark);
                container.append(chip);
                continue;
            }
            const remove = document.createElement("button");
            remove.type = "button";
            remove.textContent = "×";
            remove.setAttribute("aria-label", label + " adını kaldır");
            remove.onclick = () => {
                values = values.filter((value) => value !== label);
                render();
                onChange();
                input.focus();
            };
            chip.append(remove);
            container.append(chip);
        }
    }
    function current() {
        const label = input.value.trim().replace(/\s+/g, " ");
        if (
            !label ||
            [...fixed, ...values].some((v) => v.localeCompare(label, "tr", { sensitivity: "base" }) === 0)
        )
            return values;
        return [...values, label];
    }
    function commit() {
        if (!valid()) return;
        values = current();
        input.value = "";
        render();
    }
    input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.isComposing) return;
        event.preventDefault();
        commit();
        onChange();
    });
    return {
        load(items = [], locked = []) {
            fixed = locked;
            values = [...items];
            render();
        },
        commit,
        current,
    };
}

export function initializeBanks() {
    // Önceden açılmış panellerde silinen veya okunamayan görselleri de karşıla.
    function recoverIcon(img) {
        if (!img.matches?.(".bank-icon img,.review-bank-picker img")) return;
        const icon = document.createElement("i");
        icon.className = "bi bi-bank2";
        icon.setAttribute("aria-hidden", "true");
        img.closest(".bank-icon")?.classList.add("bank-icon-fallback");
        img.replaceWith(icon);
    }
    document.addEventListener("error", (event) => recoverIcon(event.target), true);
    document.querySelectorAll(".bank-icon img,.review-bank-picker img").forEach((img) => {
        if (img.complete && !img.naturalWidth) recoverIcon(img);
    });
    const el = document.getElementById("bankManager");
    const get = (id) => el.querySelector("#" + id);
    const modal = bootstrap.Modal.getOrCreateInstance(el);
    const open = document.getElementById("openBanks");
    const form = get("bankEditor"),
        list = get("bankList"),
        search = get("bankSearch");
    const file = get("bankFile"),
        reset = get("resetLogo"),
        message = get("bankMessage");
    const name = get("bankName"),
        undo = get("undoBankName"),
        submit = get("saveBank");
    const domain = get("bankDomain"),
        domainStatus = get("bankDomainStatus");
    const dialog = document.getElementById("bankConfirm");
    const confirmation = bootstrap.Modal.getOrCreateInstance(dialog);
    const deleteDialog = document.getElementById("bankDeleteModal");
    const deleteConfirmation = bootstrap.Modal.getOrCreateInstance(deleteDialog);
    let domainCheck = null;
    const rule = get("bankIdentifiers"),
        ruleError = get("bankRuleError");
    const tags = tagField(rule, get("identifierTags"), updateForm, validRule);
    const token = (value) =>
        value
            .toLocaleLowerCase("tr")
            .replaceAll("ı", "i")
            .normalize("NFKD")
            .replace(/[^\p{L}\p{N}]/gu, "");
    let sharedBrands = null;
    function validRule() {
        if (!sharedBrands) return false;
        const invalid = sharedBrands.has(token(rule.value));
        rule.setAttribute("aria-invalid", String(invalid));
        ruleError.textContent = invalid ? "Bu bir ortak kart markası. Banka adını da yazın." : "";
        return !invalid;
    }
    for (const button of form.querySelectorAll("[data-bank-help]")) {
        infoTooltip(button, () => button.dataset.bankHelp);
    }
    let statementTrigger = null;
    let createdBank = null;
    let loadId = 0;
    let banks = [],
        selected = null,
        changed = false,
        removeLogo = false,
        busy = false,
        previewId = 0;

    function notify(text = "", error = false) {
        message.textContent = text;
        message.hidden = !text;
        message.className = "small mb-3 " + (error ? "text-danger" : "text-success");
        el.querySelector(".modal-body").scrollTop = 0;
    }
    function render() {
        const query = search.value.trim().toLocaleLowerCase("tr");
        list.replaceChildren();
        for (const bank of banks) {
            if (!bank.name.toLocaleLowerCase("tr").includes(query)) continue;
            const row = document.createElement("button");
            row.type = "button";
            row.className = "bank-entry";
            const name = document.createElement("strong");
            name.textContent = bank.name;
            const description = document.createElement("small");
            description.textContent = !bank.active
                ? "Pasif"
                : bank.custom_icon
                  ? "Özel logo"
                  : bank.icon
                    ? "Varsayılan logo"
                    : "Genel simge";
            const edit = document.createElement("i");
            edit.className = "bi bi-pencil";
            edit.setAttribute("aria-hidden", "true");
            row.append(bankImage(bank.icon), name, description, edit);
            row.addEventListener("click", () => editBank(bank));
            list.append(row);
        }
        if (!list.children.length) list.textContent = "Banka bulunamadı.";
    }
    function directory() {
        previewId++;
        domainCheck = null;
        form.reset();
        form.hidden = get("bankActions").hidden = true;
        get("bankDirectory").hidden = false;
        notify();
        render();
        search.focus();
    }
    function preview(url) {
        for (const box of el.querySelectorAll(".bank-sample > span")) box.replaceChildren(bankImage(url));
        get("bankFileName").textContent = file.files[0]?.name || "Henüz görsel seçilmedi";
        updateForm();
        reset.hidden = !file.files.length && (!selected?.custom_icon || removeLogo);
    }
    function editBank(bank) {
        previewId++;
        selected = bank;
        domainCheck = null;
        removeLogo = false;
        form.reset();
        form.querySelector("details").open = false;
        notify();
        get("bankDirectory").hidden = true;
        form.hidden = get("bankActions").hidden = false;
        name.value = bank?.name || "";
        tags.load(bank?.identifiers, bank?.fixed_identifiers);
        domain.value = bank?.domain || "";
        get("deleteBank").hidden = !bank || bank.builtin;
        get("enableBank").hidden = !bank || bank.active;
        submit.textContent = bank ? "Kaydet" : "Banka ekle";
        preview(bank?.icon);
        name.focus();
    }
    const cleanName = () => name.value.trim().replace(/\s+/g, " ");
    function cleanDomain() {
        const value = domain.value.trim().toLowerCase();
        return value === "www." ? value : value.replace(/^www\./, "");
    }
    function validDomain() {
        const value = cleanDomain();
        if (domainCheck?.value !== value) domainCheck = null;
        const invalid =
            value &&
            (!/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(value) ||
                banks.some((b) => b.key !== selected?.key && b.domain === value) ||
                domainCheck?.valid === false);
        domain.setAttribute("aria-invalid", String(Boolean(invalid)));
        domainStatus.className = "ms-auto " + (invalid ? "text-danger" : "text-muted");
        domainStatus.textContent = invalid
            ? "Geçersiz"
            : domainCheck?.valid === null
              ? "Doğrulanamadı"
              : domainCheck?.valid === true
                ? "Geçerli"
                : domainCheck
                  ? "Kontrol ediliyor…"
                  : "";
        return !invalid;
    }
    function verifyDomain() {
        const value = cleanDomain();
        if (!validDomain() || !value || value === selected?.domain) return;
        if (domainCheck) return domainCheck.request;
        const check = { value };
        domainCheck = check;
        validDomain();
        const body = new URLSearchParams({ domain: value, key: selected?.key || "" });
        check.request = apiRequest("/settings/banks/check-domain", { method: "POST", body })
            .then((data) => {
                check.valid = data.valid ?? null;
            })
            .catch(() => {
                check.valid = null;
            })
            .finally(() => {
                if (check === domainCheck) updateForm();
            });
        return check.request;
    }
    domain.addEventListener("blur", verifyDomain);
    function changes() {
        const rows = [];
        const nextName = cleanName(),
            nextDomain = cleanDomain();
        if (nextName !== (selected?.name || "")) rows.push(["Banka adı", selected?.name, nextName]);
        if (file.files.length || removeLogo) {
            const fallback = selected?.default_icon ? "Varsayılan logo" : "Genel simge";
            rows.push([
                "Banka logosu",
                selected?.custom_icon ? "Özel logo" : fallback,
                file.files[0]?.name || fallback,
            ]);
        }
        if (nextDomain !== (selected?.domain || ""))
            rows.push(["Resmî alan adı", selected?.domain, nextDomain || "Kaldırılacak"]);
        const before = selected?.identifiers || [],
            after = tags.current();
        for (const value of after) if (!before.includes(value)) rows.push(["Tanıma kuralı", null, value]);
        for (const value of before) if (!after.includes(value)) rows.push(["Tanıma kuralı", value, null]);
        return rows;
    }
    function updateForm() {
        const saved = selected?.name || "";
        const target = cleanName() === saved ? selected?.original_name : saved;
        undo.hidden = !selected || cleanName() === target;
        panelTip(undo, "Geri al → " + (target || ""));
        undo.dataset.target = target || "";
        const valid = validRule() && validDomain();
        submit.disabled = busy || !cleanName() || !valid || !changes().length;
    }
    undo.addEventListener("click", () => {
        name.value = undo.dataset.target;
        updateForm();
        name.focus();
    });
    form.addEventListener("input", updateForm);
    file.addEventListener("change", () => {
        const image = file.files[0],
            id = ++previewId;
        if (!image) return preview(removeLogo ? selected?.default_icon : selected?.icon);
        notify();
        const invalid = () => {
            if (id !== previewId) return;
            file.value = "";
            preview(removeLogo ? selected?.default_icon : selected?.icon);
            notify("En fazla 2 MB boyutunda PNG, JPG veya WebP seçin.", true);
        };
        if (image.size > 2 * 1024 * 1024 || !["image/png", "image/jpeg", "image/webp"].includes(image.type))
            return invalid();
        const reader = new FileReader();
        reader.onload = () => {
            if (id === previewId) preview(reader.result);
        };
        reader.onerror = invalid;
        reader.readAsDataURL(image);
    });
    reset.addEventListener("click", () => {
        previewId++;
        if (!file.files.length) removeLogo = true;
        file.value = "";
        preview(removeLogo ? selected?.default_icon : selected?.icon);
    });
    async function review() {
        if (busy || submit.disabled) return;
        const request = loadId;
        const context = selected;
        const value = cleanDomain();
        await verifyDomain();
        if (request !== loadId || form.hidden || selected !== context || value !== cleanDomain() || submit.disabled || busy) return;
        name.value = cleanName();
        domain.value = value;
        tags.commit();
        const rows = changes();
        if (!rows.length) return;
        if (rows.length === 1 && rows[0][0] === "Banka logosu") return save("save");
        const summary = document.getElementById("bankChanges");
        summary.replaceChildren();
        for (const [field, before, after] of rows) {
            const row = document.createElement("div");
            row.className = "settings-save-summary-item";
            const label = document.createElement("strong");
            label.textContent = field;
            const values = document.createElement("span");
            values.textContent = (before || "—") + " → " + (after || "—");
            row.append(label, values);
            summary.append(row);
        }
        confirmation.show();
    }
    async function save(action) {
        if (busy) return;
        const body = action === "save" ? new FormData(form) : new FormData();
        if (action === "save") {
            body.set("replace_rules", "true");
            for (const value of tags.current()) body.append("identifiers", value);
            body.set("rules_version", "2");
        }
        body.set("key", selected?.key || "");
        if (selected) body.set("revision", selected.revision);
        body.set("action", action);
        if (!file.files.length) body.delete("logo");
        if (removeLogo) body.set("reset_logo", "true");
        busy = true;
        const activeDialog = action === "delete" ? deleteDialog : dialog;
        const controls = [
            ...el.querySelectorAll("button:enabled,input:enabled"),
            ...activeDialog.querySelectorAll("button:enabled"),
        ];
        controls.forEach((control) => (control.disabled = true));
        try {
            const data = await apiRequest("/settings/banks", { method: "POST", body });
            banks = data.banks;
            if (statementTrigger) {
                createdBank = banks.find((bank) => bank.key === data.key);
            } else {
                changed = true;
                search.value = "";
                directory();
            }
            showSettingsToast(
                {
                    delete: "Banka silindi.",
                    enable: "Banka etkinleştirildi.",
                    save: selected ? "Banka güncellendi." : "Banka eklendi.",
                }[action],
            );
        } catch (error) {
            notify(error.message, true);
        } finally {
            busy = false;
            controls.forEach((control) => (control.disabled = false));
            if (action === "save") confirmation.hide();
            else if (action === "delete") deleteConfirmation.hide();
            else if (form.hidden) search.focus();
        }
    }
    const addButtons = document.querySelectorAll("[data-add-bank]");
    for (const button of addButtons) {
        button.addEventListener("click", () => modal.show(button));
    }
    function addToPickers(bank) {
        for (const button of addButtons) {
            const item = document.createElement("li");
            const option = document.createElement("button");
            option.type = "button";
            option.className = "dropdown-item";
            option.dataset.bank = bank.name;
            option.setAttribute("aria-pressed", "false");
            option.append(bankImage(bank.icon), " " + bank.name);
            item.append(option);
            const last = button.closest("li");
            const next = Array.from(last.parentElement.querySelectorAll("[data-bank]"))
                .find((row) => row.dataset.bank.localeCompare(bank.name, "tr") > 0);
            (next?.closest("li") || last).before(item);
            if (button === statementTrigger) {
                button.closest(".review-bank-picker").dispatchEvent(new CustomEvent("bank-added", { detail: option }));
            }
        }
    }
    open.addEventListener("click", () => modal.show(open));
    const retryCatalog = get("retryBankCatalog");
    el.addEventListener("show.bs.modal", ({ relatedTarget }) => {
        sharedBrands = null;
        statementTrigger = relatedTarget?.matches("[data-add-bank]") ? relatedTarget : null;
        get("bankBack").hidden = Boolean(statementTrigger);
        search.value = "";
        banks = [];
        if (statementTrigger) {
            editBank(null);
        } else {
            directory();
            list.textContent = "Bankalar yükleniyor…";
            get("newBank").disabled = true;
        }
        loadCatalog();
    });
    async function loadCatalog() {
        const request = ++loadId;
        retryCatalog.hidden = true;
        try {
            const data = await apiRequest("/settings/banks");
            if (request !== loadId) return;
            if (!Array.isArray(data.banks) || !Array.isArray(data.shared_brands)) {
                throw new Error("Banka listesi alınamadı.");
            }
            banks = data.banks;
            sharedBrands = new Set(data.shared_brands.map(token));
            if (statementTrigger) updateForm();
            else {
                render();
                get("newBank").disabled = false;
            }
        } catch (error) {
            if (request !== loadId) return;
            list.textContent = "";
            notify(error.message, true);
            retryCatalog.hidden = false;
        }
    }
    retryCatalog.addEventListener("click", () => {
        notify();
        loadCatalog();
        (statementTrigger ? name : search).focus();
    });
    el.addEventListener("shown.bs.modal", () => {
        (statementTrigger ? name : search).focus();
    });
    el.addEventListener("hide.bs.modal", (event) => {
        if (busy) {
            event.preventDefault();
            return;
        }
        loadId++;
        previewId++;
        domainCheck = null;
    });
    el.addEventListener("hidden.bs.modal", () => {
        if (statementTrigger) {
            if (createdBank) addToPickers(createdBank);
            statementTrigger = createdBank = null;
        } else if (changed) {
            saveScrollPosition();
            location.reload();
        } else open.focus();
    });
    search.addEventListener("input", render);
    get("newBank").addEventListener("click", () => editBank(null));
    get("bankBack").addEventListener("click", () => directory());
    get("cancelBank").addEventListener("click", () => statementTrigger ? modal.hide() : directory());
    const deleteButton = get("deleteBank");
    for (const [panel, trigger] of [
        [dialog, submit],
        [deleteDialog, deleteButton],
    ]) {
        panel.addEventListener("hide.bs.modal", (event) => {
            if (busy) event.preventDefault();
        });
        panel.addEventListener("hidden.bs.modal", () => {
            if (createdBank) modal.hide();
            else if (form.hidden) search.focus();
            else if (!message.hidden) name.focus();
            else trigger.focus();
        });
    }
    document.getElementById("confirmBank").addEventListener("click", () => save("save"));
    deleteButton.addEventListener("click", () => {
        if (busy || !selected || selected.builtin) return;
        const row = document.createElement("div");
        row.className = "settings-save-summary-item";
        const label = document.createElement("strong");
        label.textContent = "Banka adı";
        const bankName = document.createElement("span");
        bankName.textContent = selected.name;
        row.append(label, bankName);
        document.getElementById("bankDeleteSummary").replaceChildren(row);
        deleteConfirmation.show();
    });
    document.getElementById("confirmBankDeleteBtn").addEventListener("click", () => save("delete"));
    get("enableBank").addEventListener("click", () => save("enable"));
    form.addEventListener("submit", (event) => {
        event.preventDefault();
        review();
    });
}

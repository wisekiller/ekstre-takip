import { initializeManagedUsers } from "./managed_users.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, showSettingsToast } from "../shared/feedback.js";
import { registerDraft } from "./drafts.js";

export function initializeAccountSettings() {
    const integrationForm = document.getElementById("personalIntegrationsForm");
    const getData = (url) => apiRequest(url, { method: "GET" });
    const postData = (url, data) =>
        apiRequest(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
        });
    const showError = (error) => showSettingsToast(error.message, "danger");

    initializeManagedUsers({ getData, postData, showError });

    const groups = {
        gemini: ["gemini_api_key"],
        mail: ["email_user", "email_password", "mail_folder"],
        telegram: ["telegram_bot_token", "telegram_chat_id"],
    };
    const checks = new Map();
    const belongs = (service, key) => !service || groups[service].includes(key) || key === service + "_enabled";
    const mailSwitch = document.getElementById("mailEnabled");
    const mailEditor = document.getElementById("mailEditor");
    const mailPassword = document.getElementById("integration-email_password");
    const gmailAddress = document.getElementById("integration-email_user");
    const gmailError = document.getElementById("gmailAddressError");
    const telegramSwitch = document.getElementById("telegramEnabled");
    const telegramEditor = document.getElementById("telegramEditor");
    const preferences = document.getElementById("telegramPreferences");
    const reminderDays = document.getElementById("reminderDays");
    const chatId = document.getElementById("integration-telegram_chat_id");
    const botKey = document.getElementById("integration-telegram_bot_token");
    const mailFolder = document.getElementById("integration-mail_folder");
    const picker = document.getElementById("mailFolderPicker");
    const folders = document.getElementById("mailFolders");
    if (mailFolder) {
        bootstrap.Dropdown.getOrCreateInstance(mailFolder, {
            boundary: "viewport",
            popperConfig: defaults => ({ ...defaults, strategy: "fixed" }),
        });
        mailFolder.addEventListener("show.bs.dropdown", () => {
            for (const option of folders.querySelectorAll("button")) {
                option.classList.toggle("active", option.textContent === mailFolder.value);
            }
        });
    }
    function changedMailAccount() {
        return saved && gmailAddress && gmailAddress.value.trim().toLowerCase() !== (saved.email_user || "").toLowerCase();
    }

    function setFolders(names) {
        if (!picker) return;
        bootstrap.Dropdown.getInstance(mailFolder)?.hide();
        picker.hidden = !names;
        if (saved && !names) mailFolder.value = changedMailAccount() ? "" : saved.mail_folder ?? "";
        if (names && changedMailAccount() && !names.includes(mailFolder.value)) mailFolder.value = "";
        folders.replaceChildren(...(names || []).map(name => {
            const item = document.createElement("button");
            item.type = "button";
            item.className = "dropdown-item text-wrap text-break";
            item.textContent = name;
            return item;
        }));
        if (names && !names.length) {
            const note = document.createElement("div");
            note.className = "dropdown-item-text small text-body-secondary";
            note.textContent = "Klasör listesi alınamadı. Bağlantıyı tekrar test edin.";
            folders.append(note);
        }
    }
    mailFolder?.addEventListener("keydown", event => {
        if (event.key !== "ArrowDown" || !folders.querySelector("button")) return;
        event.preventDefault();
        bootstrap.Dropdown.getOrCreateInstance(mailFolder).show();
        folders.firstElementChild.focus();
    });
    folders?.addEventListener("click", event => {
        const item = event.target.closest(".dropdown-item");
        if (!item) return;
        mailFolder.value = item.textContent;
        mailFolder.dispatchEvent(new Event("input", { bubbles: true }));
        mailFolder.focus();
    });
    const configuredSecrets = new Set();
    const revealedSecrets = new Map();
    const clearedSecrets = new Set();
    let saved = null;
    let saving = false;
    let revealVersion = 0;
    let loadVersion = 0;

    function validateGmailAddress(complete = false) {
        if (!gmailAddress) return;
        let value = gmailAddress.value.trim();
        if (complete && value && !value.includes("@")) {
            const caret = gmailAddress.selectionStart;
            value += "@gmail.com";
            gmailAddress.value = value;
            if (caret !== null) gmailAddress.setSelectionRange(caret, caret);
        }
        const error =
            value && !/^[a-z0-9][a-z0-9._+-]*@gmail\.com$/i.test(value)
                ? "Mail taraması için @gmail.com ile biten bir adres girin."
                : "";
        gmailAddress.setCustomValidity(error);
        gmailAddress.setAttribute("aria-invalid", String(Boolean(error)));
        gmailError.textContent = error;
        gmailError.hidden = !error;
    }

    function setSecretVisibility(button, field, visible) {
        field.type = visible ? "text" : "password";
        button.setAttribute("aria-pressed", String(visible));
        const action = visible ? "Gizle" : "Göster";
        panelTip(button, action);
        const label = field.labels[0]?.textContent || "Değer";
        button.setAttribute("aria-label", `${label} ${action.toLocaleLowerCase("tr-TR")}`);
        button.querySelector("i").className = visible ? "bi bi-eye" : "bi bi-eye-slash";
    }

    const secretButtons = [...(integrationForm?.querySelectorAll("[data-integration-secret]") || [])];

    function hideSecrets() {
        revealVersion += 1;
        for (const button of secretButtons) {
            const name = button.dataset.integrationSecret;
            const field = integrationForm.elements.namedItem(name);
            if (revealedSecrets.get(name) === field.value) field.value = "";
            setSecretVisibility(button, field, false);
        }
        revealedSecrets.clear();
    }

    function readSettings() {
        const values = Object.fromEntries(new FormData(integrationForm));
        const secrets = Object.fromEntries(
            secretButtons
                .map((button) => button.dataset.integrationSecret)
                .filter(
                    (name) =>
                        clearedSecrets.has(name) ||
                        (values[name] && values[name] !== revealedSecrets.get(name)),
                )
                .map((name) => [name, values[name]]),
        );
        for (const button of secretButtons) delete values[button.dataset.integrationSecret];
        if (mailSwitch) {
            values.mail_enabled = mailSwitch.checked;
            if (!mailSwitch.checked) {
                values.email_user = saved?.email_user ?? gmailAddress.value;
                values.mail_folder = saved?.mail_folder ?? mailFolder.value;
                delete secrets.email_password;
            }
        }
        if (!telegramSwitch) return { values, secrets };
        values.telegram_enabled = telegramSwitch.checked;
        if (!values.telegram_enabled) {
            values.telegram_chat_id = saved?.telegram_chat_id ?? chatId.value;
            delete secrets.telegram_bot_token;
        }
        return { values, secrets };
    }

    function needsSecret(field) {
        return !configuredSecrets.has(field.name) || clearedSecrets.has(field.name);
    }

    function updateIntegrationActions() {
        if (!saved) {
            for (const item of checks.values()) item.save.disabled = true;
            return;
        }
        if (telegramSwitch) {
            preferences.hidden = telegramEditor.hidden = !telegramSwitch.checked;
            chatId.required = telegramSwitch.checked;
            botKey.required = telegramSwitch.checked && needsSecret(botKey);
        }
        if (mailSwitch) {
            mailEditor.hidden = mailEditor.disabled = !mailSwitch.checked;
            gmailAddress.required = mailSwitch.checked;
            mailPassword.required = mailSwitch.checked && (changedMailAccount() || needsSecret(mailPassword));
            mailPassword.setCustomValidity(
                mailPassword.value && !mailPassword.value.trim() ? "Uygulama parolasını girin." : "",
            );
        }
        const changes = pendingChanges();
        for (const [service, item] of checks) {
            const active = !item.toggle || item.toggle.checked;
            item.button.hidden = item.status.hidden = !active;
            const changed = Object.keys(changes).some(key => belongs(service, key));
            item.save.disabled = saving || !changed || !isValid(service, changes);
        }
    }

    function isValid(service, changes) {
        if (service === "mail" && mailSwitch.checked) {
            if (!gmailAddress.validity.valid || !mailPassword.validity.valid) return false;
            return !changedMailAccount() || Boolean(changes.email_password && !picker.hidden &&
                Array.from(folders.querySelectorAll("button")).some(item => item.textContent === mailFolder.value));
        }
        if (service === "telegram" && telegramSwitch.checked) {
            return Boolean(chatId.value.trim() && ((!botKey.required && !botKey.value) || botKey.value.trim()));
        }
        return true;
    }

    let snapshot;

    function displayDays(days) {
        if (!reminderDays || !Array.isArray(days)) return;
        snapshot.values.telegram_reminder_days = days;
        for (const input of reminderDays.querySelectorAll("input")) {
            input.checked = days.includes(Number(input.value));
        }
    }

    reminderDays?.addEventListener("change", async () => {
        if (!saved || saving) return;
        const days = Array.from(reminderDays.querySelectorAll("input:checked"), input => Number(input.value));
        const active = document.activeElement;
        saving = reminderDays.disabled = true;
        updateIntegrationActions();
        try {
            const data = await postData("/settings/integrations", { telegram_reminder_days: days });
            displayDays(data.values.telegram_reminder_days);
            document.dispatchEvent(new CustomEvent("integrations:updated", { detail: data }));
            showSettingsToast(days.length ? "Ödeme hatırlatmaları güncellendi." : "Ödeme hatırlatmaları kapatıldı.");
        } catch (error) {
            displayDays(snapshot.values.telegram_reminder_days);
            showError(error);
        } finally {
            saving = reminderDays.disabled = false;
            if (reminderDays.contains(active) && document.activeElement === document.body) {
                active.focus({ preventScroll: true });
            }
            updateIntegrationActions();
        }
    });

    function renderIntegrations(data, service = null) {
        if (!service) {
            snapshot = data;
            saved = {};
        } else if (service === "mail") {
            snapshot.mail_revision = data.mail_revision;
        }
        revealVersion++;
        for (const [name, value] of Object.entries(data.values)) {
            if (!belongs(service, name)) continue;
            snapshot.values[name] = value;
            const field = integrationForm.elements.namedItem(name);
            if (field) field.value = value;
        }
        for (const button of secretButtons) {
            const name = button.dataset.integrationSecret;
            if (!belongs(service, name)) continue;
            const field = integrationForm.elements[name];
            const configured = data.configured[name];
            snapshot.configured[name] = configured;
            if (configured) configuredSecrets.add(name);
            else configuredSecrets.delete(name);
            clearedSecrets.delete(name);
            revealedSecrets.delete(name);
            field.value = "";
            field.placeholder = configured ? "Kayıtlı" : "Tanımlı değil";
            setSecretVisibility(button, field, false);
        }
        if (mailSwitch && belongs(service, "mail_enabled")) {
            mailSwitch.checked = data.values.mail_enabled;
            mailEditor.disabled = !mailSwitch.checked;
            validateGmailAddress();
        }
        if (telegramSwitch && belongs(service, "telegram_enabled")) {
            telegramSwitch.checked = data.values.telegram_enabled;
            displayDays(data.values.telegram_reminder_days);
        }
        for (const [name, value] of Object.entries(readSettings().values)) {
            if (belongs(service, name)) saved[name] = data.values[name] ?? value;
        }
        updateIntegrationActions();
    }

    document.querySelector('[data-settings-tab="integrations"]')?.addEventListener("click", async () => {
        if (saving) return;
        const version = ++loadVersion;
        saved = null;
        integrationForm.inert = true;
        updateIntegrationActions();
        try {
            const data = await getData("/settings/integrations");
            if (version !== loadVersion) return;
            for (const [service, item] of checks) {
                const keys = [...groups[service], service + "_enabled"];
                if (keys.some(key => data.values[key] !== snapshot?.values[key] ||
                    data.configured[key] !== snapshot?.configured[key])) item.reset();
            }
            renderIntegrations(data);
            integrationForm.inert = false;
            integrationForm.dispatchEvent(new Event("integrations:loaded"));
        } catch (error) {
            if (version === loadVersion) showError(error);
        }
    });
    gmailAddress?.addEventListener("input", () => {
        validateGmailAddress(true);
        if (!saved) return;
        mailPassword.value = "";
        const button = secretButtons.find(button => button.dataset.integrationSecret === "email_password");
        if (button) setSecretVisibility(button, mailPassword, false);
        revealedSecrets.delete("email_password");
        clearedSecrets.delete("email_password");
        revealVersion++;
        mailPassword.placeholder = changedMailAccount() ? "Yeni hesabın uygulama şifresi" :
            configuredSecrets.has("email_password") ? "Kayıtlı" : "Tanımlı değil";
    });
    for (const toggle of [mailSwitch, telegramSwitch]) {
        toggle?.addEventListener("change", () => {
            if (!toggle.checked) hideSecrets();
        });
    }
    integrationForm?.addEventListener("input", updateIntegrationActions);
    integrationForm?.addEventListener("change", updateIntegrationActions);
    for (const button of secretButtons) {
        const name = button.dataset.integrationSecret;
        const field = integrationForm.elements.namedItem(name);
        field.addEventListener("input", () => {
            revealVersion++;
            if (!field.value && revealedSecrets.has(name)) clearedSecrets.add(name);
            if (field.value) clearedSecrets.delete(name);
        });
        button.addEventListener("click", async () => {
            if (field.type === "text") {
                if (revealedSecrets.get(name) === field.value) field.value = "";
                revealedSecrets.delete(name);
                setSecretVisibility(button, field, false);
                updateIntegrationActions();
                return;
            }
            if (!field.value && configuredSecrets.has(name) && !clearedSecrets.has(name) &&
                !(field === mailPassword && changedMailAccount())) {
                const version = revealVersion;
                button.disabled = true;
                try {
                    const { value } = await postData(`/settings/integrations/secret/${name}`, {});
                    if (version !== revealVersion || field.value) return;
                    revealedSecrets.set(name, value);
                    field.value = value;
                } catch (error) {
                    showError(error);
                    return;
                } finally {
                    button.disabled = false;
                }
            }
            setSecretVisibility(button, field, true);
        });
    }
    document.getElementById("settingsModal")?.addEventListener("hidden.bs.modal", () => {
        hideSecrets();
        updateIntegrationActions();
    });
    document
        .querySelectorAll('[data-settings-tab]:not([data-settings-tab="integrations"])')
        .forEach((tab) => {
            tab.addEventListener("click", hideSecrets);
        });
    function pendingChanges(service = null) {
        const { values, secrets } = readSettings();
        const changes = Object.fromEntries(Object.entries(values).filter(([key, value]) => value !== saved[key]));
        return Object.fromEntries(Object.entries({ ...changes, ...secrets }).filter(([key]) => belongs(service, key)));
    }
    function changedFields() {
        if (!saved) return [];
        const labels = { mail_enabled: "Gmail entegrasyonu", telegram_enabled: "Telegram entegrasyonu" };
        const fields = Object.keys(pendingChanges());
        return fields.map(key => labels[key] || integrationForm.elements[key].labels[0].textContent.trim());
    }
    const dirty = () => changedFields().length > 0;
    registerDraft("integrations", { dirty, changes: changedFields, save: saveSettings, discard() {
        for (const item of checks.values()) item.reset();
        renderIntegrations(snapshot);
    } });
    for (const box of integrationForm.querySelectorAll("[data-connection]")) {
        const service = box.dataset.connection;
        const button = box.querySelector("[data-check]");
        const status = box.querySelector("[role=status]");
        let version = 0;
        const reset = (clearFolders = true) => {
            version++;
            button.disabled = false;
            status.className = "text-body-secondary";
            status.textContent = "Doğrulanmadı";
            if (service === "mail" && clearFolders) {
                setFolders(null);
                if (changedMailAccount()) status.textContent = "Bağlantıyı test edin ve yeni hesabın klasörünü seçin.";
            }
        };
        for (const field of groups[service]) {
            integrationForm.elements[field].addEventListener("input", () => reset(field !== "mail_folder"));
        }
        const toggle = document.getElementById(service + "Enabled");
        toggle?.addEventListener("change", () => reset());
        async function check() {
            if (!saved || (toggle && !toggle.checked)) return;
            if (service === "mail" && (!gmailAddress.reportValidity() || !mailPassword.reportValidity())) return;
            const request = ++version;
            const { values, secrets } = readSettings();
            const payload = { ...values, ...secrets };
            const fields = groups[service].filter(key => key in payload);
            status.textContent = "Kontrol ediliyor…";
            status.className = "text-body-secondary";
            button.disabled = true;
            try {
                const result = await postData("/settings/integrations/check/" + service,
                    Object.fromEntries(fields.map(key => [key, payload[key]])));
                if (version !== request) return;
                if (service === "mail") {
                    setFolders(result.folders);
                    updateIntegrationActions();
                }
                status.className = result.ok ? "text-success" : "text-danger";
                status.textContent = (result.ok ? "Bağlı · " + new Date().toLocaleString("tr-TR") + " · " : "") + result.message;
            } catch (error) {
                if (version !== request) return;
                status.className = "text-danger";
                if (service === "mail") {
                    setFolders(null);
                    updateIntegrationActions();
                }
                status.textContent = error.message;
            } finally {
                if (version === request) button.disabled = false;
            }
        }
        button.addEventListener("click", check);
        const save = box.querySelector("[data-save-integration]");
        save.addEventListener("click", () => saveSettings(service));
        checks.set(service, { reset, check, button, status, toggle, save });
    }
    integrationForm.addEventListener("submit", event => event.preventDefault());
    integrationForm.addEventListener("keydown", event => {
        if (event.key !== "Enter" || event.isComposing || reminderDays?.contains(event.target) || !event.target.matches("input:not([readonly])")) return;
        event.preventDefault();
        event.target.closest(".settings-option-row")?.querySelector("[data-save-integration]")?.click();
    });

    async function saveSettings(service = null) {
        if (saving || !saved) return false;
        const save = checks.get(service)?.save;
        const payload = pendingChanges(service);
        if (!Object.keys(payload).length) return false;
        for (const key of checks.keys()) {
            if (service && key !== service) continue;
            if (!isValid(key, payload)) {
                integrationForm.reportValidity();
                return false;
            }
        }
        saving = true;
        integrationForm.inert = true;
        if (save) setButtonLoading(save, true, "Kaydediliyor...");
        try {
            if (belongs(service, "mail_enabled") && changedMailAccount() && mailSwitch?.checked) {
                payload.mail_folder = mailFolder.value;
            }
            if (Object.keys(payload).some(key => belongs("mail", key))) payload.mail_revision = snapshot.mail_revision;
            const data = await postData("/settings/integrations", payload);
            renderIntegrations(data, service);
            document.dispatchEvent(new CustomEvent("integrations:updated", { detail: data }));
            for (const [key, item] of checks) {
                if (Object.keys(payload).some(field => belongs(key, field))) item.check();
            }
            showSettingsToast("Entegrasyon ayarları kaydedildi.");
            return true;
        } catch (error) {
            showError(error);
            return false;
        } finally {
            saving = false;
            integrationForm.inert = false;
            if (save) setButtonLoading(save, false);
            updateIntegrationActions();
        }
    }
}
import { panelTip } from "../shared/panel_controls.js";

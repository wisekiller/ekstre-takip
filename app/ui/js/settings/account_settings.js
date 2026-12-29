import { initializeManagedUsers } from "./managed_users.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, showSettingsToast } from "../shared/feedback.js";
import { registerDraft } from "./drafts.js";

export function initializeAccountSettings(preferences) {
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

    const save = document.getElementById("saveIntegrations");
    const mailSwitch = document.getElementById("mailEnabled");
    const mailEditor = document.getElementById("mailEditor");
    const mailPassword = document.getElementById("integration-email_password");
    const gmailAddress = document.getElementById("integration-email_user");
    const gmailError = document.getElementById("gmailAddressError");
    const telegramSwitch = document.getElementById("telegramEnabled");
    const telegramEditor = document.getElementById("telegramEditor");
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
        button.title = visible ? "Gizle" : "Göster";
        const label = field.labels[0]?.textContent || "Değer";
        button.setAttribute("aria-label", `${label} ${button.title.toLocaleLowerCase("tr-TR")}`);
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
            save.disabled = true;
            return;
        }
        const enabled = telegramSwitch?.checked;
        if (telegramSwitch) {
            telegramEditor.hidden = !enabled;
            chatId.required = enabled;
            botKey.required = enabled && needsSecret(botKey);
        }
        const telegramIncomplete =
            enabled && (!chatId.value.trim() || ((botKey.required || botKey.value) && !botKey.value.trim()));
        if (mailEditor) {
            mailEditor.hidden = mailEditor.disabled = !mailSwitch.checked;
            gmailAddress.required = mailSwitch.checked;
            mailPassword.required = mailSwitch.checked && (changedMailAccount() || needsSecret(mailPassword));
            mailPassword.setCustomValidity(
                mailPassword.value && !mailPassword.value.trim() ? "Uygulama parolasını girin." : "",
            );
            if (mailSwitch.checked && changedMailAccount() && (
                !readSettings().secrets.email_password || picker.hidden || !mailFolder.value ||
                !Array.from(folders.querySelectorAll("button")).some(item => item.textContent === mailFolder.value)
            )) {
                save.disabled = true;
                return;
            }
        }
        save.disabled = saving || telegramIncomplete || !integrationForm.checkValidity() || !dirty();
    }

    let snapshot;
    function renderIntegrations(data) {
        snapshot = data;
        hideSecrets();
        configuredSecrets.clear();
        clearedSecrets.clear();
        for (const [name, value] of Object.entries(data.values)) {
            const field = integrationForm.elements.namedItem(name);
            if (field) field.value = value;
        }
        for (const [name, configured] of Object.entries(data.configured)) {
            const field = integrationForm.elements.namedItem(name);
            if (!field) continue;
            if (configured) configuredSecrets.add(name);
            field.value = "";
            field.placeholder = configured ? "Kayıtlı" : "Tanımlı değil";
        }
        if (mailSwitch) {
            mailSwitch.checked = data.values.mail_enabled;
            mailEditor.disabled = !mailSwitch.checked;
        }
        if (telegramSwitch) telegramSwitch.checked = data.values.telegram_enabled ?? data.telegram_configured;
        saved = null;
        saved = readSettings().values;
        validateGmailAddress();
        updateIntegrationActions();
    }

    document.querySelector('[data-settings-tab="integrations"]')?.addEventListener("click", async () => {
        if (saving) return;
        const version = ++loadVersion;
        saved = null;
        integrationForm.inert = true;
        save.disabled = true;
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
        if (save) updateIntegrationActions();
    });
    document
        .querySelectorAll('[data-settings-tab]:not([data-settings-tab="integrations"])')
        .forEach((tab) => {
            tab.addEventListener("click", hideSecrets);
        });
    function changedFields() {
        if (!saved) return [];
        const { values, secrets } = readSettings();
        const labels = { mail_enabled: "Gmail entegrasyonu", telegram_enabled: "Telegram entegrasyonu" };
        const fields = [...Object.keys(values).filter(key => values[key] !== saved[key]), ...Object.keys(secrets)];
        const changes = fields.map(key => labels[key] || integrationForm.elements[key].labels[0].textContent.trim());
        if (telegramSwitch?.checked) changes.push(...preferences.changes());
        return changes;
    }
    const dirty = () => changedFields().length > 0;
    registerDraft("integrations", { dirty, changes: changedFields, save: saveSettings, discard() {
        preferences.discard();
        for (const item of checks.values()) item.reset();
        renderIntegrations(snapshot);
    } });
    const groups = {
        gemini: ["gemini_api_key"],
        mail: ["email_user", "email_password", "mail_folder"],
        telegram: ["telegram_bot_token", "telegram_chat_id"],
    };
    const checks = new Map();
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
        checks.set(service, { reset, check });
    }
    integrationForm?.addEventListener("submit", event => {
        event.preventDefault();
        saveSettings();
    });
    async function saveSettings() {
        if (saving || !integrationForm.reportValidity() || save.disabled) return false;
        const { values, secrets } = readSettings();
        const changes = Object.fromEntries(
            Object.entries(values).filter(
                ([key, value]) => JSON.stringify(value) !== JSON.stringify(saved[key]),
            ),
        );
        saving = true;
        integrationForm.inert = true;
        setButtonLoading(save, true, "Kaydediliyor...");
        try {
            const payload = { ...changes, ...secrets };
            if (changedMailAccount() && mailSwitch?.checked) payload.mail_folder = mailFolder.value;
            if (["mail_enabled", ...groups.mail].some(key => key in payload)) {
                payload.mail_revision = snapshot.mail_revision;
            }
            if (Object.keys(payload).length) {
                const data = await postData("/settings/integrations", payload);
                renderIntegrations(data);
                document.dispatchEvent(new CustomEvent("integrations:updated", { detail: data }));
                for (const [service, item] of checks) {
                    if ([...groups[service], service + "_enabled"].some(key => key in payload)) item.check();
                }
                showSettingsToast("Entegrasyon ayarları kaydedildi.");
            }
            if (telegramSwitch?.checked && preferences.dirty() && !(await preferences.save())) return false;
            if (!telegramSwitch?.checked) preferences.discard();
            return true;
        } catch (error) {
            showError(error);
        } finally {
            saving = false;
            integrationForm.inert = false;
            setButtonLoading(save, false);
            updateIntegrationActions();
        }
    }
}

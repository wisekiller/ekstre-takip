import { apiRequest } from "../api.js?v=20261225-10";
import { setButtonLoading, showSettingsToast } from "./feedback.js?v=20261225-10";

export function initializeAccountSettings() {
    const integrationForm = document.getElementById("personalIntegrationsForm");
    const userForm = document.getElementById("managedUserForm");
    const userList = document.getElementById("managedUsersList");
    const userActionsTemplate = document.getElementById("managedUserActionsTemplate");
    const userActionsModal = document.getElementById("managedUserActionsModal");
    const userActionsPanelTemplate = document.getElementById("managedUserActionsPanelTemplate");
    const getData = (url) => apiRequest(url, { method: "GET" });
    const postData = (url, data) =>
        apiRequest(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
        });
    const showError = (error) => showSettingsToast(error.message, "danger");

    const save = document.getElementById("saveIntegrations");
    const gmailAddress = document.getElementById("integration-email_user");
    const gmailError = document.getElementById("gmailAddressError");
    const telegramSwitch = document.getElementById("telegramEnabled");
    const telegramEditor = document.getElementById("telegramEditor");
    const chatId = document.getElementById("integration-telegram_chat_id");
    const botKey = document.getElementById("integration-telegram_bot_token");
    const mailFolder = document.getElementById("integration-mail_folder");
    const configuredSecrets = new Set();
    const revealedSecrets = new Map();
    const clearedSecrets = new Set();
    let saved = null;
    let saving = false;
    let revealVersion = 0;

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
        values.telegram_enabled = telegramSwitch.checked;
        if (!values.telegram_enabled) {
            values.telegram_chat_id = saved?.telegram_chat_id ?? chatId.value;
            delete secrets.telegram_bot_token;
        }
        return { values, secrets };
    }

    function updateIntegrationActions() {
        if (!saved) {
            save.disabled = true;
            return;
        }
        const enabled = telegramSwitch.checked;
        telegramEditor.hidden = !enabled;
        chatId.required = enabled;
        botKey.required = enabled && (!configuredSecrets.has(botKey.name) || clearedSecrets.has(botKey.name));
        const incomplete =
            enabled && (!chatId.value.trim() || ((botKey.required || botKey.value) && !botKey.value.trim()));
        mailFolder?.setCustomValidity(mailFolder.value.trim() ? "" : "Mail klasörünü boş bırakmayın.");
        const { values, secrets } = readSettings();
        const dirty = JSON.stringify(values) !== JSON.stringify(saved) || Object.keys(secrets).length > 0;
        save.disabled = saving || incomplete || !dirty;
    }

    function renderIntegrations(data) {
        hideSecrets();
        configuredSecrets.clear();
        clearedSecrets.clear();
        if (data.values.app_name) {
            document.title = data.values.app_name;
            const header = document.querySelector(".brand-title");
            if (header) header.textContent = data.values.app_name;
        }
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
        telegramSwitch.checked = data.values.telegram_enabled ?? data.telegram_configured;
        saved = null;
        saved = readSettings().values;
        validateGmailAddress();
        updateIntegrationActions();
    }

    function openUserActions(user, features, trigger, syncRow) {
        const panel = userActionsPanelTemplate.content.firstElementChild.cloneNode(true);
        const admin = panel.querySelector("#managedUserAdmin");
        const list = panel.querySelector("[data-permission-list]");
        const inputs = features.map((feature) => {
            const label = document.createElement("label");
            label.className = "form-check field-choice";
            const copy = document.createElement("span");
            copy.className = "settings-entry-copy";
            const title = document.createElement("strong");
            title.id = `managed-feature-${feature.key}-label`;
            title.textContent = feature.label;
            const description = document.createElement("small");
            description.id = `managed-feature-${feature.key}-description`;
            description.textContent = feature.description;
            copy.append(title, description);
            const input = document.createElement("input");
            input.className = "form-check-input";
            input.type = "checkbox";
            input.value = feature.key;
            input.setAttribute("aria-labelledby", title.id);
            input.setAttribute("aria-describedby", description.id);
            label.append(input, copy);
            list.append(label);
            return input;
        });
        const saveUser = panel.querySelector("[data-save-user]");
        const syncChoices = () => {
            admin.checked = user.role === "admin";
            inputs.forEach((input) => {
                input.checked = !user.disabled_features.includes(input.value);
            });
        };
        const changedChoices = () => {
            const changes = {};
            const role = admin.checked ? "admin" : "user";
            if (role !== user.role) changes.role = role;
            const wasEnabled = (input) => !user.disabled_features.includes(input.value);
            if (inputs.some((input) => input.checked !== wasEnabled(input))) {
                changes.disabled_features = inputs
                    .filter((input) => !input.checked)
                    .map((input) => input.value);
            }
            return changes;
        };
        const updateSave = () => {
            saveUser.disabled = !Object.keys(changedChoices()).length;
        };
        const waitForSave = (event) => event.preventDefault();
        panel.addEventListener("change", updateSave);
        saveUser.addEventListener("click", async () => {
            if (saveUser.disabled) return;
            const changes = changedChoices();
            panel.disabled = true;
            userActionsModal.addEventListener("hide.bs.modal", waitForSave);
            setButtonLoading(saveUser, true, "Kaydediliyor...");
            try {
                Object.assign(user, await postData(`/settings/users/${user.id}/permissions`, changes));
                syncChoices();
                syncRow();
                showSettingsToast("Kullanıcı ayarları kaydedildi.");
            } catch (error) {
                showError(error);
            } finally {
                userActionsModal.removeEventListener("hide.bs.modal", waitForSave);
                panel.disabled = false;
                setButtonLoading(saveUser, false);
                updateSave();
                (saveUser.disabled ? admin : saveUser).focus();
            }
        });
        syncChoices();
        document.getElementById("managedUserActionsName").textContent = user.username;
        document.getElementById("managedUserActionsBody").replaceChildren(panel);
        bootstrap.Modal.getOrCreateInstance(userActionsModal, { focus: false }).show(trigger);
    }

    const addUser = document.getElementById("addManagedUser");
    const overview = document.getElementById("managedOverview");
    const search = document.getElementById("managedSearch");
    const rowTemplate = document.getElementById("managedRowTemplate");
    const rows = new Map();

    function toggleUserForm(open) {
        if (!userForm) return;
        addUser.setAttribute("aria-expanded", String(open));
        addUser.querySelector("i").className = open ? "bi bi-x-lg" : "bi bi-person-plus";
        addUser.lastChild.textContent = open ? " Vazgeç" : " Kullanıcı ekle";
        userForm.hidden = !open;
        overview.hidden = open;
        if (open) userForm.elements.username.focus();
        else userForm.reset();
    }

    function filterUsers() {
        const query = search.value.trim().toLowerCase();
        let total = 0;
        let active = 0;
        for (const [user, row] of rows) {
            row.hidden = !user.username.toLowerCase().includes(query);
            if (row.hidden) continue;
            total++;
            if (user.active) active++;
        }
        document.getElementById("managedUsersEmpty").hidden = total > 0;
        document.getElementById("managedUsersCount").textContent =
            `${total} kullanıcı · ${active} aktif · ${total - active} pasif`;
    }

    if (userForm) {
        search.addEventListener("input", filterUsers);
        addUser.addEventListener("click", () => toggleUserForm(userForm.hidden));
        document.querySelectorAll('[data-settings-tab]:not([data-settings-tab="users"])')
            .forEach((tab) => tab.addEventListener("click", () => toggleUserForm(false)));
    }

    async function loadUsers() {
        const { items, features } = await getData("/settings/users");
        userList.querySelectorAll('[data-bs-toggle="dropdown"]').forEach((button) =>
            bootstrap.Dropdown.getInstance(button)?.dispose(),
        );
        rows.clear();
        userList.replaceChildren();
        for (const user of items) {
            const row = rowTemplate.content.firstElementChild.cloneNode(true);
            rows.set(user, row);
            const label = row.querySelector("strong");
            label.textContent = user.username;
            if (user.username === userList.dataset.currentUser) {
                const self = document.createElement("span");
                self.className = "managed-self";
                self.textContent = "Siz";
                label.append(self);
            }
            const status = row.querySelector(".managed-user-status");
            const menu = user.protected
                ? null
                : userActionsTemplate.content.firstElementChild.cloneNode(true);
            const statusAction = menu?.querySelector("[data-user-status]");
            const syncRow = () => {
                const admin = user.role === "admin";
                row.querySelector(".settings-option-icon i").className = admin ? "bi bi-person-gear" : "bi bi-person";
                row.querySelector(".managed-role").textContent = admin ? "Yönetici" : "Kullanıcı";
                status.className = `managed-user-status ${user.active ? "is-active" : "is-inactive"}`;
                status.textContent = user.active ? "Aktif" : "Pasif";
                if (statusAction) {
                    statusAction.textContent = user.active ? "Pasife al" : "Aktif et";
                    statusAction.classList.toggle("text-danger", user.active);
                }
            };
            syncRow();
            const refresh = () => {
                syncRow();
                filterUsers();
            };
            if (menu) {
                const trigger = menu.querySelector('[data-bs-toggle="dropdown"]');
                const operations = menu.querySelector("[data-user-operations]");
                trigger.setAttribute("aria-label", `${user.username} için kullanıcı işlemleri`);
                menu.querySelector("[data-user-delete]").addEventListener("click", () => {
                    bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
                    requestApproval(user, trigger);
                });
                operations.addEventListener("click", () => {
                    bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
                    openUserActions(user, features, trigger, refresh);
                });
                statusAction.addEventListener("click", async () => {
                    bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
                    trigger.disabled = true;
                    try {
                        Object.assign(
                            user,
                            await postData(`/settings/users/${user.id}/status`, { active: !user.active }),
                        );
                        refresh();
                        showSettingsToast(
                            user.active ? "Kullanıcı aktif edildi." : "Kullanıcı pasife alındı.",
                        );
                    } catch (error) {
                        showError(error);
                    } finally {
                        trigger.disabled = false;
                        if (trigger.isConnected) (row.hidden ? search : trigger).focus();
                    }
                });
                row.querySelector(".managed-lock").replaceWith(menu);
            }
            userList.append(row);
        }
        filterUsers();
    }

    document.querySelector('[data-settings-tab="integrations"]')?.addEventListener("click", () => {
        if (saving) return;
        saved = null;
        save.disabled = true;
        getData("/settings/integrations").then(renderIntegrations).catch(showError);
    });
    document.querySelector('[data-settings-tab="users"]')?.addEventListener("click", () => {
        loadUsers().catch(showError);
    });
    gmailAddress?.addEventListener("input", () => validateGmailAddress(true));
    telegramSwitch?.addEventListener("change", () => {
        if (!telegramSwitch.checked) hideSecrets();
    });
    integrationForm?.addEventListener("input", updateIntegrationActions);
    integrationForm?.addEventListener("change", updateIntegrationActions);
    for (const button of secretButtons) {
        const name = button.dataset.integrationSecret;
        const field = integrationForm.elements.namedItem(name);
        field.addEventListener("input", () => {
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
            if (!field.value && configuredSecrets.has(name) && !clearedSecrets.has(name)) {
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
        toggleUserForm(false);
        if (save) updateIntegrationActions();
    });
    document
        .querySelectorAll('[data-settings-tab]:not([data-settings-tab="integrations"])')
        .forEach((tab) => {
            tab.addEventListener("click", hideSecrets);
        });
    integrationForm?.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (save.disabled || !integrationForm.reportValidity()) return;
        const { values, secrets } = readSettings();
        const changes = Object.fromEntries(
            Object.entries(values).filter(
                ([key, value]) => JSON.stringify(value) !== JSON.stringify(saved[key]),
            ),
        );
        saving = true;
        setButtonLoading(save, true, "Kaydediliyor...");
        try {
            const data = await postData("/settings/integrations", { ...changes, ...secrets });
            renderIntegrations(data);
            document.dispatchEvent(new CustomEvent("integrations:updated", { detail: data }));
            showSettingsToast("Entegrasyon ayarları kaydedildi.");
        } catch (error) {
            showError(error);
        } finally {
            saving = false;
            setButtonLoading(save, false);
            updateIntegrationActions();
        }
    });
    if (!userForm) return;
    const approval = document.getElementById("userApproval");
    const modal = bootstrap.Modal.getOrCreateInstance(approval);
    const confirm = document.getElementById("confirmUserAction");
    const cancel = approval.querySelector("[data-bs-dismiss]");
    let pendingDelete = null;
    let returnFocus;

    function requestApproval(user, trigger) {
        pendingDelete = user;
        returnFocus = trigger;
        document.getElementById("userApprovalTitle").textContent = user
            ? "Kullanıcı kalıcı olarak silinsin mi?"
            : "Kullanıcı oluşturmak istiyor musunuz?";
        document.getElementById("userApprovalHelp").textContent = user
            ? `“${user.username}” hesabı, entegrasyon ayarları, tüm PDF dosyaları, banka logoları ve ekstre veritabanı kalıcı olarak silinecek. Tüm oturumları kapatılacak. Bu işlem geri alınamaz.`
            : `“${userForm.elements.username.value}” adıyla standart bir kullanıcı oluşturulacak.`;
        confirm.className = user ? "btn btn-modal-danger" : "btn btn-modal-submit";
        confirm.textContent = user ? "Kalıcı olarak sil" : "Kullanıcı oluştur";
        modal.show(trigger);
    }

    userForm.addEventListener("submit", (event) => {
        if (event.defaultPrevented) return;
        event.preventDefault();
        requestApproval(null, event.submitter);
    });
    approval.addEventListener("shown.bs.modal", () => cancel.focus());
    approval.addEventListener("hide.bs.modal", (event) => {
        if (confirm.disabled) event.preventDefault();
    });
    approval.addEventListener("hidden.bs.modal", () => {
        returnFocus?.focus({ preventScroll: true });
        pendingDelete = null;
    });
    confirm.addEventListener("click", async () => {
        if (confirm.disabled || !approval.classList.contains("show")) return;
        cancel.disabled = true;
        setButtonLoading(confirm, true, pendingDelete ? "Siliniyor..." : "Oluşturuluyor...");
        try {
            if (pendingDelete) {
                await apiRequest(`/settings/users/${pendingDelete.id}`, { method: "DELETE" });
                returnFocus = search;
                showSettingsToast("Kullanıcı silindi.");
            } else {
                await postData("/settings/users", Object.fromEntries(new FormData(userForm)));
                toggleUserForm(false);
                search.value = "";
                returnFocus = addUser;
                showSettingsToast("Kullanıcı oluşturuldu.");
            }
            await loadUsers();
        } catch (error) {
            showError(error);
            if (pendingDelete) {
                returnFocus = search;
                await loadUsers().catch(showError);
            }
        } finally {
            cancel.disabled = false;
            setButtonLoading(confirm, false);
            modal.hide();
        }
    });
}

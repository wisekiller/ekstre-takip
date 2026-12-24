import { initializeBankPicker, disposeBankPickers } from './bank_picker.js?v=4';
import { apiRequest } from '../api.js';
import { setButtonLoading, showSettingsToast } from './feedback.js';

export function initializeAccountSettings(){
    const integrationForm = document.getElementById('personalIntegrationsForm');
    const userForm = document.getElementById('managedUserForm');
    const userList = document.getElementById('managedUsersList');
    const userActionsTemplate = document.getElementById('managedUserActionsTemplate');
    const userActionsModal = document.getElementById('managedUserActionsModal');
    const userActionsPanelTemplate = document.getElementById('managedUserActionsPanelTemplate');
    const getData = (url) => apiRequest(url, {method:'GET'});
    const postData = (url, data) => apiRequest(url, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data),
    });
    const showError = error => showSettingsToast(error.message, 'danger');

    const save = document.getElementById('saveIntegrations');
    const ownerSwitch = document.getElementById('cardOwnersEnabled');
    const ownerEditor = document.getElementById('cardOwnerEditor');
    const ownerRows = document.getElementById('cardOwnerRows');
    const ownerTemplate = document.getElementById('cardOwnerRowTemplate');
    const ownerError = document.getElementById('cardOwnerError');
    const gmailAddress = document.getElementById('integration-email_user');
    const gmailError = document.getElementById('gmailAddressError');
    const telegramSwitch = document.getElementById('telegramEnabled');
    const telegramEditor = document.getElementById('telegramEditor');
    const chatId = document.getElementById('integration-telegram_chat_id');
    const botKey = document.getElementById('integration-telegram_bot_token');
    const mailFolder = document.getElementById('integration-mail_folder');
    const configuredSecrets = new Set();
    const revealedSecrets = new Map();
    const clearedSecrets = new Set();
    let saved = null;
    let saving = false;
    let revealVersion = 0;

    function validateGmailAddress(complete = false){
        if(!gmailAddress) return;
        let value = gmailAddress.value.trim();
        if(complete && value && !value.includes('@')){
            const caret = gmailAddress.selectionStart;
            value += '@gmail.com';
            gmailAddress.value = value;
            if(caret !== null) gmailAddress.setSelectionRange(caret, caret);
        }
        const error = value && !/^[a-z0-9][a-z0-9._+-]*@gmail\.com$/i.test(value) ?
            'Mail taraması için @gmail.com ile biten bir adres girin.' : '';
        gmailAddress.setCustomValidity(error);
        gmailAddress.setAttribute('aria-invalid', String(Boolean(error)));
        gmailError.textContent = error;
        gmailError.hidden = !error;
    }

    let ownerRowId = 0;
    function appendOwner(card = '', name = '', committed = false){
        const row = ownerTemplate.content.firstElementChild.cloneNode(true);
        const parts = card.split(':');
        initializeBankPicker(row, {
            id: 'owner-bank-' + (++ownerRowId),
            selection: parts.length > 1 ? parts[0] : '',
        });
        row.querySelector('[data-card-last4]').value = parts.at(-1);
        row.querySelector('[data-card-owner]').value = name;
        if(committed) markOwnerAdded(row);
        ownerRows.append(row);
        return row;
    }

    function markOwnerAdded(row){
        row.dataset.ownerAdded = 'true';
        row.querySelector('[data-add-card]').hidden = true;
    }

    function ownerValues(row){
        return [
            [row.querySelector('[data-owner-bank]').value, row.querySelector('[data-card-last4]').value.trim()].join(':'),
            row.querySelector('[data-card-owner]').value.trim(),
        ];
    }

    function validOwner(card, name){
        return /^[^:]+:\d{4}$/.test(card) && Boolean(name);
    }

    function setSecretVisibility(button, field, visible){
        field.type = visible ? 'text' : 'password';
        button.setAttribute('aria-pressed', String(visible));
        button.title = visible ? 'Gizle' : 'Göster';
        const label = field.labels[0]?.textContent || 'Değer';
        button.setAttribute('aria-label', `${label} ${button.title.toLocaleLowerCase('tr-TR')}`);
        button.querySelector('i').className = visible ? 'bi bi-eye' : 'bi bi-eye-slash';
    }

    const secretButtons = [...(integrationForm?.querySelectorAll('[data-integration-secret]') || [])];

    function hideSecrets(){
        revealVersion += 1;
        for(const button of secretButtons){
            const name = button.dataset.integrationSecret;
            const field = integrationForm.elements.namedItem(name);
            if(revealedSecrets.get(name) === field.value) field.value = '';
            setSecretVisibility(button, field, false);
        }
        revealedSecrets.clear();
    }

    function readSettings(){
        const values = Object.fromEntries(new FormData(integrationForm));
        const secrets = Object.fromEntries(secretButtons
            .map(button => button.dataset.integrationSecret)
            .filter(name => clearedSecrets.has(name) || (values[name] && values[name] !== revealedSecrets.get(name)))
            .map(name => [name, values[name]]));
        for(const button of secretButtons) delete values[button.dataset.integrationSecret];
        values.telegram_enabled = telegramSwitch.checked;
        if(!values.telegram_enabled){
            values.telegram_chat_id = saved?.telegram_chat_id ?? chatId.value;
            delete secrets.telegram_bot_token;
        }
        const owners = {};
        let error = '';
        for(const row of ownerRows.querySelectorAll('[data-owner-added]')){
            const [card, name] = ownerValues(row);
            if(!validOwner(card, name)){
                error = 'Banka seçin, dört rakam ve bir ad girin.';
                break;
            }
            if(Object.hasOwn(owners, card)){
                error = 'Aynı bankada aynı son dört hane birden fazla satırda kullanılamaz.';
                break;
            }
            owners[card] = name;
        }
        values.card_owners_enabled = ownerSwitch.checked && Object.keys(owners).length > 0;
        values.card_owners = ownerSwitch.checked ? owners : saved?.card_owners || {};
        return {values, secrets, error:ownerSwitch.checked ? error : ''};
    }

    function updateIntegrationActions(){
        if(!saved){save.disabled = true;return;}
        const enabled = telegramSwitch.checked;
        telegramEditor.hidden = !enabled;
        chatId.required = enabled;
        botKey.required = enabled && (!configuredSecrets.has(botKey.name) || clearedSecrets.has(botKey.name));
        const incomplete = enabled && (!chatId.value.trim() ||
            ((botKey.required || botKey.value) && !botKey.value.trim()));
        mailFolder.setCustomValidity(mailFolder.value.trim() ? '' : 'Mail klasörünü boş bırakmayın.');
        const {values, secrets, error} = readSettings();
        ownerEditor.hidden = !ownerSwitch.checked;
        ownerError.textContent = error;
        ownerError.hidden = !error;
        for(const row of ownerRows.children){
            const [card, name] = ownerValues(row);
            const added = row.hasAttribute('data-owner-added');
            row.querySelector('[data-add-card]').disabled = added || Boolean(error) ||
                !validOwner(card, name) || Object.hasOwn(values.card_owners, card);
            row.querySelector('[data-remove-card]').disabled = !added && !card && !name;
        }
        const dirty = JSON.stringify(values) !== JSON.stringify(saved) || Object.keys(secrets).length > 0;
        save.disabled = saving || Boolean(error) || incomplete || !dirty;
    }

    function renderIntegrations(data){
        hideSecrets();
        configuredSecrets.clear();
        clearedSecrets.clear();
        if(data.values.app_name){
            document.title = data.values.app_name;
            const header = document.querySelector(".brand-title");
            if(header) header.textContent = data.values.app_name;
        }
        for(const [name, value] of Object.entries(data.values)){
            const field = integrationForm.elements.namedItem(name);
            if(field) field.value = value;
        }
        for(const [name, configured] of Object.entries(data.configured)){
            const field = integrationForm.elements.namedItem(name);
            if(configured) configuredSecrets.add(name);
            field.value = '';
            field.placeholder = configured ? 'Kayıtlı' : 'Tanımlı değil';
        }
        // Eski hesaplarda kayıtlı banka adları ve kalıcı anahtarlar korunur.
        const bankList = ownerTemplate.content.querySelector(".dropdown-menu");
        bankList.querySelectorAll("[data-other-bank]").forEach(item => item.remove());
        for(const [key, name] of Object.entries(data.other_banks || {})){
            const item = document.createElement("li");
            item.dataset.otherBank = "";
            const option = document.createElement("button");
            option.type = "button";
            option.className = "dropdown-item";
            option.dataset.bank = key;
            const icon = document.createElement("i");
            icon.className = "bi bi-bank2";
            icon.setAttribute("aria-hidden","true");
            option.append(icon, name);
            item.append(option);
            bankList.append(item);
        }
        telegramSwitch.checked = data.values.telegram_enabled ?? data.telegram_configured;
        saved = null;
        ownerSwitch.checked = data.values.card_owners_enabled;
        disposeBankPickers(ownerRows);
        ownerRows.replaceChildren();
        for(const [card, name] of Object.entries(data.values.card_owners || {})) appendOwner(card, name, true);
        appendOwner();
        saved = readSettings().values;
        saved.card_owners = data.values.card_owners || {};
        validateGmailAddress();
        updateIntegrationActions();
    }

    function refreshPanel(data){
        const owners = data.values.card_owners_enabled ? data.values.card_owners : {};
        for(const label of document.querySelectorAll('[data-card-owner-for]')){
            const owner = owners[label.dataset.cardOwnerFor] || '';
            label.textContent = owner;
            label.hidden = !owner;
        }
        document.dispatchEvent(new CustomEvent('integrations:updated', {detail: data}));
    }

    function openUserActions(user, features, trigger, syncRow){
        const panel = userActionsPanelTemplate.content.firstElementChild.cloneNode(true);
        const admin = panel.querySelector('#managedUserAdmin');
        const list = panel.querySelector('[data-permission-list]');
        const inputs = features.map(feature => {
            const label = document.createElement('label');
            label.className = 'form-check field-choice';
            const copy = document.createElement('span');
            copy.className = 'settings-entry-copy';
            const title = document.createElement('strong');
            title.id = `managed-feature-${feature.key}-label`;
            title.textContent = feature.label;
            const description = document.createElement('small');
            description.id = `managed-feature-${feature.key}-description`;
            description.textContent = feature.description;
            copy.append(title, description);
            const input = document.createElement('input');
            input.className = 'form-check-input';
            input.type = 'checkbox';
            input.value = feature.key;
            input.setAttribute('aria-labelledby', title.id);
            input.setAttribute('aria-describedby', description.id);
            label.append(input, copy);
            list.append(label);
            return input;
        });
        const saveUser = panel.querySelector('[data-save-user]');
        const syncChoices = () => {
            admin.checked = user.role === 'admin';
            inputs.forEach(input => {input.checked = !user.disabled_features.includes(input.value);});
        };
        const changedChoices = () => {
            const changes = {};
            const role = admin.checked ? 'admin' : 'user';
            if(role !== user.role) changes.role = role;
            const wasEnabled = input => !user.disabled_features.includes(input.value);
            if(inputs.some(input => input.checked !== wasEnabled(input))){
                changes.disabled_features = inputs.filter(input => !input.checked).map(input => input.value);
            }
            return changes;
        };
        const updateSave = () => {saveUser.disabled = !Object.keys(changedChoices()).length;};
        const waitForSave = event => event.preventDefault();
        panel.addEventListener('change', updateSave);
        saveUser.addEventListener('click', async () => {
            if(saveUser.disabled) return;
            const changes = changedChoices();
            panel.disabled = true;
            userActionsModal.addEventListener('hide.bs.modal', waitForSave);
            setButtonLoading(saveUser, true, 'Kaydediliyor...');
            try {
                Object.assign(user, await postData(`/settings/users/${user.id}/permissions`, changes));
                syncChoices();
                syncRow();
                showSettingsToast('Kullanıcı ayarları kaydedildi.');
            } catch(error) {
                showError(error);
            } finally {
                userActionsModal.removeEventListener('hide.bs.modal', waitForSave);
                panel.disabled = false;
                setButtonLoading(saveUser, false);
                updateSave();
                (saveUser.disabled ? admin : saveUser).focus();
            }
        });
        syncChoices();
        document.getElementById('managedUserActionsName').textContent = user.username;
        document.getElementById('managedUserActionsBody').replaceChildren(panel);
        bootstrap.Modal.getOrCreateInstance(userActionsModal, {focus:false}).show(trigger);
    }

    async function loadUsers(){
        const {items, features} = await getData('/settings/users');
        userList.replaceChildren();
        document.getElementById('managedUsersCount').textContent = `${items.length} hesap`;
        for(const user of items){
            const row = document.createElement('div');
            row.className = 'managed-user-row';
            const icon = document.createElement('span');
            icon.className = 'settings-option-icon';
            icon.innerHTML = '<i class="bi bi-person" aria-hidden="true"></i>';
            const identity = document.createElement('div');
            identity.className = 'settings-option-copy';
            const label = document.createElement('strong');
            label.textContent = user.username;
            const roleText = document.createElement('small');
            identity.append(label, roleText);
            const status = document.createElement('span');
            const menu = user.protected ? null : userActionsTemplate.content.firstElementChild.cloneNode(true);
            const statusAction = menu?.querySelector('[data-user-status]');
            const syncRow = () => {
                roleText.textContent = user.role === 'admin' ? 'Yönetici' : 'Kullanıcı';
                status.className = `managed-user-status ${user.active ? 'is-active' : 'is-inactive'}`;
                status.textContent = user.active ? 'Aktif' : 'Pasif';
                if(statusAction){
                    statusAction.textContent = user.active ? 'Pasife al' : 'Aktif et';
                    statusAction.classList.toggle('text-danger', user.active);
                }
            };
            syncRow();
            row.append(icon, identity, status);
            if(menu){
                const trigger = menu.querySelector('[data-bs-toggle="dropdown"]');
                const operations = menu.querySelector('[data-user-operations]');
                trigger.setAttribute('aria-label', `${user.username} için kullanıcı işlemleri`);
                operations.addEventListener('click', () => {
                    bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
                    openUserActions(user, features, trigger, syncRow);
                });
                statusAction.addEventListener('click', async () => {
                    bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
                    trigger.disabled = true;
                    try {
                        Object.assign(user, await postData(`/settings/users/${user.id}/status`, {active:!user.active}));
                        syncRow();
                        showSettingsToast(user.active ? 'Kullanıcı aktif edildi.' : 'Kullanıcı pasife alındı.');
                    } catch(error) {
                        showError(error);
                    } finally {
                        trigger.disabled = false;
                        if(trigger.isConnected)trigger.focus();
                    }
                });
                row.append(menu);
            }
            userList.append(row);
        }
    }

    document.querySelector('[data-settings-tab="integrations"]')?.addEventListener('click', () => {
        getData('/settings/integrations').then(renderIntegrations).catch(showError);
    });
    document.querySelector('[data-settings-tab="users"]')?.addEventListener('click', () => {
        loadUsers().catch(showError);
    });
    gmailAddress?.addEventListener('input', () => validateGmailAddress(true));
    telegramSwitch?.addEventListener('change', () => {
        if(!telegramSwitch.checked) hideSecrets();
    });
    integrationForm?.addEventListener('input', updateIntegrationActions);
    integrationForm?.addEventListener('change', updateIntegrationActions);
    ownerRows?.addEventListener('click', event => {
        const row = event.target.closest('.card-owner-row');
        if(!row) return;
        if(event.target.closest('[data-add-card]')){
            const button = row.querySelector('[data-add-card]');
            if(button.disabled) return;
            markOwnerAdded(row);
            appendOwner().querySelector('.review-bank-toggle').focus();
        } else if(event.target.closest('[data-remove-card]')){
            const added = row.hasAttribute('data-owner-added');
            disposeBankPickers(row);
            row.remove();
            if(!added) appendOwner();
        }
        updateIntegrationActions();
    });
    for(const button of secretButtons){
        const name = button.dataset.integrationSecret;
        const field = integrationForm.elements.namedItem(name);
        field.addEventListener('input', () => {
            if(!field.value && revealedSecrets.has(name)) clearedSecrets.add(name);
            if(field.value) clearedSecrets.delete(name);
        });
        button.addEventListener('click', async () => {
            if(field.type === 'text'){
                if(revealedSecrets.get(name) === field.value) field.value = '';
                revealedSecrets.delete(name);
                setSecretVisibility(button, field, false);
                updateIntegrationActions();
                return;
            }
            if(!field.value && configuredSecrets.has(name) && !clearedSecrets.has(name)){
                const version = revealVersion;
                button.disabled = true;
                try {
                    const {value} = await postData(`/settings/integrations/secret/${name}`, {});
                    if(version !== revealVersion || field.value) return;
                    revealedSecrets.set(name, value);
                    field.value = value;
                } catch(error){showError(error);return;}
                finally{button.disabled = false;}
            }
            setSecretVisibility(button, field, true);
        });
    }
    document.getElementById('settingsModal')?.addEventListener('hidden.bs.modal', () => {
        hideSecrets();
        if(save) updateIntegrationActions();
    });
    document.querySelectorAll('[data-settings-tab]:not([data-settings-tab="integrations"])').forEach(tab => {
        tab.addEventListener('click', hideSecrets);
    });
    integrationForm?.addEventListener('submit', async event => {
        event.preventDefault();
        if(save.disabled || !integrationForm.reportValidity()) return;
        const {values, secrets} = readSettings();
        const changes = Object.fromEntries(Object.entries(values)
            .filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(saved[key])));
        saving = true;
        setButtonLoading(save, true, 'Kaydediliyor...');
        try {
            const data = await postData('/settings/integrations', {...changes, ...secrets});
            renderIntegrations(data);
            refreshPanel(data);
            showSettingsToast('Entegrasyon ayarları kaydedildi.');
        } catch(error){showError(error);}
        finally{
            saving = false;
            setButtonLoading(save, false);
            updateIntegrationActions();
        }
    });
    userForm?.addEventListener('submit', async event => {
        event.preventDefault();
        setButtonLoading(event.submitter, true, 'Kaydediliyor...');
        try {
            await postData('/settings/users', Object.fromEntries(new FormData(userForm)));
            userForm.reset();
            await loadUsers();
            showSettingsToast('Kullanıcı oluşturuldu.');
        } catch(error){showError(error);}
        finally{setButtonLoading(event.submitter, false);}
    });
}

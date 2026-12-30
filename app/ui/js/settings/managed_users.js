import { icon } from "../shared/panel_controls.js";
import { accountTransition } from "./password.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, showSettingsToast } from "../shared/feedback.js";

export function initializeManagedUsers({ getData, postData, showError }) {
    const userForm = document.getElementById("managedUserForm");
    if (!userForm) return;
    const userList = document.getElementById("managedUsersList");
    const userActionsTemplate = document.getElementById("managedUserActionsTemplate");
    const userActionsModal = document.getElementById("managedUserActionsModal");

    function openUserActions(user, features, trigger, syncRow) {
        const dialog = bootstrap.Modal.getOrCreateInstance(userActionsModal, { focus: false });
        const panel = userActionsModal.querySelector(".managed-user-controls");
        const actions = userActionsModal.querySelector("[data-actions]");
        const prompt = userActionsModal.querySelector("[data-confirmation]");
        const back = prompt.querySelector("[data-back]");
        const proceed = prompt.querySelector("[data-proceed]");
        const saveUser = actions.querySelector("[data-save-user]");
        const regular = panel.querySelector("#managedUserRegular");
        const admin = panel.querySelector("#managedUserAdmin");
        const list = panel.querySelector("[data-permission-list]");
        list.replaceChildren();
        const inputs = features.map((feature) => {
            const label = document.createElement("label");
            label.className = "form-switch managed-permission";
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
            input.setAttribute("role", "switch");
            input.value = feature.key;
            input.setAttribute("aria-labelledby", title.id);
            input.setAttribute("aria-describedby", description.id);
            label.append(copy, input);
            list.append(label);
            return input;
        });
        const syncChoices = () => {
            admin.checked = user.role === "admin";
            regular.checked = !admin.checked;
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
        function showPrompt(action) {
            const promote = action === "promote";
            panel.disabled = actions.hidden = true;
            prompt.hidden = false;
            prompt.querySelector("p").textContent = promote
                ? `“${user.username}” kullanıcısına yönetici yetkisi vermek istiyor musunuz?`
                : "Kaydedilmemiş değişiklikler var. Kaydetmeden çıkmak istiyor musunuz?";
            proceed.className = promote ? "btn btn-modal-submit" : "btn btn-modal-danger";
            proceed.textContent = promote ? "Yönetici yap" : "Kaydetmeden çık";
            proceed.onclick = () => {
                closePrompt();
                if (promote) saveChanges();
                else {
                    syncChoices();
                    updateSave();
                    dialog.hide();
                }
            };
            back.focus();
        }
        function closePrompt() {
            prompt.hidden = true;
            panel.disabled = actions.hidden = false;
            saveUser.focus();
        }
        function guardClose(event) {
            if (!panel.disabled && saveUser.disabled) return;
            event.preventDefault();
            if (!prompt.hidden) closePrompt();
            else if (!panel.disabled) showPrompt("discard");
        }
        async function saveChanges() {
            const changes = changedChoices();
            panel.disabled = true;
            setButtonLoading(saveUser, true, "Kaydediliyor...");
            try {
                Object.assign(user, await postData(`/settings/users/${user.id}/permissions`, changes));
                syncChoices();
                syncRow();
                showSettingsToast("Kullanıcı ayarları kaydedildi.");
            } catch (error) {
                showError(error);
            } finally {
                panel.disabled = false;
                setButtonLoading(saveUser, false);
                updateSave();
                (saveUser.disabled ? panel.querySelector("input:checked") : saveUser).focus();
            }
        }

        panel.onchange = updateSave;
        back.onclick = closePrompt;
        saveUser.onclick = () => {
            if (admin.checked && user.role !== "admin") showPrompt("promote");
            else saveChanges();
        };
        userActionsModal.addEventListener("hide.bs.modal", guardClose);
        userActionsModal.addEventListener("hidden.bs.modal", () => {
            userActionsModal.removeEventListener("hide.bs.modal", guardClose);
        }, { once: true });

        syncChoices();
        updateSave();
        document.getElementById("managedUserActionsName").textContent = user.username;
        userActionsModal.querySelector("[data-initials]").textContent =
            user.username.slice(0, 2).toLocaleUpperCase("tr-TR");
        const status = userActionsModal.querySelector("[data-account-status]");
        status.textContent = user.active ? "Aktif" : "Pasif";
        status.classList.toggle("active", user.active);
        userActionsModal.querySelector(".modal-body").scrollTop = 0;
        dialog.show(trigger);
    }

    const addUser = document.getElementById("addManagedUser");
    const overview = document.getElementById("managedOverview");
    const transition = accountTransition(addUser, userForm, overview);
    const rowTemplate = document.getElementById("managedRowTemplate");
    let users = [];

    function toggleUserForm(open, animate = false) {
        addUser.querySelector("i").className = open ? "bi bi-x-lg" : "bi bi-person-plus";
        addUser.lastChild.textContent = open ? " Vazgeç" : " Kullanıcı ekle";
        transition(open, animate);
    }

    function updateCounts() {
        const total = users.length;
        const active = users.filter(user => user.active).length;
        document.getElementById("managedUsersEmpty").hidden = total > 0;
        document.getElementById("managedUsersCount").textContent =
            `${total} kullanıcı · ${active} aktif · ${total - active} pasif`;
    }

    addUser.addEventListener("click", () => toggleUserForm(userForm.hidden, true));
    document.querySelectorAll('[data-settings-tab]:not([data-settings-tab="users"])')
        .forEach((tab) => tab.addEventListener("click", () => toggleUserForm(false)));
    document.getElementById("settingsModal").addEventListener("hidden.bs.modal", () => {
        loadVersion++;
        toggleUserForm(false);
    });

    let loadVersion = 0;
    async function loadUsers() {
        const version = ++loadVersion;
        try {
            const data = await getData("/settings/users");
            if (version === loadVersion) renderUsers(data);
        } catch (error) {
            if (version === loadVersion) showError(error);
        }
    }

    function renderUsers({ items, features }) {
        userList.querySelectorAll('[data-bs-toggle="dropdown"]').forEach((button) =>
            bootstrap.Dropdown.getInstance(button)?.dispose(),
        );
        users = items;
        userList.replaceChildren();
        for (const user of items) {
            userList.append(createUserRow(user, features));
        }
        updateCounts();
    }

    function createUserRow(user, features) {
        const row = rowTemplate.content.firstElementChild.cloneNode(true);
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
            const active = user.active && !user.deletion_pending;
            status.className = "managed-user-status " + (active ? "login-success" : "login-failure");
            status.replaceChildren(
                icon(active ? "check-circle" : "x-circle"),
                user.deletion_pending ? "Silme bekliyor" : active ? "Aktif" : "Pasif",
            );
            if (menu) menu.querySelector("[data-user-reset]").closest("li").hidden = admin || user.deletion_pending;
            if (statusAction) {
                statusAction.textContent = user.active ? "Pasife al" : "Aktif et";
                statusAction.classList.toggle("text-danger", user.active);
            }
        };
        syncRow();
        const refresh = () => {
            if (!row.isConnected) return loadUsers();
            loadVersion++;
            syncRow();
            updateCounts();
        };
        if (menu) {
            bindActions(menu, user, features, refresh);
            row.querySelector(".managed-lock").replaceWith(menu);
        }
        return row;
    }

    const resetElement = document.getElementById("resetUserModal");
    const resetModal = bootstrap.Modal.getOrCreateInstance(resetElement);
    const resetForm = document.getElementById("resetUserForm");
    const resetButton = resetForm.querySelector('[type="submit"]');
    let resetTarget;
    resetElement.addEventListener("shown.bs.modal", () => resetForm.elements.password.focus());
    resetElement.addEventListener("hide.bs.modal", (event) => {
        if (resetButton.disabled) event.preventDefault();
    });
    resetElement.addEventListener("hidden.bs.modal", () => {
        resetForm.reset();
        resetTarget?.trigger.focus();
        resetTarget = null;
    });
    resetForm.addEventListener("submit", async (event) => {
        if (event.defaultPrevented) return;
        event.preventDefault();
        if (!resetTarget || resetButton.disabled) return;
        setButtonLoading(resetButton, true, "Sıfırlanıyor…");
        try {
            await postData(`/settings/users/${resetTarget.id}/password`, Object.fromEntries(new FormData(resetForm)));
        } catch (error) {
            showError(error);
            return;
        } finally {
            setButtonLoading(resetButton, false);
        }
        resetModal.hide();
        showSettingsToast("Kullanıcı şifresi sıfırlandı.");
    });

    function bindActions(menu, user, features, refresh) {
        const statusAction = menu.querySelector("[data-user-status]");
        const trigger = menu.querySelector('[data-bs-toggle="dropdown"]');
        const operations = menu.querySelector("[data-user-operations]");
        const remove = menu.querySelector("[data-user-delete]");
        trigger.setAttribute("aria-label", `${user.username} için kullanıcı işlemleri`);
        menu.querySelector("[data-user-reset]").addEventListener("click", () => {
            if (user.role !== "user" || user.deletion_pending) return;
            bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
            resetTarget = { id: user.id, trigger };
            document.getElementById("resetUsername").textContent = user.username;
            resetModal.show(trigger);
        });
        remove.addEventListener("click", () => {
            bootstrap.Dropdown.getOrCreateInstance(trigger).hide();
            requestApproval(user, trigger);
        });
        if (user.deletion_pending) {
            statusAction.closest("li").hidden = true;
            operations.closest("li").hidden = true;
            menu.querySelector(".dropdown-divider").closest("li").hidden = true;
            remove.textContent = "Silmeyi tekrar dene";
            return;
        }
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
                if (trigger.isConnected) (trigger.closest("[hidden]") ? addUser : trigger).focus();
            }
        });
    }

    document.querySelector('[data-settings-tab="users"]')?.addEventListener("click", () => {
        loadUsers();
    });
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
                returnFocus = addUser;
                showSettingsToast("Kullanıcı silindi.");
            } else {
                await postData("/settings/users", Object.fromEntries(new FormData(userForm)));
                toggleUserForm(false);
                returnFocus = addUser;
                showSettingsToast("Kullanıcı oluşturuldu.");
            }
            await loadUsers();
        } catch (error) {
            showError(error);
            if (pendingDelete) {
                returnFocus = addUser;
                await loadUsers();
            }
        } finally {
            cancel.disabled = false;
            setButtonLoading(confirm, false);
            modal.hide();
        }
    });
}

import {
    SETTINGS_PAGE_SIZE,
    element,
    panelTip,
    disposeTips,
    bindSort,
    bankNameCell,
    rowSelection,
    selectionLimit,
    cachedPageData,
    sortCachedSettingsItems,
    createSettingsPagination,
} from "../shared/panel_controls.js";
import { setButtonLoading, setListMessage, showSettingsToast } from "../shared/feedback.js";
import { apiRequest } from "../api.js";

export function initializeCardMappings(settingsModal, setupTooltips) {
    const openCardBankSettingsBtn = document.getElementById("openCardBankSettingsBtn");
    const cardBankSettingsModalElement = document.getElementById("cardBankSettingsModal");
    const cardBankSettingsModal = cardBankSettingsModalElement
        ? bootstrap.Modal.getOrCreateInstance(cardBankSettingsModalElement, { focus: false })
        : null;

    const cardBankNameList = document.getElementById("cardBankNameList");
    const cardBankPagination = document.getElementById("cardBankPagination");
    const deleteCardBankNamesBtn = document.getElementById("deleteCardBankNamesBtn");
    const settingsDeleteModalElement = document.getElementById("settingsDeleteModal");
    const settingsDeleteModal = settingsDeleteModalElement
        ? bootstrap.Modal.getOrCreateInstance(settingsDeleteModalElement)
        : null;
    const confirmSettingsDeleteBtn = document.getElementById("confirmSettingsDeleteBtn");
    const settingsDeleteSummary = document.getElementById("settingsDeleteSummary");

    const selectedCardMappings = new Set();
    let cardMappingItems = [];
    let defaultOwner = "";
    let ownerSaving = false;
    const cardSort = bindSort("[data-settings-sort]", "settingsSort", () => {
        currentCardPage = 1;
        renderCardBankNames();
    });
    let currentCardPage = 1;
    let cardMappingsLoaded = false;

    const countLabel = element("span", "small text-muted");
    deleteCardBankNamesBtn?.before(countLabel);
    const updateCardDeleteButton = (limitReached) => {
        if (limitReached) showSettingsToast(`En fazla ${selectionLimit} kart seçebilirsiniz.`, "danger");
        countLabel.textContent = selectedCardMappings.size ? `${selectedCardMappings.size} / ${selectionLimit} seçili` : "";
        if (deleteCardBankNamesBtn) deleteCardBankNamesBtn.disabled = selectedCardMappings.size === 0;
    };

    function ownerCell(item) {
        const form = document.getElementById("cardOwnerCell").content.firstElementChild.cloneNode(true);
        const name = form.querySelector(".owner-name");
        const edit = form.querySelector(".owner-edit");
        const input = form.querySelector("input");
        const save = form.querySelector(".save");
        const cancel = form.querySelector(".cancel");
        const label = item.bank_name + " •••• " + item.card_last_4 + " kart sahibi";
        form.addEventListener("click", (event) => event.stopPropagation());
        name.textContent = item.owner || "—";
        if (!item.editable) {
            panelTip(form, "Kart sahibini düzenlemek için doğrulanmış ekstre gerekir.");
            edit.hidden = true;
            return form;
        }
        edit.setAttribute("aria-label", label + " bilgisini düzenle");
        input.setAttribute("aria-label", label);
        input.placeholder = defaultOwner;
        function toggle(open) {
            for (const button of [edit, save, cancel]) bootstrap.Tooltip.getInstance(button)?.hide();
            edit.hidden = name.hidden = open;
            input.hidden = save.hidden = cancel.hidden = !open;
            cardBankPagination.inert = open;
            cardBankSettingsModalElement.querySelector(".settings-mapping-columns").inert = open;
            for (const row of cardBankNameList.querySelectorAll(".settings-mapping-row")) {
                row.inert = open && !row.contains(form);
                const checkbox = row.querySelector(".form-check-input");
                if (checkbox) checkbox.disabled = open || row.classList.contains("protected");
            }
            if (open) {
                deleteCardBankNamesBtn.disabled = true;
                input.value = item.owner;
                input.focus({ preventScroll: true });
                input.select();
            } else {
                updateCardDeleteButton();
                edit.focus({ preventScroll: true });
            }
        }
        edit.addEventListener("click", () => toggle(true));
        cancel.addEventListener("click", () => toggle(false));
        form.addEventListener("keydown", (event) => {
            if (event.key !== "Escape" || input.hidden) return;
            event.stopPropagation();
            if (!ownerSaving) toggle(false);
        });
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (ownerSaving || input.hidden) return;
            const owner = input.value.trim();
            if ((owner || defaultOwner) === item.owner) {
                toggle(false);
                return;
            }
            ownerSaving = input.disabled = cancel.disabled = save.disabled = true;
            try {
                const result = await apiRequest(
                    "/settings/card-bank-names/owner",
                    {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ key: item.key, owner, previous: item.owner }),
                    },
                    "Kart sahibi kaydedilemedi.",
                );
                name.textContent = item.owner = result.owner;
                for (const badge of document.querySelectorAll("[data-card-owner-for]")) {
                    if (badge.dataset.cardOwnerFor !== item.key) continue;
                    badge.textContent = item.owner;
                    badge.hidden = false;
                }
                document.dispatchEvent(new Event("card-owner:updated"));
                toggle(false);
                if (cardSort.key === "owner") {
                    const sorted = sortCachedSettingsItems(
                        cardMappingItems,
                        cardSort.key,
                        cardSort.direction,
                    );
                    const index = sorted.indexOf(item);
                    currentCardPage = Math.floor(index / SETTINGS_PAGE_SIZE) + 1;
                    renderCardBankNames();
                    cardBankNameList.querySelectorAll(".owner-edit")[index % SETTINGS_PAGE_SIZE]?.focus();
                }
                showSettingsToast("Kart sahibi güncellendi.", "success");
            } catch (error) {
                showSettingsToast(error.message, "danger");
            } finally {
                ownerSaving = input.disabled = cancel.disabled = save.disabled = false;
                if (!input.hidden) input.focus();
            }
        });
        return form;
    }
    function renderCardBankNames() {
        if (!cardBankNameList) return;
        disposeTips(cardBankNameList);
        cardBankNameList.replaceChildren();
        if (cardBankPagination) cardBankPagination.replaceChildren();
        const sorted = sortCachedSettingsItems(
            cardMappingItems,
            cardSort.key,
            cardSort.direction,
        );
        const data = cachedPageData(sorted, currentCardPage);
        currentCardPage = data.page;
        if (!data.total) {
            setListMessage(cardBankNameList, "Henüz kayıtlı kart bulunmuyor.");
            return;
        }
        const table = document.createElement("div");
        table.className = "settings-mapping-table";
        data.items.forEach((item) => {
            const row = document.createElement("div");
            row.className = "settings-mapping-row";
            const [checkbox, recordId] =
                item.id === null
                    ? [document.createElement("span"), document.createElement("span")]
                    : rowSelection(
                          row,
                          item.id,
                          selectedCardMappings,
                          updateCardDeleteButton,
                          `${item.bank_name} •••• ${item.card_last_4} eşlemesini seç`,
                      );
            if (item.id === null) {
                row.classList.add("unmapped");
                recordId.className = "settings-record-id";
                recordId.textContent = "—";
                panelTip(recordId, "Banka eşlemesi yok. Kart doğrulanmış ekstrelerden listeleniyor.");
            }
            const bankCell = bankNameCell(item.bank_icon, item.bank_name);
            const card = element("span", "settings-card-number", `•••• ${item.card_last_4}`);
            const status = document.createElement("span");
            status.className = "badge card-tracking-status";
            status.dataset.status = item.status;
            status.textContent = item.status === "active" ? "Açık" : "Kapalı";
            const closedDate = document.createElement("span");
            closedDate.className = "card-tracking-date";
            if (item.closed_date) {
                const label = document.createElement("span");
                label.className = "visually-hidden";
                label.textContent = "Kapanış zamanı: ";
                closedDate.append(label, item.closed_date);
            }
            const tracking = document.createElement("div");
            tracking.className = "card-tracking-details";
            tracking.append(status, closedDate);
            if (item.id !== null && item.delete_blocked) {
                row.classList.add("protected");
                checkbox.disabled = true;
                const lock = document.createElement("span");
                lock.className = "mapping-lock";
                lock.tabIndex = 0;
                lock.setAttribute("role", "img");
                lock.setAttribute("aria-label", item.delete_blocked);
                panelTip(lock, item.delete_blocked);
                lock.append(checkbox);
                row.append(lock);
            } else row.append(checkbox);
            row.append(recordId, bankCell, card, ownerCell(item), tracking);
            table.appendChild(row);
        });
        cardBankNameList.appendChild(table);
        cardBankPagination?.appendChild(
            createSettingsPagination(data, (page) => {
                currentCardPage = page;
                renderCardBankNames();
            }),
        );
        setupTooltips(table);
    }
    async function loadCardBankNames() {
        disposeTips(cardBankNameList);
        setListMessage(cardBankNameList, "Kartlar yükleniyor…", true);
        if (cardBankPagination) cardBankPagination.replaceChildren();
        selectedCardMappings.clear();
        updateCardDeleteButton();
        try {
            const data = await apiRequest(
                "/settings/card-bank-names",
                { method: "GET" },
                "Ayarlar yüklenemedi.",
            );
            defaultOwner = data.default_owner;
            cardMappingItems = data.items || [];
            currentCardPage = 1;
            renderCardBankNames();
            return true;
        } catch (error) {
            setListMessage(cardBankNameList, error.message || "Ayarlar yüklenemedi.", false, "error");
            return false;
        }
    }

    openCardBankSettingsBtn?.addEventListener("click", async () => {
        cardBankSettingsModal?.show();
        if (!cardMappingsLoaded) {
            cardMappingsLoaded = await loadCardBankNames();
        }
    });

    cardBankSettingsModalElement?.addEventListener("hide.bs.modal", (event) => {
        if (ownerSaving) event.preventDefault();
    });
    cardBankSettingsModalElement?.addEventListener("hidden.bs.modal", () => {
        cardBankPagination.inert = false;
        cardBankSettingsModalElement.querySelector(".settings-mapping-columns").inert = false;
        selectedCardMappings.clear();
        cardMappingItems = [];
        currentCardPage = 1;
        cardSort.reset();
        cardMappingsLoaded = false;
        updateCardDeleteButton();
        if (cardBankNameList) setListMessage(cardBankNameList, "Kartlar yükleniyor…");
        if (cardBankPagination) cardBankPagination.replaceChildren();
    });

    deleteCardBankNamesBtn?.addEventListener("click", () => {
        if (selectedCardMappings.size) {
            settingsDeleteSummary.replaceChildren();
            cardMappingItems
                .filter((item) => selectedCardMappings.has(item.id))
                .forEach((item) => {
                    const row = document.createElement("div");
                    row.className = "settings-save-summary-item";
                    const card = document.createElement("strong");
                    card.textContent = `•••• ${item.card_last_4}`;
                    const bank = document.createElement("span");
                    bank.textContent = item.bank_name;
                    row.append(card, bank);
                    settingsDeleteSummary.appendChild(row);
                });
            settingsDeleteModal?.show();
        }
    });
    confirmSettingsDeleteBtn?.addEventListener("click", async () => {
        if (!selectedCardMappings.size) return;
        setButtonLoading(confirmSettingsDeleteBtn, true, "Siliniyor...");
        try {
            const cards = Array.from(selectedCardMappings);
            const data = await apiRequest(
                "/settings/card-bank-names/delete",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ cards }),
                },
                "Kayıtlar silinemedi.",
            );
            settingsDeleteModal?.hide();
            cardMappingsLoaded = await loadCardBankNames();
            showSettingsToast(`${data.deleted || cards.length} kart-banka eşlemesi silindi.`, "success");
        } catch (error) {
            showSettingsToast(error.message || "Kayıtlar silinemedi.", "danger");
            updateCardDeleteButton();
        } finally {
            setButtonLoading(confirmSettingsDeleteBtn, false);
        }
    });

    settingsModal?.addEventListener("hidden.bs.modal", () => {
        selectedCardMappings.clear();
        currentCardPage = 1;
        cardMappingsLoaded = false;
        updateCardDeleteButton();
    });
}

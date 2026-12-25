import { apiRequest } from "../api.js?v=20261225-10";
import { setButtonLoading, showAppFeedback, showSettingsToast } from "./feedback.js?v=20261225-10";

export function initializeTelegramChat() {
    const telegramToggle = document.getElementById("telegramChatToggle");
    const telegramPanel = document.getElementById("telegramChatPanel");
    const telegramClose = document.getElementById("telegramChatClose");
    const telegramMessages = document.getElementById("telegramChatMessages");
    const telegramForm = document.getElementById("telegramChatForm");
    const telegramInput = document.getElementById("telegramChatInput");
    const telegramSend = document.getElementById("telegramChatSend");
    const telegramFile = document.getElementById("telegramChatFile");
    const telegramFileButton = document.getElementById("telegramChatFileButton");
    const telegramDraftKey = "krediEkstreTelegramDraft";
    if (telegramInput) telegramInput.value = sessionStorage.getItem(telegramDraftKey) || "";
    telegramInput?.addEventListener("input", () =>
        sessionStorage.setItem(telegramDraftKey, telegramInput.value),
    );
    const telegramDeleteSelected = document.getElementById("telegramDeleteSelected");
    const telegramSelectedCount = document.getElementById("telegramSelectedCount");
    const telegramSelectionBar = document.getElementById("telegramSelectionBar");
    const telegramCancelSelection = document.getElementById("telegramCancelSelection");
    const telegramDeleteModalElement = document.getElementById("telegramDeleteModal");
    const confirmTelegramDeleteBtn = document.getElementById("confirmTelegramDeleteBtn");
    const telegramDeleteModal = telegramDeleteModalElement
        ? bootstrap.Modal.getOrCreateInstance(telegramDeleteModalElement)
        : null;
    let telegramPollTimer = null;
    let telegramPollInFlight = false;
    let telegramMessageSignature = "";
    const selectedTelegramMessages = new Set();
    const showTelegramDeleteFailures = (failures) => {
        const lines = failures.map(
            (item) => `#${item.id}: ${item.reason || "Telegram mesajı silmeyi reddetti."}`,
        );
        showSettingsToast(`${failures.length} mesaj silinemedi:\n${lines.join("\n")}`, "danger");
    };
    const updateTelegramSelection = () => {
        if (telegramSelectedCount) telegramSelectedCount.textContent = String(selectedTelegramMessages.size);
        if (telegramDeleteSelected) telegramDeleteSelected.disabled = selectedTelegramMessages.size === 0;
        if (telegramSelectionBar) telegramSelectionBar.hidden = selectedTelegramMessages.size === 0;
    };
    function renderTelegramMessages(items, forceScroll = false) {
        const signature = JSON.stringify(
            items.map((item) => [item.id, item.direction, item.text, item.sent_at]),
        );
        if (signature === telegramMessageSignature) return;
        const wasEmpty = !telegramMessageSignature;
        const wasNearBottom =
            telegramMessages.scrollHeight - telegramMessages.scrollTop - telegramMessages.clientHeight < 64;
        const validIds = new Set(items.map((item) => item.id));
        Array.from(selectedTelegramMessages).forEach((id) => {
            if (!validIds.has(id)) selectedTelegramMessages.delete(id);
        });
        updateTelegramSelection();
        telegramMessageSignature = signature;
        telegramMessages.replaceChildren();
        if (!items.length) {
            const empty = document.createElement("div");
            empty.className = "telegram-chat-state";
            empty.textContent = "Henüz mesaj yok.";
            telegramMessages.appendChild(empty);
            return;
        }
        items.forEach((item) => {
            const row = document.createElement("div");
            row.className = `telegram-message-row ${item.direction}`;
            const bubble = document.createElement("div");
            bubble.className = `telegram-message ${item.direction}`;
            bubble.append(document.createTextNode(item.text));
            const time = document.createElement("span");
            time.className = "telegram-message-time";
            time.textContent = item.sent_at;
            bubble.appendChild(time);
            if (item.deletable) {
                const selector = document.createElement("button");
                selector.type = "button";
                selector.className = "telegram-message-selector";
                selector.setAttribute("aria-label", "Bot mesajını seç");
                selector.innerHTML = '<i class="bi bi-circle"></i>';
                const setSelected = (selected) => {
                    selector.classList.toggle("selected", selected);
                    selector.innerHTML = `<i class="bi ${selected ? "bi-check-circle-fill" : "bi-circle"}"></i>`;
                    selected
                        ? selectedTelegramMessages.add(item.id)
                        : selectedTelegramMessages.delete(item.id);
                    updateTelegramSelection();
                };
                setSelected(selectedTelegramMessages.has(item.id));
                selector.addEventListener("click", () => setSelected(!selectedTelegramMessages.has(item.id)));
                row.append(selector, bubble);
            } else {
                row.appendChild(bubble);
            }
            telegramMessages.appendChild(row);
        });
        if (forceScroll || wasEmpty || wasNearBottom)
            telegramMessages.scrollTop = telegramMessages.scrollHeight;
    }
    async function loadTelegramMessages(showError = false, forceScroll = false) {
        if (telegramPollInFlight || (!showError && document.hidden)) return;
        telegramPollInFlight = true;
        try {
            const data = await apiRequest("/telegram/messages", { method: "GET" }, "Mesajlar yüklenemedi.");
            renderTelegramMessages(data.items || [], forceScroll);
        } catch {
            if (showError) {
                telegramMessageSignature = "";
                telegramMessages.replaceChildren();
                const error = document.createElement("div");
                error.className = "telegram-chat-state is-error";
                error.innerHTML = '<i class="bi bi-exclamation-circle me-1"></i>Mesajlar yüklenemedi.';
                telegramMessages.appendChild(error);
            }
        } finally {
            telegramPollInFlight = false;
        }
    }
    function openTelegramChat() {
        telegramPanel.hidden = false;
        telegramToggle.classList.add("active");
        telegramToggle.setAttribute("aria-expanded", "true");
        window.dispatchEvent(new Event("resize"));
        loadTelegramMessages(true, true);
        telegramPollTimer = window.setInterval(() => loadTelegramMessages(false), 5000);
        window.setTimeout(() => telegramInput.focus(), 100);
    }
    function closeTelegramChat() {
        telegramPanel.hidden = true;
        telegramToggle.classList.remove("active");
        telegramToggle.setAttribute("aria-expanded", "false");
        if (telegramPollTimer) {
            clearInterval(telegramPollTimer);
            telegramPollTimer = null;
        }
    }
    telegramToggle?.addEventListener("click", () =>
        telegramPanel.hidden ? openTelegramChat() : closeTelegramChat(),
    );
    telegramClose?.addEventListener("click", closeTelegramChat);
    telegramFileButton?.addEventListener("click", () => telegramFile.click());
    telegramDeleteSelected?.addEventListener("click", () => {
        if (selectedTelegramMessages.size) telegramDeleteModal?.show();
    });
    telegramCancelSelection?.addEventListener("click", () => {
        selectedTelegramMessages.clear();
        telegramMessageSignature = "";
        updateTelegramSelection();
        loadTelegramMessages(false);
    });
    confirmTelegramDeleteBtn?.addEventListener("click", async () => {
        if (!selectedTelegramMessages.size) return;
        setButtonLoading(confirmTelegramDeleteBtn, true, "Siliniyor...");
        try {
            const data = await apiRequest(
                "/telegram/messages/delete",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ ids: Array.from(selectedTelegramMessages) }),
                },
                "Mesajlar silinemedi.",
            );
            selectedTelegramMessages.clear();
            updateTelegramSelection();
            telegramMessageSignature = "";
            telegramDeleteModal?.hide();
            await loadTelegramMessages(true);
            showSettingsToast(
                `${data.deleted_ids?.length || 1} mesaj Telegram ve dashboard sohbetinden silindi.`,
                "success",
            );
        } catch (error) {
            const data = error.data || {};
            if (data.failures?.length) {
                selectedTelegramMessages.clear();
                data.failures.forEach((item) => selectedTelegramMessages.add(item.id));
                updateTelegramSelection();
                telegramMessageSignature = "";
                telegramDeleteModal?.hide();
                await loadTelegramMessages(true);
                if (data.deleted_ids?.length)
                    showSettingsToast(
                        `${data.deleted_ids.length} mesaj Telegram ve dashboard sohbetinden silindi.`,
                        "success",
                    );
                showTelegramDeleteFailures(data.failures);
            } else {
                telegramDeleteModal?.hide();
                showSettingsToast(error.message || "Mesajlar silinemedi.", "danger");
            }
        } finally {
            setButtonLoading(confirmTelegramDeleteBtn, false);
        }
    });
    const desktopChat = window.matchMedia("(min-width: 768px)");
    if (telegramPanel) {
        function applyGeometry(rect) {
            const width = Math.max(320, Math.min(rect.width, window.innerWidth));
            const height = Math.max(380, Math.min(rect.height, window.innerHeight));
            telegramPanel.style.width = `${width}px`;
            telegramPanel.style.height = `${height}px`;
            telegramPanel.style.left = `${Math.max(0, Math.min(rect.left, window.innerWidth - width))}px`;
            telegramPanel.style.top = `${Math.max(0, Math.min(rect.top, window.innerHeight - height))}px`;
        }
        try {
            const saved = JSON.parse(localStorage.getItem("telegramChatGeometry") || "null");
            if (saved && [saved.left, saved.top, saved.width, saved.height].every(Number.isFinite)) {
                telegramPanel.style.right = "auto";
                telegramPanel.style.bottom = "auto";
                applyGeometry(saved);
            }
        } catch {
            /* Geçersiz kayıtta CSS konumunu koru. */
        }
        const saveGeometry = () => {
            if (telegramPanel.hidden) return;
            const rect = telegramPanel.getBoundingClientRect();
            if (rect.width < 300 || rect.height < 300) return;
            localStorage.setItem(
                "telegramChatGeometry",
                JSON.stringify({ left: rect.left, top: rect.top, width: rect.width, height: rect.height }),
            );
        };
        const clampGeometry = () => {
            if (!desktopChat.matches || telegramPanel.hidden) return;
            applyGeometry(telegramPanel.getBoundingClientRect());
        };
        window.addEventListener("resize", clampGeometry);
        const chatHeader = telegramPanel.querySelector(".telegram-chat-header");
        chatHeader.addEventListener("pointerdown", (event) => {
            if (!desktopChat.matches || event.target.closest("button")) return;
            const rect = telegramPanel.getBoundingClientRect();
            const offsetX = event.clientX - rect.left;
            const offsetY = event.clientY - rect.top;
            chatHeader.setPointerCapture(event.pointerId);
            const move = (moveEvent) => {
                const left = Math.max(
                    0,
                    Math.min(window.innerWidth - telegramPanel.offsetWidth, moveEvent.clientX - offsetX),
                );
                const top = Math.max(
                    0,
                    Math.min(window.innerHeight - telegramPanel.offsetHeight, moveEvent.clientY - offsetY),
                );
                telegramPanel.style.left = `${left}px`;
                telegramPanel.style.top = `${top}px`;
                telegramPanel.style.right = "auto";
                telegramPanel.style.bottom = "auto";
            };
            const stop = () => {
                chatHeader.removeEventListener("pointermove", move);
                saveGeometry();
            };
            chatHeader.addEventListener("pointermove", move);
            chatHeader.addEventListener("pointerup", stop, { once: true });
            chatHeader.addEventListener("pointercancel", stop, { once: true });
        });
        telegramPanel.querySelectorAll(".telegram-resize-handle").forEach((handle) => {
            handle.addEventListener("pointerdown", (event) => {
                event.preventDefault();
                event.stopPropagation();
                const direction = handle.dataset.resize;
                const start = telegramPanel.getBoundingClientRect();
                const startX = event.clientX;
                const startY = event.clientY;
                const right = start.right;
                const bottom = start.bottom;
                handle.setPointerCapture(event.pointerId);
                const move = (moveEvent) => {
                    const dx = moveEvent.clientX - startX;
                    const dy = moveEvent.clientY - startY;
                    let left = start.left,
                        top = start.top,
                        width = start.width,
                        height = start.height;
                    if (direction.includes("e"))
                        width = Math.max(320, Math.min(start.width + dx, window.innerWidth - start.left));
                    if (direction.includes("s"))
                        height = Math.max(380, Math.min(start.height + dy, window.innerHeight - start.top));
                    if (direction.includes("w")) {
                        left = Math.max(0, Math.min(start.left + dx, right - 320));
                        width = right - left;
                    }
                    if (direction.includes("n")) {
                        top = Math.max(0, Math.min(start.top + dy, bottom - 380));
                        height = bottom - top;
                    }
                    telegramPanel.style.left = `${left}px`;
                    telegramPanel.style.top = `${top}px`;
                    telegramPanel.style.right = "auto";
                    telegramPanel.style.bottom = "auto";
                    telegramPanel.style.width = `${width}px`;
                    telegramPanel.style.height = `${height}px`;
                };
                const stop = () => {
                    handle.removeEventListener("pointermove", move);
                    saveGeometry();
                };
                handle.addEventListener("pointermove", move);
                handle.addEventListener("pointerup", stop, { once: true });
                handle.addEventListener("pointercancel", stop, { once: true });
            });
        });
    }
    telegramInput?.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.shiftKey) return;
        // Safari karakter seçimini onaylarken isComposing erken kapanabilir.
        if (event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        telegramForm.requestSubmit();
    });
    const setTelegramBusy = (busy) => {
        telegramSend.disabled = busy;
        telegramInput.disabled = busy;
        telegramFile.disabled = busy;
        telegramFileButton.disabled = busy;
        telegramSend.innerHTML = busy
            ? '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span>'
            : '<i class="bi bi-send-fill"></i>';
        telegramSend.setAttribute("aria-label", busy ? "Gönderiliyor" : "Mesajı gönder");
    };
    telegramForm?.addEventListener("submit", async (event) => {
        event.preventDefault();
        const message = telegramInput.value.trim();
        if (!message) return;
        setTelegramBusy(true);
        try {
            await apiRequest(
                "/telegram/send",
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ message }),
                },
                "Mesaj gönderilemedi.",
            );
            telegramInput.value = "";
            sessionStorage.removeItem(telegramDraftKey);
            await loadTelegramMessages(true, true);
        } catch (error) {
            showAppFeedback(error.message || "Mesaj gönderilemedi.", "Telegram mesajı gönderilemedi");
        } finally {
            setTelegramBusy(false);
            telegramInput.focus();
        }
    });
    telegramFile?.addEventListener("change", async () => {
        const file = telegramFile.files?.[0];
        if (!file) return;
        const maxFileMb = Number(telegramFile.dataset.maxFileMb) || 20;
        if (file.size > maxFileMb * 1024 * 1024) {
            showAppFeedback(`Dosya en fazla ${maxFileMb} MB olabilir.`, "Dosya gönderilemedi");
            telegramFile.value = "";
            return;
        }
        setTelegramBusy(true);
        const formData = new FormData();
        formData.append("file", file);
        formData.append("caption", telegramInput.value.trim());
        try {
            await apiRequest(
                "/telegram/send-file",
                { method: "POST", body: formData },
                "Dosya gönderilemedi.",
            );
            telegramInput.value = "";
            sessionStorage.removeItem(telegramDraftKey);
            await loadTelegramMessages(true, true);
        } catch (error) {
            showAppFeedback(error.message || "Dosya gönderilemedi.", "Dosya gönderilemedi");
        } finally {
            telegramFile.value = "";
            setTelegramBusy(false);
            telegramInput.focus();
        }
    });
    return { closeTelegramChat };
}

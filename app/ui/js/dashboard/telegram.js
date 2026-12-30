import { apiRequest } from "../api.js";
import { setButtonLoading, showAppFeedback, showSettingsToast } from "../shared/feedback.js";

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
    const get = id => document.getElementById(id);
    const account = telegramPanel.dataset.account;
    const telegramDraftKey = "telegramDraft:" + account;
    const cursorKey = "telegramRead:" + account;
    const badge = get("telegramUnread");
    const attachment = get("telegramAttachment");
    const bottom = get("telegramBottom");
    const searchBar = get("telegramSearchBar");
    const query = get("telegramQuery");
    const previous = get("telegramPrevious");
    const next = get("telegramNext");
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let file = null;
    let messages = [];
    let matches = [];
    let result = 0;
    let mode = "";
    let scrollPosition = null;
    let animation;
    let opened = false;
    let pollRequest;
    telegramInput.value = sessionStorage.getItem(telegramDraftKey) || "";
    telegramInput.addEventListener("input", () => sessionStorage.setItem(telegramDraftKey, telegramInput.value));
    const telegramDeleteSelected = document.getElementById("telegramDeleteSelected");
    const telegramSelectedCount = document.getElementById("telegramSelectedCount");
    const telegramSelectionBar = document.getElementById("telegramSelectionBar");
    const telegramCancelSelection = document.getElementById("telegramCancelSelection");
    const telegramDeleteModalElement = document.getElementById("telegramDeleteModal");
    const confirmTelegramDeleteBtn = document.getElementById("confirmTelegramDeleteBtn");
    const telegramDeleteModal = bootstrap.Modal.getOrCreateInstance(telegramDeleteModalElement);
    let telegramMessageSignature = "";
    const selectedTelegramMessages = new Set();
    const showTelegramDeleteFailures = (failures) => {
        const lines = failures.map(
            (item) => `#${item.id}: ${item.reason || "Telegram mesajı silmeyi reddetti."}`,
        );
        showSettingsToast(`${failures.length} mesaj silinemedi:\n${lines.join("\n")}`, "danger");
    };
    function updateTelegramSelection() {
        telegramSelectedCount.textContent = selectedTelegramMessages.size;
        telegramDeleteSelected.disabled = selectedTelegramMessages.size === 0;
    }

    function displayResult(index, scroll = true) {
        matches[result]?.classList.remove("current");
        const count = matches.length;
        result = count ? (index + count) % count : 0;
        get("telegramMatches").textContent = query.value.trim() ? (count ? `${result + 1} / ${count}` : "0 / 0") : "";
        previous.disabled = next.disabled = count < 2;
        const mark = matches[result];
        if (!mark) return;
        mark.classList.add("current");
        if (scroll) mark.scrollIntoView({ block: "center", inline: "nearest" });
    }

    function appendText(parent, text, term) {
        if (!term) {
            parent.append(text);
            return;
        }
        const folded = text.toLocaleLowerCase("tr");
        let start = 0;
        for (let at = folded.indexOf(term); at !== -1; at = folded.indexOf(term, start)) {
            const mark = document.createElement("mark");
            mark.textContent = text.slice(at, at + term.length);
            parent.append(text.slice(start, at), mark);
            matches.push(mark);
            start = at + term.length;
        }
        parent.append(text.slice(start));
    }

    function messageRow(item, term, clock) {
        const row = document.createElement("div");
        row.className = "telegram-message-row " + item.direction;
        const bubble = document.createElement("div");
        bubble.className = "telegram-message " + item.direction;
        if (item.text.startsWith("📎 ")) {
            const [name, ...caption] = item.text.slice(3).split("\n");
            const documentName = document.createElement("strong");
            documentName.className = "d-block";
            const icon = document.createElement("i");
            icon.className = "bi me-2 " + (/\.pdf$/i.test(name) ? "bi-file-earmark-pdf" : "bi-file-earmark");
            documentName.append(icon);
            appendText(documentName, name, term);
            bubble.append(documentName);
            appendText(bubble, caption.join("\n"), term);
        } else appendText(bubble, item.text, term);
        const time = document.createElement("time");
        time.className = "telegram-message-time";
        time.textContent = clock;
        bubble.append(time);
        row.append(bubble);
        if (mode === "select" && item.deletable) {
            const selector = document.createElement("button");
            selector.type = "button";
            selector.className = "telegram-message-selector";
            selector.setAttribute("aria-label", "Bot mesajını seç · " + item.sent_at);
            const sync = () => {
                const selected = selectedTelegramMessages.has(item.id);
                row.classList.toggle("selected", selected);
                selector.setAttribute("aria-pressed", selected);
                selector.innerHTML = selected ? '<i class="bi bi-check-circle-fill"></i>' : '<i class="bi bi-circle"></i>';
            };
            sync();
            row.classList.add("selectable");
            row.addEventListener("click", () => {
                if (!selectedTelegramMessages.delete(item.id)) selectedTelegramMessages.add(item.id);
                sync();
                updateTelegramSelection();
            });
            row.prepend(selector);
        }
        return row;
    }

    function renderMessages(find = false) {
        const term = query.value.trim().toLocaleLowerCase("tr");
        const fragment = document.createDocumentFragment();
        const dates = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Istanbul" });
        const today = dates.format(Date.now());
        const yesterday = dates.format(Date.now() - 86400000);
        let lastDay;
        matches = [];
        for (const item of messages) {
            const [day, clock] = item.sent_at.split(" ");
            if (day !== lastDay) {
                const divider = document.createElement("div");
                divider.className = "telegram-day";
                divider.textContent = day === today ? "Bugün" : day === yesterday ? "Dün" : day;
                fragment.append(divider);
                lastDay = day;
            }
            fragment.append(messageRow(item, term, clock || item.sent_at));
        }
        if (!messages.length) {
            const empty = document.createElement("div");
            empty.className = "telegram-chat-state";
            empty.textContent = "Henüz mesaj yok.";
            fragment.append(empty);
        }
        telegramMessages.replaceChildren(fragment);
        displayResult(find ? 0 : result, find);
        get("telegramSelect").disabled = !messages.some(item => item.deletable);
        updateBottom();
    }

    function changeMode(value) {
        const match = mode === "search" && !value ? matches[result] : null;
        const follow = !match && (bottom.hidden || mode === "search");
        const position = telegramMessages.scrollTop;
        mode = value;
        telegramSelectionBar.hidden = mode !== "select";
        telegramPanel.classList.toggle("selecting", mode === "select");
        searchBar.hidden = mode !== "search";
        query.value = "";
        selectedTelegramMessages.clear();
        updateTelegramSelection();
        if (match) {
            // İşaretleri kaldırırken bulunan satırın konumunu koru.
            for (const mark of matches) mark.replaceWith(mark.textContent);
            matches = [];
        } else {
            renderMessages();
        }
        telegramMessages.scrollTop = follow ? telegramMessages.scrollHeight : position;
        updateBottom();
        const focus = mode === "search" ? query : mode === "select" ? telegramCancelSelection : telegramPanel.querySelector("[data-bs-toggle=dropdown]");
        focus.focus({ preventScroll: true });
    }

    get("telegramSelect").onclick = () => changeMode("select");
    get("telegramSearchOpen").onclick = () => changeMode("search");
    get("telegramSearchClose").onclick = telegramCancelSelection.onclick = () => changeMode("");
    previous.onclick = () => displayResult(result - 1);
    next.onclick = () => displayResult(result + 1);
    query.oninput = () => renderMessages(true);
    query.onkeydown = event => {
        if (event.key === "Enter" && !event.isComposing) displayResult(result + (event.shiftKey ? -1 : 1));
    };
    telegramPanel.addEventListener("keydown", event => {
        if (event.key !== "Escape" || telegramPanel.querySelector(".dropdown-menu.show")) return;
        if (mode) changeMode("");
    });

    function updateBottom() {
        bottom.hidden = telegramMessages.scrollHeight - telegramMessages.scrollTop - telegramMessages.clientHeight < 48;
    }
    telegramMessages.addEventListener("scroll", updateBottom);
    new ResizeObserver(updateBottom).observe(telegramMessages);
    bottom.onclick = () => telegramMessages.scrollTo({ top: telegramMessages.scrollHeight, behavior: reduced.matches ? "instant" : "smooth" });

    function remember(id) {
        const seen = Math.max(id, Number(localStorage.getItem(cursorKey)) || 0);
        localStorage.setItem(cursorKey, seen);
        badge.hidden = true;
    }

    async function loadTelegramMessages(showError = false, forceScroll = false) {
        if (document.hidden || (opened && telegramPanel.inert) || telegramToggle.hidden || document.documentElement.hasAttribute("data-private")) return;
        if (pollRequest && !showError) return;
        pollRequest?.abort();
        const request = new AbortController();
        pollRequest = request;
        try {
            const cursor = Number(localStorage.getItem(cursorKey));
            const url = opened ? "/telegram/messages" : "/telegram/messages?since=" + cursor;
            const data = await apiRequest(url, { signal: request.signal, cache: "no-store" }, "Mesajlar yüklenemedi.");
            if (request.signal.aborted) return;
            if (!opened) {
                if (localStorage.getItem(cursorKey) === null) remember(data.latest || 0);
                else {
                    badge.hidden = !data.count;
                    badge.textContent = data.count > 99 ? "99+" : String(data.count || 0);
                }
                return;
            }
            const items = data.items || [];
            remember(Math.max(0, ...items.filter(item => item.direction === "incoming").map(item => item.id)));
            const signature = JSON.stringify(items);
            if (signature !== telegramMessageSignature) {
                const follow = forceScroll || (!mode && (!telegramMessageSignature || bottom.hidden));
                const position = telegramMessages.scrollTop;
                messages = items;
                telegramMessageSignature = signature;
                const valid = new Set(items.filter(item => item.deletable).map(item => item.id));
                for (const id of selectedTelegramMessages) if (!valid.has(id)) selectedTelegramMessages.delete(id);
                updateTelegramSelection();
                renderMessages();
                telegramMessages.scrollTop = follow ? telegramMessages.scrollHeight : position;
            } else if (forceScroll) telegramMessages.scrollTop = telegramMessages.scrollHeight;
        } catch (error) {
            if (showError && !request.signal.aborted) {
                if (!messages.length) telegramMessages.textContent = "Mesajlar yüklenemedi.";
                else showSettingsToast(error.message, "danger");
            }
        } finally {
            if (pollRequest === request) pollRequest = null;
        }
    }

    function toggleChat(open) {
        if (open === opened) return;
        animation?.cancel();
        pollRequest?.abort();
        opened = open;
        if (!open && telegramPanel.contains(document.activeElement)) telegramToggle.focus({ preventScroll: true });
        telegramPanel.inert = !open;
        telegramToggle.classList.toggle("active", open);
        telegramToggle.setAttribute("aria-expanded", String(open));
        if (open) {
            telegramPanel.hidden = false;
            clampGeometry();
            if (scrollPosition !== null) telegramMessages.scrollTop = scrollPosition;
            loadTelegramMessages(true);
            if (mode === "search") query.focus();
            else if (!mode && desktopChat.matches) telegramInput.focus({ preventScroll: true });
            else telegramMessages.focus({ preventScroll: true });
        } else scrollPosition = telegramMessages.scrollTop;
        if (reduced.matches) {
            telegramPanel.hidden = !open;
            return;
        }
        const frames = [{ opacity: 0, transform: "translateY(14px) scale(.91)" }, { opacity: 1, transform: "none" }];
        animation = telegramPanel.animate(open ? frames : frames.reverse(), {
            duration: open ? 240 : 160,
            easing: open ? "cubic-bezier(.22,1,.36,1)" : "ease-in",
        });
        animation.onfinish = () => { telegramPanel.hidden = !opened; };
    }
    function closeTelegramChat() { toggleChat(false); }
    telegramToggle.onclick = () => toggleChat(!opened);
    telegramClose.onclick = closeTelegramChat;
    for (const [trigger, target] of [["telegramReminders", "notificationsModal"], ["telegramSettings", "settingsModal"]]) {
        get(trigger).onclick = event => {
            const dialog = get(target);
            if (trigger === "telegramSettings") {
                telegramPanel.inert = true;
                dialog.addEventListener("hidden.bs.modal", () => {
                    if (!opened) return;
                    telegramPanel.inert = false;
                    telegramPanel.querySelector("[data-bs-toggle=dropdown]").focus({ preventScroll: true });
                }, { once: true });
                bootstrap.Modal.getOrCreateInstance(dialog).show(event.currentTarget);
                return;
            }
            closeTelegramChat();
            dialog.addEventListener("hidden.bs.modal", () => {
                if (!telegramToggle.hidden && !document.documentElement.hasAttribute("data-private")) toggleChat(true);
            }, { once: true });
            bootstrap.Modal.getOrCreateInstance(dialog).show(event.currentTarget);
        };
    }
    window.setInterval(() => { if (opened) loadTelegramMessages(); }, 5000);
    window.setInterval(() => { if (!opened) loadTelegramMessages(); }, 15000);
    loadTelegramMessages();
    telegramFileButton.onclick = () => telegramFile.click();
    telegramDeleteSelected.onclick = () => {
        if (!selectedTelegramMessages.size) return;
        confirmTelegramDeleteBtn.disabled = true;
        telegramDeleteModal.show();
    };
    telegramDeleteModalElement.addEventListener("shown.bs.modal", () => {
        confirmTelegramDeleteBtn.disabled = false;
        telegramDeleteModalElement.querySelector(".btn-modal-cancel").focus();
    });
    telegramDeleteModalElement.addEventListener("hidden.bs.modal", () => {
        if (opened && mode === "select") telegramCancelSelection.focus();
    });
    confirmTelegramDeleteBtn.addEventListener("click", async () => {
        if (!selectedTelegramMessages.size || confirmTelegramDeleteBtn.disabled) return;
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
            changeMode("");
            telegramMessageSignature = "";
            telegramDeleteModal.hide();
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
                telegramDeleteModal.hide();
                await loadTelegramMessages(true);
                if (data.deleted_ids?.length)
                    showSettingsToast(
                        `${data.deleted_ids.length} mesaj Telegram ve dashboard sohbetinden silindi.`,
                        "success",
                    );
                showTelegramDeleteFailures(data.failures);
            } else {
                telegramDeleteModal.hide();
                showSettingsToast(error.message || "Mesajlar silinemedi.", "danger");
            }
        } finally {
            setButtonLoading(confirmTelegramDeleteBtn, false);
        }
    });
    const desktopChat = window.matchMedia("(min-width: 768px)");
    function setupGeometry() {
        const viewport = document.documentElement;
        function applyGeometry(rect) {
            const width = Math.max(320, Math.min(rect.width, viewport.clientWidth));
            const height = Math.max(380, Math.min(rect.height, window.innerHeight));
            telegramPanel.style.width = `${width}px`;
            telegramPanel.style.height = `${height}px`;
            telegramPanel.style.left = `${Math.max(0, Math.min(rect.left, viewport.clientWidth - width))}px`;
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
            if (!desktopChat.matches || telegramPanel.hidden || animation?.playState === "running") return;
            applyGeometry(telegramPanel.getBoundingClientRect());
        };
        window.addEventListener("resize", clampGeometry);
        const chatHeader = telegramPanel.querySelector(".telegram-chat-header");
        chatHeader.addEventListener("pointerdown", (event) => {
            if (!desktopChat.matches || event.target.closest("button")) return;
            if (animation?.playState === "running") animation.finish();
            const rect = telegramPanel.getBoundingClientRect();
            const offsetX = event.clientX - rect.left;
            const offsetY = event.clientY - rect.top;
            chatHeader.setPointerCapture(event.pointerId);
            const move = (moveEvent) => {
                const left = Math.max(
                    0,
                    Math.min(viewport.clientWidth - telegramPanel.offsetWidth, moveEvent.clientX - offsetX),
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
                chatHeader.removeEventListener("pointerup", stop);
                chatHeader.removeEventListener("pointercancel", stop);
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
                if (animation?.playState === "running") animation.finish();
                const start = telegramPanel.getBoundingClientRect();
                const startX = event.clientX;
                const startY = event.clientY;
                const right = start.right;
                const bottom = start.bottom;
                const thread = telegramMessages;
                const follow = thread.scrollHeight - thread.clientHeight - thread.scrollTop < 2;
                const edge = thread.getBoundingClientRect().top;
                const anchor = !follow && Array.from(thread.children).find(el => el.getBoundingClientRect().bottom > edge);
                const offset = anchor && anchor.getBoundingClientRect().top - edge;
                handle.setPointerCapture(event.pointerId);
                const move = (moveEvent) => {
                    const dx = moveEvent.clientX - startX;
                    const dy = moveEvent.clientY - startY;
                    let left = start.left,
                        top = start.top,
                        width = start.width,
                        height = start.height;
                    if (direction.includes("e"))
                        width = Math.max(320, Math.min(start.width + dx, viewport.clientWidth - start.left));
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
                    if (follow) thread.scrollTop = thread.scrollHeight;
                    else if (anchor?.isConnected) {
                        thread.scrollTop += anchor.getBoundingClientRect().top - thread.getBoundingClientRect().top - offset;
                    }
                };
                const stop = () => {
                    handle.removeEventListener("pointerup", stop);
                    handle.removeEventListener("pointercancel", stop);
                    handle.removeEventListener("pointermove", move);
                    saveGeometry();
                };
                handle.addEventListener("pointermove", move);
                handle.addEventListener("pointerup", stop, { once: true });
                handle.addEventListener("pointercancel", stop, { once: true });
            });
        });
        return clampGeometry;
    }
    const clampGeometry = setupGeometry();
    telegramInput?.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.shiftKey) return;
        // Safari karakter seçimini onaylarken isComposing erken kapanabilir.
        if (event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        telegramForm.requestSubmit();
    });
    const setTelegramBusy = (busy) => {
        removeFile.disabled = busy;
        telegramSend.disabled = busy;
        telegramInput.disabled = busy;
        telegramFile.disabled = busy;
        telegramFileButton.disabled = busy;
        telegramSend.innerHTML = busy
            ? '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span>'
            : '<i class="bi bi-send-fill"></i>';
        telegramSend.setAttribute("aria-label", busy ? "Gönderiliyor" : "Mesajı gönder");
    };
    const removeFile = get("telegramRemoveFile");
    function setFile(value) {
        file = value;
        attachment.hidden = !file;
        telegramInput.placeholder = file ? "Açıklama ekle…" : "Mesaj yazın…";
        if (!file) return;
        attachment.querySelector("strong").textContent = file.name;
        attachment.querySelector("small").textContent = Math.ceil(file.size / 1024).toLocaleString("tr") + " KB";
        attachment.querySelector("i").className = /\.pdf$/i.test(file.name)
            ? "bi bi-file-earmark-pdf text-danger" : "bi bi-file-earmark";
    }
    removeFile.onclick = () => setFile(null);
    telegramFile.addEventListener("change", () => {
        const candidate = telegramFile.files[0];
        if (!candidate) return;
        telegramFile.value = "";
        const max = Number(telegramFile.dataset.maxFileMb) || 20;
        if (candidate.size > max * 1024 * 1024) {
            showAppFeedback(`Dosya en fazla ${max} MB olabilir.`, "Dosya gönderilemedi");
            return;
        }
        setFile(candidate);
    });
    telegramForm.addEventListener("submit", async event => {
        event.preventDefault();
        const message = telegramInput.value.trim();
        if ((!message && !file) || telegramSend.disabled || telegramToggle.hidden || mode === "select") return;
        if (file && message.length > 1024) {
            showSettingsToast("Dosya açıklaması en fazla 1024 karakter olabilir.", "warning");
            return;
        }
        const options = { method: "POST" };
        if (file) {
            options.body = new FormData();
            options.body.append("file", file);
            options.body.append("caption", message);
        } else {
            options.headers = { "Content-Type": "application/json" };
            options.body = JSON.stringify({ message });
        }
        setTelegramBusy(true);
        try {
            await apiRequest(file ? "/telegram/send-file" : "/telegram/send", options, "Gönderim başarısız.");
            telegramInput.value = "";
            setFile(null);
            sessionStorage.removeItem(telegramDraftKey);
            if (opened) await loadTelegramMessages(true, true);
        } catch (error) {
            showAppFeedback(error.message || "Gönderim başarısız.", "Telegram gönderimi başarısız");
        } finally {
            setTelegramBusy(false);
            if (opened && !mode) telegramInput.focus();
        }
    });
    return { closeTelegramChat, hasDraft: () => Boolean(telegramInput.value.trim() || file) };
}

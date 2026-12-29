import {
    element,
    icon,
    renderPages,
    panelTip,
    disposeTips,
    initializeFilterMenus,
    setFilterValue,
} from "../shared/panel_controls.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, setListMessage, showSettingsToast } from "../shared/feedback.js";

function elapsed(seconds) {
    if (seconds < 60) return "Şimdi";
    if (seconds < 3600) return Math.floor(seconds / 60) + " dakika önce";
    if (seconds < 86400) return Math.floor(seconds / 3600) + " saat önce";
    return Math.floor(seconds / 86400) + " gün önce";
}

function device(session) {
    const item = element("div", "session-device");
    const type = /iPhone|Android|iPad/.test(session.device)
        ? "phone"
        : /macOS/.test(session.device)
          ? "laptop"
          : "pc-display";
    const copy = element("div", "");
    copy.append(element("strong", "", session.device), element("small", "", session.ip));
    item.append(icon(type), copy);
    return item;
}

function loginRow(event) {
    const row = element("div", "login-grid login-row");
    const status = element("span", event.success ? "login-success" : "login-failure");
    status.append(
        icon(event.success ? "check-circle" : "x-circle"),
        event.success ? "Başarılı giriş" : "Başarısız giriş",
    );
    row.append(
        status,
        element("span", "login-user", event.username),
        element("span", "login-device", event.device),
        element("span", "login-ip", event.ip),
        element("time", "", event.date),
    );
    return row;
}

export function initializeSecurity(setupTooltips) {
    const byId = (id) => document.getElementById(id);
    const root = byId("securityOverview");
    const sessions = byId("activeSessions"),
        events = byId("loginEvents");
    const clippedCells = new ResizeObserver((entries) => {
        for (const { target: cell } of entries) {
            const clipped =
                cell.clientWidth > 0 &&
                (cell.scrollWidth > cell.clientWidth || cell.scrollHeight > cell.clientHeight + 1);
            if (clipped === cell.hasAttribute("data-bs-toggle")) continue;
            if (clipped) {
                panelTip(cell, cell.textContent);
                cell.tabIndex = 0;
                setupTooltips([cell]);
            } else {
                bootstrap.Tooltip.getInstance(cell)?.dispose();
                delete cell.dataset.bsToggle;
                delete cell.dataset.bsTitle;
                cell.removeAttribute("tabindex");
            }
        }
    });
    function clearEventTips() {
        clippedCells.disconnect();
        disposeTips(events);
    }
    const filter = root.querySelector('[data-filter="loginStatus"]');
    const userMenu = byId("loginUserFilter");
    const user = userMenu?.querySelector(".filter-menu");
    const username = () => user?.querySelector("input").value || "";
    const reset = byId("resetLogins");
    const others = byId("revokeOthers"),
        expand = byId("expandLogins");
    const dialog = byId("revokeModal"),
        confirm = byId("confirmRevoke");
    const modal = bootstrap.Modal.getOrCreateInstance(dialog);
    const pages = root.querySelector(".security-pages");
    let expanded = false,
        offset = 0,
        revision = 0,
        target,
        trigger;
    initializeFilterMenus(root);

    function ask(button, session) {
        trigger = button;
        target = session?.id ?? "others";
        byId("revokeTitle").textContent = session
            ? "Bu oturum kapatılsın mı?"
            : "Diğer tüm oturumlar kapatılsın mı?";
        byId("revokeTarget").replaceChildren(
            session ? device(session) : "Bu cihazdaki oturumunuz açık kalacak.",
        );
        byId("revokeHelp").textContent = session
            ? "Seçtiğiniz cihazda yeniden giriş yapılması gerekecek. Diğer oturumlarınız açık kalacak."
            : "Diğer tüm cihazlarda hesabınıza erişmek için yeniden giriş yapmanız gerekecek.";
        confirm.textContent = session ? "Oturumu kapat" : "Diğer oturumları kapat";
        modal.show(button);
    }

    function sessionRow(session) {
        const row = element("div", "session-row");
        const last = element("span", "session-time", "Son etkinlik · " + elapsed(session.age));
        panelTip(last, session.last);
        row.append(device(session), last);
        if (session.current) {
            row.append(element("span", "session-current", "Bu cihaz"));
        } else {
            const end = element("button", "btn account-control");
            end.append(icon("box-arrow-right"), "Oturumu kapat");
            end.setAttribute("aria-label", session.device + " " + session.ip + " oturumunu kapat");
            end.addEventListener("click", () => ask(end, session));
            row.append(end);
        }
        return row;
    }

    let pageCount = 1;
    function paginate() {
        if (pages.hidden) return;
        renderPages(pages, offset / 10 + 1, pageCount, async (page) => {
            offset = (page - 1) * 10;
            await load();
            pages.querySelector("[aria-current]")?.focus({ preventScroll: true });
        });
    }
    let width = 0;
    new ResizeObserver(() => {
        if (pages.clientWidth !== width) {
            width = pages.clientWidth;
            paginate();
        }
    }).observe(pages);
    const viewport = root.closest(".modal-body");
    let summary = [];
    function fitSummary() {
        if (expanded || !events.offsetWidth || !summary.length) return;
        const space = viewport.getBoundingClientRect().bottom - events.getBoundingClientRect().top - 26;
        const height = events.firstElementChild.offsetHeight || 44;
        const count = Math.max(4, Math.floor(space / height));
        summary.forEach((row, index) => row.hidden = index >= count);
        expand.hidden = pageCount <= 1 && summary.length <= count;
    }
    const availableSpace = new ResizeObserver(fitSummary);
    availableSpace.observe(viewport);
    availableSpace.observe(sessions);
    async function load() {
        const request = ++revision;
        const limit = expanded ? 10 : 25;
        const name = username();
        const params = new URLSearchParams({ status: filter.querySelector("input").value, offset, limit });
        if (name) params.set("username", name);
        try {
            const data = await apiRequest("/settings/security?" + params, { cache: "no-store" });
            if (request !== revision) return;
            if (user) {
                const users = new Set(data.users || []);
                userMenu.hidden = !users.size;
                const menu = user.querySelector(".dropdown-menu");
                const options = [menu.firstElementChild];
                for (const value of users) {
                    const item = element("button", "dropdown-item", value);
                    item.type = "button";
                    item.dataset.value = value;
                    options.push(item);
                }
                menu.replaceChildren(...options);
                setFilterValue(user, name);
            }
            byId("sessionCount").textContent = data.sessions.length + " oturum";
            others.hidden = data.sessions.length < 2;
            disposeTips(sessions);
            clearEventTips();
            sessions.replaceChildren(...data.sessions.map(sessionRow));
            const rows = data.events.map(loginRow);
            summary = expanded ? [] : rows;
            events.replaceChildren(...rows);
            setupTooltips(sessions);
            for (const cell of events.querySelectorAll(".login-row>*")) clippedCells.observe(cell);
            if (!data.events.length) setListMessage(events, "Bu seçim için giriş kaydı bulunmuyor.");
            expand.hidden = !expanded && !data.more;
            expand.textContent = expanded ? "Özete dön" : "Tümünü gör";
            pages.hidden = !expanded || (!offset && !data.more);
            pageCount = Math.max(1, Math.ceil(data.total / limit));
            fitSummary();
            paginate();
        } catch (error) {
            if (request !== revision) return;
            disposeTips(sessions);
            clearEventTips();
            setListMessage(sessions, error.message, false, "error");
            summary = [];
            events.replaceChildren();
            byId("sessionCount").textContent = "";
            others.hidden = pages.hidden = expand.hidden = true;
        }
    }
    dialog.addEventListener("hidden.bs.modal", () => trigger?.focus());
    dialog.addEventListener("hide.bs.modal", (event) => {
        if (confirm.disabled) event.preventDefault();
    });
    others.addEventListener("click", () => ask(others));
    confirm.addEventListener("click", async () => {
        if (confirm.disabled) return;
        setButtonLoading(confirm, true, "Kapatılıyor…");
        let message;
        try {
            const result = await apiRequest("/settings/security/revoke", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: target }),
            });
            message = result.count + " oturum kapatıldı.";
        } catch (error) {
            showSettingsToast(error.message, "danger");
        } finally {
            setButtonLoading(confirm, false);
        }
        modal.hide();
        if (message) showSettingsToast(message);
        await load();
    });
    function resetFilters() {
        offset = 0;
        setFilterValue(filter, "all");
        if (user) setFilterValue(user, "");
    }
    reset.addEventListener("click", () => {
        if (filter.querySelector("input").value === "all" && !username()) return;
        resetFilters();
        load();
    });
    root.querySelector(".filter-toolbar").addEventListener("change", () => {
        offset = 0;
        load();
    });
    expand.addEventListener("click", () => {
        expanded = !expanded;
        offset = 0;
        load();
    });
    return () => {
        expanded = false;
        resetFilters();
        disposeTips(sessions);
        clearEventTips();
        setListMessage(sessions, "Oturumlar yükleniyor…", true);
        events.replaceChildren();
        others.hidden = pages.hidden = expand.hidden = true;
        return load();
    };
}

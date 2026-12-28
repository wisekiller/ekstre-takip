import { configureNestedModal } from "./modals.js?v=20261225-16";

const drafts = new Map();

export function registerDraft(tab, draft) {
    drafts.set(tab, draft);
}

export function guardSettings(modal) {
    const dialog = document.getElementById("unsavedSettings");
    configureNestedModal(dialog, 1090, 1080);
    const prompt = bootstrap.Modal.getOrCreateInstance(dialog);
    const save = dialog.querySelector("[data-save]");
    const discard = dialog.querySelector("[data-discard]");
    const active = () => modal.querySelector("[data-settings-tab].active")?.dataset.settingsTab;
    function current() {
        const tab = active();
        const draft = drafts.get(tab);
        if (draft?.dirty()) return draft;
        const form = modal.querySelector('[data-settings-panel]:not([hidden]) :is(#changePasswordForm,#managedUserForm):not([hidden])');
        if (form && [...form.querySelectorAll('input:not([type="hidden"])')].some(input => input.value)) {
            return {
                changes: () => [...form.querySelectorAll('input:not([type="hidden"])')]
                    .filter(input => input.value)
                    .map(input => input.labels[0]?.textContent.trim() || "Şifre"),
                discard: () => form.reset(),
            };
        }
    }
    let pending;
    function guard(event, proceed) {
        if (!modal.classList.contains("show")) return;
        const draft = current();
        if (!draft) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (pending) return;
        pending = { draft, proceed };
        dialog.querySelector("#unsavedChanges").replaceChildren(...draft.changes().map(label => {
            const entry = document.createElement("li");
            entry.textContent = label;
            return entry;
        }));
        save.hidden = !draft.save;
        prompt.show();
    }
    modal.addEventListener("click", event => {
        const tab = event.target.closest("[data-settings-tab]");
        if (!tab) return;
        if (active() === tab.dataset.settingsTab && current() && modal.classList.contains("show")) {
            event.stopImmediatePropagation();
            return;
        }
        guard(event, () => tab.click());
    }, true);
    modal.addEventListener("hidePrevented.bs.modal", event => {
        if (event.target === modal && current()) {
            event.preventDefault();
            bootstrap.Modal.getInstance(modal).hide();
        }
    });
    modal.addEventListener("hide.bs.modal", event => {
        if (event.target === modal) guard(event, () => bootstrap.Modal.getInstance(modal).hide());
    }, true);
    function finish(action) {
        if (!pending || !dialog.classList.contains("show")) return;
        const { draft, proceed } = pending;
        dialog.addEventListener("hidden.bs.modal", async () => {
            if (action === "discard") draft.discard();
            else if (!(await draft.save())) return;
            if (!current()) proceed();
        }, { once: true });
        prompt.hide();
    }
    save.addEventListener("click", () => finish("save"));
    discard.addEventListener("click", () => finish("discard"));
    dialog.addEventListener("hidden.bs.modal", () => { pending = null; });
    window.addEventListener("beforeunload", event => {
        if (!modal.classList.contains("show") || !current()) return;
        event.preventDefault();
        event.returnValue = true;
    });
}

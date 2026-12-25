(() => {
    const storageKey = "ekstre.theme";
    const root = document.documentElement;
    try {
        if (
            document.querySelector('meta[name="dashboard-state"]') &&
            sessionStorage.getItem("ekstre.private") === "1"
        )
            root.dataset.private = "true";
    } catch {
        /* Depolama kapalıysa yalnız açık sayfada uygulanır. */
    }

    // Metin alanlarında :focus-visible fareyle tıklanınca da eşleşir.
    document.addEventListener(
        "keydown",
        (event) => {
            // Esc sonrası Bootstrap odağı menüyü veya pencereyi açan denetime döndürür.
            root.classList.toggle("escape-return", event.key === "Escape");
            if (event.key === "Escape") root.classList.remove("keyboard-navigation");
            if (event.key === "Tab" || (event.key.startsWith("Arrow") && event.target.type === "radio")) {
                root.classList.add("keyboard-navigation");
            }
        },
        true,
    );
    document.addEventListener(
        "pointerdown",
        () => root.classList.remove("keyboard-navigation", "escape-return"),
        true,
    );

    try {
        root.dataset.bsTheme = localStorage.getItem(storageKey) === "light" ? "light" : "dark";
    } catch {
        root.dataset.bsTheme = "dark";
    }

    document.addEventListener("DOMContentLoaded", () => {
        const preference = document.getElementById("themePreference");
        if (!preference) return;

        preference.setAttribute("aria-checked", String(root.dataset.bsTheme === "light"));
        preference.addEventListener("click", () => {
            const theme = root.dataset.bsTheme === "light" ? "dark" : "light";
            root.dataset.bsTheme = theme;
            preference.setAttribute("aria-checked", String(theme === "light"));
            try {
                localStorage.setItem(storageKey, theme);
            } catch {
                // Depolama kapalıysa seçim açık sayfada uygulanır.
            }
        });
    });
})();

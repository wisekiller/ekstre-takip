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

    function updateTabIcon() {
        const icon = document.querySelector('link[rel="icon"]');
        if (icon) icon.href = root.dataset.bsTheme === "dark" ? "/resources/credit-dark.png?v=4" : "/favicon.ico?v=4";
    }
    updateTabIcon();

    function setupBrand() {
        const logo = document.querySelector("svg.brand-icon");
        if (!logo || !logo.animate) return;
        const lens = logo.querySelector(".brand-lens");
        const link = logo.closest("a");
        const motion = matchMedia("(prefers-reduced-motion: no-preference)");
        const stop = () => logo.getAnimations({ subtree: true }).forEach(animation => animation.cancel());
        function scan() {
            if (!motion.matches) return;
            stop();
            const timing = { duration: 1450, easing: "ease-in-out" };
            logo.animate([
                { transform: "rotate(-5deg)" },
                { transform: "rotate(4deg) scale(.92)", offset: .36 },
                { transform: "rotate(4deg) scale(.92)", offset: .62 },
                { transform: "rotate(-5deg)" },
            ], timing);
            lens.animate([
                { transform: "translate(0, 0)" },
                { transform: "translate(-34px, -13px)", offset: .36 },
                { transform: "translate(-28px, -20px)", offset: .62 },
                { transform: "translate(0, 0)" },
            ], timing);
        }
        motion.addEventListener("change", stop);
        (link || logo).addEventListener("pointerenter", event => {
            if (event.pointerType === "mouse") scan();
        });
        link?.addEventListener("focus", () => {
            if (link.matches(":focus-visible")) scan();
        });
        link?.addEventListener("pointerdown", scan);
        logo.closest(".login-card")?.addEventListener("submit", event => {
            if (!event.defaultPrevented) scan();
        });
        scan();
    }

    document.addEventListener("DOMContentLoaded", () => {
        setupBrand();
        const preference = document.getElementById("themePreference");
        if (!preference) return;

        preference.setAttribute("aria-checked", String(root.dataset.bsTheme === "light"));
        preference.addEventListener("click", () => {
            const theme = root.dataset.bsTheme === "light" ? "dark" : "light";
            root.dataset.bsTheme = theme;
            updateTabIcon();
            preference.setAttribute("aria-checked", String(theme === "light"));
            try {
                localStorage.setItem(storageKey, theme);
            } catch {
                // Depolama kapalıysa seçim açık sayfada uygulanır.
            }
        });
    });
})();

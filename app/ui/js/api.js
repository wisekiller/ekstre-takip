async function readApiResponse(response, fallback) {
    if ([204, 205].includes(response.status)) return {};
    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    if (/^application\/(?:[\w.+-]+\+)?json(?:\s*;|$)/.test(contentType)) {
        const data = await response.json().catch(() => null);
        if (!data || typeof data !== "object") {
            throw Object.assign(new Error(fallback + " Geçersiz JSON yanıtı."), { status: response.status });
        }
        if (!response.ok) {
            const validationMessage = Array.isArray(data.detail)
                ? data.detail
                      .map((item) => item?.msg)
                      .filter(Boolean)
                      .join(" ")
                : data.detail;
            const error = new Error(
                validationMessage || data.message || `${fallback} (HTTP ${response.status})`,
            );
            error.data = data;
            error.status = response.status;
            throw error;
        }
        return data;
    }
    if (response.ok) throw new Error(fallback + " Beklenmeyen sunucu yanıtı.");
    const raw = (await response.text().catch(() => ""))
        .replace(/<[^>]*>/g, " ")
        .replace(/\s+/g, " ")
        .trim();
    throw Object.assign(new Error(`${raw.slice(0, 240) || fallback} (HTTP ${response.status})`), {
        status: response.status,
    });
}

export async function postStatementForm(form, fallback) {
    const data = await apiRequest(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: { "X-Requested-With": "XMLHttpRequest" },
    }, fallback);
    if (data.ok !== true) throw new Error(data.message || fallback);
    return data;
}
function csrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.content || "";
}
export async function apiRequest(url, options = {}, fallback = "İşlem tamamlanamadı.") {
    const headers = new Headers(options.headers || {});
    if (options.method && options.method.toUpperCase() !== "GET") headers.set("X-CSRF-Token", csrfToken());
    const response = await fetch(url, { ...options, headers });
    if (response.status === 401) {
        window.location.assign("/login");
        const error = new Error("Oturum sona erdi.");
        error.code = "AUTH_REQUIRED";
        throw error;
    }
    return readApiResponse(response, fallback);
}

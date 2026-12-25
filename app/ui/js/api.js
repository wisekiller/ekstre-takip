async function readApiResponse(response, fallback) {
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
        const data = await response.json().catch(() => ({}));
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
    const raw = (await response.text().catch(() => ""))
        .replace(/<[^>]*>/g, " ")
        .replace(/\s+/g, " ")
        .trim();
    if (!response.ok) throw new Error(`${raw.slice(0, 240) || fallback} (HTTP ${response.status})`);
    return {};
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

import { apiRequest } from "../api.js";

const JOB_WATCH_MS = 30 * 60 * 1000;
const JOB_POLL_MS = 1000;
const DEFERRED_POLL_MIN_MS = 4000;
const DEFERRED_POLL_MAX_MS = 30000;

function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}
function deferredJobLabel(status) {
    const count = Number(status.attempts);
    const limit = Number(status.max_attempts);
    const attempt = count > 0 ? (limit >= count ? ` (${count}/${limit})` : ` (${count}. deneme)`) : "";
    const timeZone = document.body.dataset.appTimezone || undefined;
    const next =
        Number(status.next_attempt) > 0
            ? new Date(Number(status.next_attempt) * 1000).toLocaleTimeString("tr-TR", {
                  hour: "2-digit",
                  minute: "2-digit",
                  timeZone,
              })
            : "birazdan";
    return `Tekrar denenecek: ${next}${attempt}`;
}
function renderDeferredJobStatus(container, status) {
    if (!container) return;
    visibleJobStageStartedAt.delete(container);
    const wrapper = document.createElement("div");
    wrapper.className = "d-flex align-items-start gap-3 py-3";
    const spinner = document.createElement("div");
    spinner.className = "spinner-border text-primary flex-shrink-0";
    spinner.setAttribute("role", "status");
    spinner.innerHTML = '<span class="visually-hidden">Bekleniyor...</span>';
    const copy = document.createElement("div");
    const title = document.createElement("div");
    title.className = "fw-bold text-light mb-1";
    title.textContent = deferredJobLabel(status);
    const detail = document.createElement("div");
    detail.className = "text-muted small";
    detail.textContent = status.error || "Geçici hata nedeniyle işlem yeniden denenecek.";
    copy.append(title, detail);
    wrapper.append(spinner, copy);
    container.replaceChildren(wrapper);
}
const visibleJobStageStartedAt = new WeakMap();
function renderJobProgress(container, status, options = {}) {
    if (!container) return;
    const progress = status?.result?.progress;
    const message =
        progress?.message ||
        (status?.status === "queued"
            ? options.queuedMessage || "İşlem sırasını bekliyor..."
            : options.preparingMessage || "İşlem hazırlanıyor...");
    const current = Number(progress?.current);
    const total = Number(progress?.total);
    const hasTotal = Number.isFinite(current) && Number.isFinite(total) && total > 0;
    const percent = hasTotal ? Math.min(100, Math.max(0, (current / total) * 100)) : 0;
    const stageKey = progress?.stage || null;
    let stageStarted = 0;
    if (!stageKey) visibleJobStageStartedAt.delete(container);
    else {
        const current = visibleJobStageStartedAt.get(container);
        if (!current || current.stage !== stageKey || current.jobId !== status.jobId || current.attempts !== status.attempts) {
            stageStarted = Date.now();
            visibleJobStageStartedAt.set(container, { stage: stageKey, jobId: status.jobId, attempts: status.attempts, startedAt: stageStarted });
        } else stageStarted = current.startedAt;
    }
    const elapsed = stageStarted > 0 ? Math.max(0, Math.floor((Date.now() - stageStarted) / 1000)) : 0;
    const wrapper = document.createElement("div");
    wrapper.className = "py-3";
    const row = document.createElement("div");
    row.className = "d-flex align-items-center gap-3";
    const spinner = document.createElement("div");
    spinner.className = "spinner-border text-primary flex-shrink-0";
    spinner.setAttribute("role", "status");
    spinner.style.width = "2.2rem";
    spinner.style.height = "2.2rem";
    const hidden = document.createElement("span");
    hidden.className = "visually-hidden";
    hidden.textContent = "Taranıyor...";
    spinner.appendChild(hidden);
    const copy = document.createElement("div");
    copy.className = "flex-grow-1";
    const title = document.createElement("div");
    title.className = "fw-bold text-light mb-1";
    title.textContent = message;
    const detail = document.createElement("div");
    detail.className = "text-muted small";
    const itemCount = hasTotal
        ? `${current} / ${total}${options.itemLabel ? ` ${options.itemLabel}` : ""} · `
        : "";
    detail.textContent =
        stageStarted > 0
            ? `${itemCount}Bu aşama ${elapsed} saniyedir sürüyor.`
            : "İşlem sürerken bu ekran otomatik güncellenir.";
    copy.append(title, detail);
    row.append(spinner, copy);
    wrapper.appendChild(row);
    if (hasTotal) {
        const track = document.createElement("div");
        track.className = "progress mt-3";
        track.style.height = "6px";
        track.setAttribute("role", "progressbar");
        track.setAttribute("aria-valuenow", String(Math.round(percent)));
        track.setAttribute("aria-valuemin", "0");
        track.setAttribute("aria-valuemax", "100");
        const bar = document.createElement("div");
        bar.className = "progress-bar progress-bar-striped progress-bar-animated";
        bar.style.width = `${percent}%`;
        track.appendChild(bar);
        wrapper.appendChild(track);
    }
    container.replaceChildren(wrapper);
}
function renderMailScanProgress(container, status) {
    renderJobProgress(container, status, {
        queuedMessage: "Tarama sırasını bekliyor...",
        preparingMessage: "Mail taraması hazırlanıyor...",
        itemLabel: "e-posta",
    });
}
function appendElapsedTime(container, startedAt) {
    if (!container) return;
    const seconds = Math.max(0.1, (performance.now() - startedAt) / 1000);
    const elapsed = document.createElement("div");
    elapsed.className = "job-elapsed-time";
    elapsed.innerHTML = `<i class="bi bi-clock" aria-hidden="true"></i><span>Toplam işlem süresi: <strong>${seconds.toLocaleString("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} saniye</strong></span>`;
    container.appendChild(elapsed);
}
function createCompletionButton(id, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.id = id;
    button.className = "btn btn-modal-submit";
    button.innerHTML = '<i class="bi bi-check2 me-1"></i>Tamam';
    button.addEventListener("click", onClick);
    return button;
}
function formatDateDisplay(value) {
    const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
    return match ? `${match[3]}.${match[2]}.${match[1]}` : String(value || "");
}
function statementLocation(item) {
    if (item.needs_review) return "Kontrol gerekli";
    const match = String(item.statement_date || "").match(/^(\d{4})-(\d{2})-/);
    if (!match) return "Kontrol gerekli";
    const month = new Intl.DateTimeFormat("tr-TR", { month: "long", timeZone: "UTC" }).format(
        new Date(`${match[1]}-${match[2]}-01T00:00:00Z`),
    );
    return `${match[1]} / ${month.charAt(0).toLocaleUpperCase("tr-TR")}${month.slice(1)}`;
}
const ACTIVE_JOB_STORAGE_KEY = "krediEkstreActiveJob:" + document.body.dataset.account;
let signedOut = false;
function clearActiveJobs() {
    saveJobs([]);
    signedOut = true;
}
function activeJobs() {
    try {
        const saved = JSON.parse(sessionStorage.getItem(ACTIVE_JOB_STORAGE_KEY) || "[]");
        // Önceki sekmeler tek bir iş saklıyordu.
        return (Array.isArray(saved) ? saved : [saved]).filter((job) => job?.jobId);
    } catch {
        return [];
    }
}
function saveJobs(jobs) {
    if (signedOut) return;
    try {
        if (jobs.length) sessionStorage.setItem(ACTIVE_JOB_STORAGE_KEY, JSON.stringify(jobs));
        else sessionStorage.removeItem(ACTIVE_JOB_STORAGE_KEY);
    } catch {
        // Depolama kapalıysa mevcut işlemi takip etmeye devam et.
    }
}
function rememberActiveJob(jobId, kind) {
    saveJobs([...activeJobs().filter((job) => job.jobId !== jobId), { jobId, kind }]);
}
function forgetActiveJob(jobId) {
    saveJobs(activeJobs().filter((job) => job.jobId !== jobId));
}
function jobSummary(result) {
    const items = result?.result_items || [];
    const added = items.filter(item => item.status === "added");
    const skipped = items.filter(item => item.status === "duplicate").length;
    const failed = items.length - added.length - skipped;
    const review = added.filter(item => item.needs_review).length;
    return `Eklenen: ${added.length} · Kontrol bekleyen: ${review} · Atlanan: ${skipped} · Hatalı: ${failed}`;
}

function resumeActiveJobs(report) {
    const jobs = activeJobs();
    for (const { jobId, kind } of jobs) {
        const label = kind === "mail-scan" ? "Mail taraması" : "Ekstre yükleme";
        waitForJob(jobId).then(
            (result) => report(label, null, jobs.length, jobSummary(result)),
            (error) => report(label, error, jobs.length),
        );
    }
}

async function waitForJob(jobId, onStatus = null) {
    const deadline = Date.now() + JOB_WATCH_MS;
    while (Date.now() < deadline) {
        await sleep(JOB_POLL_MS);
        const status = await apiRequest(
            `/jobs/${encodeURIComponent(jobId)}`,
            { method: "GET" },
            "İşlem durumu alınamadı.",
        ).catch((error) => {
            if (error.status === 404 && error.data?.error_code === "JobNotFoundError") forgetActiveJob(jobId);
            throw error;
        });
        if (!status.status) throw new Error("Geçersiz iş durumu yanıtı.");
        if (onStatus) onStatus({ ...status, jobId });
        if (status.status === "done") {
            forgetActiveJob(jobId);
            return status.result || {};
        }
        if (status.status === "cancelled") {
            forgetActiveJob(jobId);
            const error = new Error("İşlem iptal edildi.");
            error.cancelled = true;
            throw error;
        }
        if (status.status === "error") {
            forgetActiveJob(jobId);
            const error = new Error(status.error || "İşlem başarısız oldu.");
            error.jobId = jobId;
            error.canRetry = Boolean(status.can_retry);
            throw error;
        }
        if (status.status === "deferred") {
            const waitUntil = Number(status.next_attempt || 0) * 1000;
            await sleep(Math.min(DEFERRED_POLL_MAX_MS, Math.max(DEFERRED_POLL_MIN_MS, waitUntil - Date.now())));
        }
    }
    const error = new Error("İşlem arka planda sürüyor. Durumu daha sonra kontrol edin.");
    error.code = "JOB_CONTINUES";
    throw error;
}
async function startAndWait(form, onStarted = null, formData = null, onStatus = null) {
    const data = await apiRequest(
        form.action,
        {
            method: "POST",
            body: formData || new FormData(form),
            headers: { "X-Requested-With": "XMLHttpRequest" },
        },
        "İşlem başlatılamadı.",
    );
    const kind = form.action.includes("fetch-mails") ? "mail-scan" : "upload";
    rememberActiveJob(data.job_id, kind);
    if (onStarted) onStarted(data.job_id);
    return waitForJob(data.job_id, onStatus);
}
export function reviewLast(items) {
    return items.toSorted((a, b) => Number(Boolean(a.needs_review)) - Number(Boolean(b.needs_review)));
}

export function missingBankName(name) {
    const bank = (name || "").split(" (*", 1)[0].trim();
    return !bank || /^HATA\s*-|^(Bilinmiyor|Bilinmeyen(?: banka)?|(?:Okunamayan|Sorunlu) ekstre)$/i.test(bank);
}

function reviewLabel() {
    const warning = document.createElement("span");
    warning.className = "scan-review-label";
    warning.innerHTML =
        '<i class="bi bi-exclamation-circle-fill" aria-hidden="true"></i><span>Kontrol gerekli</span>';
    return warning;
}

function renderResultItems(container, resultItems, emptyText) {
    container.replaceChildren();
    if (!resultItems.length) {
        const empty = document.createElement("div");
        empty.className = "scan-empty py-4";
        empty.textContent = emptyText;
        container.appendChild(empty);
        return;
    }
    reviewLast(resultItems).forEach((item) => {
        const isAdded = item.status === "added";
        const needsReview = isAdded && Boolean(item.needs_review);
        const row = document.createElement("div");
        row.className = `scan-list-item result-item${needsReview ? " result-needs-review" : ""}`;
        const heading = document.createElement("div");
        heading.className = "result-item-heading";
        const title = document.createElement("div");
        title.className = "scan-item-title";
        const icon = document.createElement("i");
        icon.className = `bi ${isAdded ? "bi-file-earmark-check-fill text-success" : "bi-exclamation-triangle text-warning"} me-2`;
        const missingName = missingBankName(item.bank_name);
        const uid = item.uid;
        const displayName =
            isAdded && needsReview && missingName && uid
                ? `UID ${uid}`
                : item.bank_name || item.file_name || "Ekstre";
        title.append(icon, document.createTextNode(displayName));
        heading.appendChild(title);
        const meta = document.createElement("div");
        meta.className = "scan-item-meta";
        if (isAdded) {
            meta.textContent = item.statement_date
                ? `Ekstre tarihi: ${formatDateDisplay(item.statement_date)}`
                : "";
            if (needsReview) heading.appendChild(reviewLabel());
            if (needsReview && item.message) {
                const reason = document.createElement("div");
                reason.className = "scan-item-meta mt-1 result-review-reason";
                const htmlFailure = item.source_type === "mail_body";
                reason.textContent = htmlFailure
                    ? `HTML ekstresi işlenemedi. Detaylar için loglara bakın.`
                    : item.message;
                meta.appendChild(reason);
            }
        } else
            meta.textContent = item.message
                ? `• ${item.message}`
                : item.statement_date
                  ? `Ekstre tarihi: ${formatDateDisplay(item.statement_date)}`
                  : "İşlem tamamlanamadı";
        row.append(heading, meta);
        if (isAdded) {
            const location = document.createElement("div");
            location.className = "scan-item-meta mt-1 d-flex align-items-center gap-1";
            location.innerHTML = '<i class="bi bi-folder2-open" aria-hidden="true"></i>';
            const label = document.createElement("span");
            label.textContent = `Eklendiği bölüm: ${statementLocation(item)}`;
            location.appendChild(label);
            row.appendChild(location);
        }
        container.appendChild(row);
    });
}

export {
    resumeActiveJobs,
    clearActiveJobs,
    appendElapsedTime,
    createCompletionButton,
    rememberActiveJob,
    renderDeferredJobStatus,
    renderJobProgress,
    renderMailScanProgress,
    renderResultItems,
    startAndWait,
};

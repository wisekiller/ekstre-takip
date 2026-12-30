import { watchDismissal, finishImport } from "../shared/modals.js";
import { apiRequest } from "../api.js";
import { setButtonLoading, showAppFeedback, showSettingsToast } from "../shared/feedback.js";
import {
    appendElapsedTime,
    rememberActiveJob,
    renderDeferredJobStatus,
    renderJobProgress,
    renderResultItems,
    startAndWait,
} from "./jobs.js";

export function initializeUpload() {
    const uploadForm = document.getElementById("uploadForm");
    if (!uploadForm) return;
    const uploadModal = document.getElementById("uploadModal");
    const submitBtn = document.getElementById("uploadSubmitBtn");
    const cancelBtn = document.getElementById("uploadCancelBtn");
    const abortBtn = document.getElementById("uploadAbortBtn");
    const closeBtn = document.querySelector("#uploadModal .btn-close");
    const picker = document.getElementById("uploadPicker");
    const progressContainer = document.getElementById("uploadProgress");
    const fileInput = document.getElementById("fileInput");
    const uploadFileName = document.getElementById("uploadFileName");
    const dropZone = picker.querySelector(".upload-file-picker");
    const uploadError = document.getElementById("uploadError");
    const hint = document.getElementById("uploadFileHint");
    const emptyHint = hint.textContent;
    const emptyLabel = uploadFileName.textContent;
    const limit = Number(dropZone.dataset.limit);

    function resetFile(error = "") {
        fileInput.value = "";
        submitBtn.disabled = true;
        uploadFileName.textContent = emptyLabel;
        hint.textContent = emptyHint;
        uploadError.textContent = error;
        uploadError.hidden = !error;
        dropZone.classList.remove("has-file", "dragging");
    }

    async function validateFile() {
        submitBtn.disabled = true;
        const file = fileInput.files[0];
        if (!file) return resetFile();
        if (!/\.pdf$/i.test(file.name) || !["", "application/pdf", "application/octet-stream"].includes(file.type)) {
            return resetFile("Yalnızca PDF dosyası yükleyebilirsiniz.");
        }
        if (file.size > limit * 1024 * 1024) return resetFile(`Dosya boyutu ${limit} MB sınırını aşıyor.`);
        try {
            const header = await file.slice(0, 1024).text();
            if (file !== fileInput.files[0]) return;
            if (!header.trimStart().startsWith("%PDF-")) return resetFile("Geçerli bir PDF dosyası seçin.");
        } catch {
            if (file === fileInput.files[0]) resetFile("Dosya okunamadı. Tekrar seçin.");
            return;
        }
        uploadFileName.textContent = file.name;
        hint.textContent = "Dosyayı değiştirmek için tıklayın";
        uploadError.hidden = true;
        uploadError.textContent = "";
        dropZone.classList.add("has-file");
        submitBtn.disabled = false;
    }
    fileInput.addEventListener("change", validateFile);
    dropZone.addEventListener("dragover", (event) => {
        event.preventDefault();
        if (!fileInput.disabled) dropZone.classList.add("dragging");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragging"));
    uploadModal.addEventListener("dragover", (event) => event.preventDefault());
    uploadModal.addEventListener("drop", (event) => {
        event.preventDefault();
        dropZone.classList.remove("dragging");
        if (fileInput.disabled || picker.hidden || !dropZone.contains(event.target)) return;
        const files = event.dataTransfer.files;
        if (files.length !== 1) return resetFile("Her seferinde tek bir PDF dosyası bırakın.");
        fileInput.files = files;
        validateFile();
    });
    const progressMessages = {
        queuedMessage: "Yükleme sırasını bekliyor...",
        preparingMessage: "Ekstre yüklemeye hazırlanıyor...",
    };
    uploadForm.addEventListener("submit", async (event) => {
        event.preventDefault();

        if (submitBtn.disabled || picker.hidden) return;

        const dismissed = watchDismissal(uploadModal);
        uploadModal.focus({ preventScroll: true });

        const uploadData = new FormData(uploadForm);
        fileInput.disabled = true;

        let activeJobId = null;
        const uploadStartedAt = performance.now();
        const hideAbortButton = () => {
            abortBtn.hidden = true;
            abortBtn.style.display = "none";
            abortBtn.onclick = null;
        };
        const showSubmitButton = () => {
            submitBtn.disabled = false;
            submitBtn.style.display = "";
        };
        const renderUploadResult = (items) => {
            renderResultItems(progressContainer, items, "Ekstre işlenemedi.");
            appendElapsedTime(progressContainer, uploadStartedAt);
        };
        const showCompletionButton = () => {
            hideAbortButton();
            showSubmitButton();
            submitBtn.type = "button";
            submitBtn.innerHTML = '<i class="bi bi-check2 me-1"></i><span>Tamam</span>';
            finishImport(progressContainer, submitBtn);
        };
        picker.hidden = true;
        progressContainer.hidden = false;
        renderJobProgress(progressContainer, { status: "queued" }, progressMessages);
        submitBtn.disabled = true;
        submitBtn.style.display = "none";
        closeBtn.style.display = "none";
        cancelBtn.style.display = "none";
        abortBtn.hidden = false;
        abortBtn.style.display = "inline-flex";
        abortBtn.disabled = true;
        abortBtn.innerHTML = '<i class="bi bi-stop-circle me-1"></i><span>Yüklemeyi durdur</span>';
        abortBtn.onclick = async () => {
            if (!activeJobId) return;
            abortBtn.disabled = true;
            abortBtn.innerHTML = '<i class="bi bi-x-circle-fill me-1"></i><span>İptal ediliyor...</span>';
            submitBtn.innerHTML =
                '<i class="bi bi-stop-circle me-1"></i><span>Yükleme durduruluyor...</span>';
            try {
                await apiRequest(
                    `/jobs/${encodeURIComponent(activeJobId)}/cancel`,
                    { method: "POST" },
                    "İşlem iptal edilemedi.",
                );
            } catch {
                if (dismissed()) return;
                abortBtn.disabled = false;
                abortBtn.innerHTML = '<i class="bi bi-stop-circle me-1"></i><span>Yüklemeyi durdur</span>';
                showAppFeedback("İşlem iptal edilemedi. Tekrar deneyin.");
            }
        };
        try {
            const result = await startAndWait(
                uploadForm,
                (jobId) => {
                    activeJobId = jobId;
                    if (!dismissed()) abortBtn.disabled = false;
                },
                uploadData,
                (status) => {
                    if (dismissed()) return;
                    if (status.status === "deferred") {
                        renderDeferredJobStatus(progressContainer, status);
                    } else renderJobProgress(progressContainer, status, progressMessages);
                },
            );
            if (dismissed()) return showSettingsToast("Ekstre yükleme tamamlandı.");
            renderUploadResult(result.result_items || []);
            showCompletionButton();
        } catch (error) {
            if (dismissed()) return showSettingsToast(error.message || "Yükleme tamamlanamadı.", "danger");
            if (error.code === "JOB_CONTINUES") {
                progressContainer.textContent = error.message;
                showSubmitButton();
                submitBtn.type = "button";
                submitBtn.textContent = "İzlemeye devam et";
                submitBtn.onclick = () => window.location.reload();
                closeBtn.style.display = "";
            } else if (error.cancelled) {
                renderUploadResult([{
                    status: "error",
                    bank_name: "İşlem iptal edildi",
                    message: "Yükleme durduruldu. Kayıtlı ekstreler korundu.",
                }]);
                showCompletionButton();
            } else if (error.canRetry && error.jobId) {
                renderUploadResult([{
                    status: "error",
                    bank_name: "Yükleme tamamlanamadı",
                    message: `${error.message} Dosya korunuyor, yeniden deneyebilirsiniz.`,
                }]);
                hideAbortButton();
                cancelBtn.style.display = "";
                closeBtn.style.display = "";
                fileInput.disabled = false;
                showSubmitButton();
                submitBtn.type = "button";
                submitBtn.innerHTML = '<i class="bi bi-arrow-clockwise me-1"></i><span>Yeniden Dene</span>';
                submitBtn.onclick = async () => {
                    setButtonLoading(submitBtn, true, "Kuyruğa alınıyor...");
                    try {
                        await apiRequest(
                            `/jobs/${encodeURIComponent(error.jobId)}/retry`,
                            { method: "POST" },
                            "Yükleme yeniden başlatılamadı.",
                        );
                        rememberActiveJob(error.jobId, "upload");
                        if (dismissed()) return;
                        window.location.reload();
                    } catch (retryError) {
                        if (!dismissed()) setButtonLoading(submitBtn, false);
                        showSettingsToast(retryError.message || "Yükleme yeniden başlatılamadı.", "danger");
                    }
                };
            } else {
                showAppFeedback(error.message || "Ekstre yüklenirken bir hata oluştu.");
                progressContainer.hidden = true;
                progressContainer.replaceChildren();
                picker.hidden = false;
                fileInput.disabled = false;
                showSubmitButton();
                cancelBtn.style.display = "";
                closeBtn.style.display = "";
                hideAbortButton();
                submitBtn.innerHTML = '<i class="bi bi-upload me-1"></i><span>Yükle</span>';
            }
        }
    });
    const resetUploadModal = () => {
        if (fileInput) {
            fileInput.value = "";
            fileInput.disabled = false;
        }
        resetFile();
        if (picker) picker.hidden = false;
        if (progressContainer) {
            progressContainer.hidden = true;
            progressContainer.replaceChildren();
        }
        if (submitBtn) {
            submitBtn.type = "submit";
            submitBtn.disabled = true;
            submitBtn.style.display = "";
            submitBtn.onclick = null;
            submitBtn.innerHTML = '<i class="bi bi-upload me-1"></i><span>Yükle</span>';
            delete submitBtn.dataset.originalHtml;
        }
        if (cancelBtn) cancelBtn.style.display = "";
        if (closeBtn) closeBtn.style.display = "";
        if (abortBtn) {
            abortBtn.hidden = true;
            abortBtn.style.display = "none";
            abortBtn.disabled = false;
            abortBtn.onclick = null;
        }
    };
    uploadModal?.addEventListener("hidden.bs.modal", resetUploadModal);
}

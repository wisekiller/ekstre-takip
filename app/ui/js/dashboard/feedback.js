function showAppFeedback(message,title="İşlem tamamlanamadı",type="error"){
    const modalElement=document.getElementById("appFeedbackModal");
    if(!modalElement)return;
    const titleElement=document.querySelector("#appFeedbackTitle span");
    const icon=document.getElementById("appFeedbackIcon");
    const body=document.getElementById("appFeedbackMessage");
    if(titleElement)titleElement.textContent=title;
    if(body){body.textContent=String(message||"Beklenmeyen bir hata oluştu.");body.classList.toggle("is-success",type==="success")}
    if(icon){icon.className=`bi ${type==="success"?"bi-check-circle text-success":"bi-exclamation-triangle text-warning"} me-2`}
    modalElement.addEventListener("shown.bs.modal",()=>{
        modalElement.style.zIndex="1200";
        const backdrops=document.querySelectorAll(".modal-backdrop");
        if(backdrops.length)backdrops[backdrops.length-1].style.zIndex="1190";
    },{once:true});
    bootstrap.Modal.getOrCreateInstance(modalElement).show();
}

function setButtonLoading(button,loading,label="İşleniyor..."){
    if(!button)return;
    if(loading){if(!button.dataset.originalHtml)button.dataset.originalHtml=button.innerHTML;button.disabled=true;button.innerHTML=`<span class="spinner-border spinner-border-sm" aria-hidden="true"></span><span>${label}</span>`}
    else{button.disabled=false;if(button.dataset.originalHtml){button.innerHTML=button.dataset.originalHtml;delete button.dataset.originalHtml}}
}

function setListMessage(container,message,loading=false,type="neutral"){
    container.replaceChildren();
    const row=document.createElement("div");row.className=type==="error"?"alert alert-danger app-inline-alert mb-0":"scan-empty";
    if(loading)row.innerHTML='<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>';
    else if(type==="error")row.innerHTML='<i class="bi bi-exclamation-circle me-2" aria-hidden="true"></i>';
    row.append(document.createTextNode(message));container.appendChild(row);
}

function showSettingsToast(message,type="success"){
        const settingsToastContainer=document.getElementById("settingsToastContainer");
        if(!settingsToastContainer)return;
        while(settingsToastContainer.children.length>=3)settingsToastContainer.firstElementChild?.remove();
        const toastElement=document.createElement("div");
        toastElement.className=`toast settings-toast ${type==="success"?"is-success":"is-danger"}`;
        toastElement.setAttribute("role","status");toastElement.setAttribute("aria-live","polite");toastElement.setAttribute("aria-atomic","true");
        const header=document.createElement("div");header.className="toast-header";
        const icon=document.createElement("i");icon.className=`bi ${type==="success"?"bi-check-circle-fill":"bi-exclamation-circle-fill"} me-2`;
        const title=document.createElement("strong");title.className="me-auto";title.textContent=type==="success"?"İşlem tamamlandı":"İşlem tamamlanamadı";
        const copy=document.createElement("button");copy.type="button";copy.className="settings-toast-copy";copy.setAttribute("aria-label","Bildirimi kopyala");copy.title="Kopyala";copy.innerHTML='<i class="bi bi-copy"></i>';
        copy.addEventListener("click",async()=>{try{await navigator.clipboard.writeText(message);copy.innerHTML='<i class="bi bi-check2"></i>'}catch{copy.hidden=true}});
        const close=document.createElement("button");close.type="button";close.className="btn-close btn-close-white";close.setAttribute("data-bs-dismiss","toast");close.setAttribute("aria-label","Kapat");
        const body=document.createElement("div");body.className="toast-body";body.textContent=message;
        const progress=document.createElement("div");progress.className="settings-toast-progress";progress.setAttribute("aria-hidden","true");
        header.append(icon,title,copy,close);toastElement.append(header,body,progress);settingsToastContainer.appendChild(toastElement);
        const toast=bootstrap.Toast.getOrCreateInstance(toastElement,{autohide:false});
        const closeTimer=window.setTimeout(()=>toast.hide(),3000);
        toastElement.addEventListener("hidden.bs.toast",()=>{window.clearTimeout(closeTimer);toast.dispose();toastElement.remove()},{once:true});
        toast.show();
    }

export { setButtonLoading, setListMessage, showAppFeedback, showSettingsToast };

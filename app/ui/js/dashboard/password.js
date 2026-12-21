import { apiRequest } from '../api.js';
import { setButtonLoading, showSettingsToast } from './feedback.js';
import { redirectWithFlash } from './navigation.js?v=20261211-6';

export function initializePasswordForm(){
    const newPassInput=document.getElementById("newPassword");
    const confirmPassInput=document.getElementById("confirmPassword");
    function validatePasswords(){
        if(!newPassInput||!confirmPassInput)return;
        const pass=newPassInput.value;
        const confirm=confirmPassInput.value;
        const ruleMin=document.getElementById("ruleMinLength");
        const ruleMinIcon=document.getElementById("ruleMinLengthIcon");
        const ruleMatch=document.getElementById("ruleMatch");
        const ruleMatchIcon=document.getElementById("ruleMatchIcon");
        const minimumLength=Number(document.body.dataset.minPasswordLength)||10;
        if(pass.length>=minimumLength){
            ruleMin.className="password-rule-item valid";
            ruleMinIcon.className="bi bi-check-circle-fill";
        }else{
            ruleMin.className=pass.length>0?"password-rule-item invalid":"password-rule-item";
            ruleMinIcon.className=pass.length>0?"bi bi-x-circle-fill":"bi bi-dash-circle";
        }
        if(confirm.length>0){
            const isValid=pass===confirm;
            ruleMatch.className=`password-rule-item ${isValid?"valid":"invalid"}`;
            ruleMatchIcon.className=`bi bi-${isValid?"check":"x"}-circle-fill`;
        }else{
            ruleMatch.className="password-rule-item";
            ruleMatchIcon.className="bi bi-dash-circle";
        }
    }
    newPassInput?.addEventListener("input",validatePasswords);
    confirmPassInput?.addEventListener("input",validatePasswords);
    const changePasswordForm=document.getElementById("changePasswordForm");
    changePasswordForm?.addEventListener("submit",async event=>{
        event.preventDefault();
        validatePasswords();
        if(!changePasswordForm.checkValidity()){changePasswordForm.reportValidity();return}
        const submitButton=document.getElementById("btnSavePassword");
        setButtonLoading(submitButton,true,"Güncelleniyor...");
        try{
            const data=await apiRequest(changePasswordForm.action,{method:"POST",body:new FormData(changePasswordForm),headers:{"X-Requested-With":"XMLHttpRequest"}},"Şifre güncellenemedi.");
            redirectWithFlash(data.redirect||"/login",data.message||"Şifreniz başarıyla güncellendi.","success",false);
        }catch(error){showSettingsToast(error.message||"Şifre güncellenemedi.","danger");setButtonLoading(submitButton,false)}
    });
    document.querySelectorAll("[data-password-target]").forEach(btn=>{
        const input=document.getElementById(btn.dataset.passwordTarget);
        btn.setAttribute("aria-label","Şifreyi göster");btn.title="Şifreyi göster (Alt+V)";
        input.addEventListener("keydown",event=>{
            if(event.altKey&&event.key.toLowerCase()==="v"){
                event.preventDefault();
                btn.click();
            }
        });
        btn.addEventListener("click",()=>{
            const icon=btn.querySelector("i");
            const isPassword=input.type==="password";
            input.type=isPassword?"text":"password";
            icon.classList.toggle("bi-eye-slash",!isPassword);
            icon.classList.toggle("bi-eye",isPassword);
            const label=isPassword?"Şifreyi gizle":"Şifreyi göster";btn.setAttribute("aria-label",label);btn.title=label+" (Alt+V)";
        });
    });
}

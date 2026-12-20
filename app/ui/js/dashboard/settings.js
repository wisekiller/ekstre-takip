import { initializePasswordForm } from './password.js';
import { initializeBankPicker, disposeBankPickers } from './bank_picker.js?v=3';
import { apiRequest } from '../api.js';
import { setButtonLoading, setListMessage, showAppFeedback, showSettingsToast } from './feedback.js';
import { APP_FLASH_STORAGE_KEY, redirectWithFlash } from './navigation.js';

export function initializeSettings({ closeTelegramChat, setupTooltips, loadDiskUsage }){
    const settingsModal=document.getElementById("settingsModal");
    const settingsModalInstance=settingsModal?bootstrap.Modal.getOrCreateInstance(settingsModal,{focus:false}):null;
    const openCardBankSettingsBtn=document.getElementById("openCardBankSettingsBtn");
    const cardBankSettingsModalElement=document.getElementById("cardBankSettingsModal");
    const cardBankSettingsModal=cardBankSettingsModalElement?bootstrap.Modal.getOrCreateInstance(cardBankSettingsModalElement,{focus:false}):null;
    const statementSettingsToggle=document.getElementById("statementSettingsToggle");
    const statementSettingsModalElement=document.getElementById("statementSettingsModal");
    const statementSettingsModal=statementSettingsModalElement?bootstrap.Modal.getOrCreateInstance(statementSettingsModalElement,{focus:false}):null;
    const statementSettingsList=document.getElementById("statementSettingsList");
    const deleteStatementsBtn=document.getElementById("deleteStatementsBtn");
    const saveStatementsBtn=document.getElementById("saveStatementsBtn");
    const statementSaveModalElement=document.getElementById("statementSaveModal");
    const statementSaveModal=statementSaveModalElement?bootstrap.Modal.getOrCreateInstance(statementSaveModalElement):null;
    const statementSaveSummary=document.getElementById("statementSaveSummary");
    const confirmStatementSaveBtn=document.getElementById("confirmStatementSaveBtn");
    const statementDeleteModalElement=document.getElementById("statementDeleteModal");
    const statementDeleteModal=statementDeleteModalElement?bootstrap.Modal.getOrCreateInstance(statementDeleteModalElement):null;
    const statementDeleteSummary=document.getElementById("statementDeleteSummary");
    const confirmStatementDeleteBtn=document.getElementById("confirmStatementDeleteBtn");
    const statisticsLoading=document.getElementById("statisticsLoading");
    const statisticsContent=document.getElementById("statisticsContent");
    const statisticsError=document.getElementById("statisticsError");
    const cardBankNameList=document.getElementById("cardBankNameList");
    const cardBankPagination=document.getElementById("cardBankPagination");
    const deleteCardBankNamesBtn=document.getElementById("deleteCardBankNamesBtn");
    const settingsDeleteModalElement=document.getElementById("settingsDeleteModal");
    const settingsDeleteModal=settingsDeleteModalElement?bootstrap.Modal.getOrCreateInstance(settingsDeleteModalElement):null;
    const confirmSettingsDeleteBtn=document.getElementById("confirmSettingsDeleteBtn");
    const settingsDeleteSummary=document.getElementById("settingsDeleteSummary");
    const saveAccountSettingsBtn=document.getElementById("saveAccountSettingsBtn");
    const telegramChatEnabledSetting=document.getElementById("telegramChatEnabledSetting");
    const telegramNotificationsEnabledSetting=document.getElementById("telegramNotificationsEnabledSetting");
    const parameterSettingsLoading=document.getElementById("parameterSettingsLoading");
    const parameterSettingsContent=document.getElementById("parameterSettingsContent");
    const parameterSettingsError=document.getElementById("parameterSettingsError");
    const editableParameterList=document.getElementById("editableParameterList");
    const readonlyParameterList=document.getElementById("readonlyParameterList");
    const saveParameterSettingsBtn=document.getElementById("saveParameterSettingsBtn");
    const parameterSettingsConfirmModalElement=document.getElementById("parameterSettingsConfirmModal");
    const parameterSettingsConfirmModal=parameterSettingsConfirmModalElement?bootstrap.Modal.getOrCreateInstance(parameterSettingsConfirmModalElement,{focus:false}):null;
    const parameterSettingsConfirmSummary=document.getElementById("parameterSettingsConfirmSummary");
    const confirmParameterSettingsBtn=document.getElementById("confirmParameterSettingsBtn");
    const failedNotificationsToggle=document.getElementById("failedNotificationsToggle");
    const failedNotificationsModalElement=document.getElementById("failedNotificationsModal");
    const failedNotificationsModal=failedNotificationsModalElement?bootstrap.Modal.getOrCreateInstance(failedNotificationsModalElement,{focus:false}):null;
    const failedNotificationsList=document.getElementById("failedNotificationsList");
    const failedNotificationsPagination=document.getElementById("failedNotificationsPagination");
    const failedSelectedCount=document.getElementById("failedSelectedCount");
    const retryFailedNotificationsBtn=document.getElementById("retryFailedNotificationsBtn");
    const deleteFailedNotificationsBtn=document.getElementById("deleteFailedNotificationsBtn");
    const failedNotificationDeleteModalElement=document.getElementById("failedNotificationDeleteModal");
    const failedNotificationDeleteModal=failedNotificationDeleteModalElement?bootstrap.Modal.getOrCreateInstance(failedNotificationDeleteModalElement):null;
    const confirmFailedNotificationDeleteBtn=document.getElementById("confirmFailedNotificationDeleteBtn");
    const settingsTabs=Array.from(document.querySelectorAll("[data-settings-tab]"));
    const settingsPanels=Array.from(document.querySelectorAll("[data-settings-panel]"));
    const statementPagination=document.getElementById("statementPagination");
    const selectedCardMappings=new Set();
    let cardMappingItems=[];
    let currentSettingsSort="id";
    let currentSettingsDirection="desc";
    let currentCardPage=1;
    let cardMappingsLoaded=false;
    let currentStatementSort="id";
    let currentStatementDirection="desc";
    let currentStatementPage=1;
    let statementSettingsLoaded=false;
    let statementItems=[];
    const selectedStatements=new Set();
    const pendingStatementChanges=new Map();
    let savedTelegramChatEnabled=Boolean(telegramChatEnabledSetting?.checked);
    let savedTelegramNotificationsEnabled=Boolean(telegramNotificationsEnabledSetting?.checked);
    const updateTelegramSaveButton=()=>{
        saveAccountSettingsBtn.disabled=telegramChatEnabledSetting.checked===savedTelegramChatEnabled &&
            telegramNotificationsEnabledSetting.checked===savedTelegramNotificationsEnabled;
    };
    let parameterSettingsLoaded=false;
    let savedParameterValues={};
    let parameterLabels={};
    let pendingParameterBody=null;
    const selectedFailedNotifications=new Set();
    let failedNotificationKeys=[];
    let currentFailedPage=1;
    let failedSelectAllCheckbox=null;
    let failedNotificationsLoaded=false;
    const updateCardDeleteButton=()=>{if(deleteCardBankNamesBtn)deleteCardBankNamesBtn.disabled=selectedCardMappings.size===0};
    const updateStatementButtons=()=>{if(deleteStatementsBtn)deleteStatementsBtn.disabled=selectedStatements.size===0;if(saveStatementsBtn)saveStatementsBtn.disabled=pendingStatementChanges.size===0};
    const createSettingsPagination=(data,onPage)=>{
        const page=Number(data.page)||1,pages=Number(data.pages)||1,total=Number(data.total)||0;
        const footer=document.createElement("div");footer.className="settings-pagination";
        const info=document.createElement("span");info.className="settings-pagination-info";info.textContent=`${total.toLocaleString("tr-TR")} kayıt · ${page}/${pages}`;
        const controls=document.createElement("div");controls.className="settings-pagination-controls";
        const addButton=(label,target,disabled=false,active=false,ariaLabel="")=>{const button=document.createElement("button");button.type="button";button.className=`settings-page-button${active?" active":""}`;button.innerHTML=label;button.disabled=disabled;if(ariaLabel)button.setAttribute("aria-label",ariaLabel);button.addEventListener("click",()=>onPage(target));controls.appendChild(button)};
        addButton('<i class="bi bi-chevron-left"></i>',page-1,page<=1,false,"Önceki sayfa");
        const start=Math.max(1,Math.min(page-2,pages-4)),end=Math.min(pages,start+4);
        if(start>1){addButton("1",1);if(start>2){const dots=document.createElement("span");dots.className="settings-page-dots";dots.textContent="…";controls.appendChild(dots)}}
        for(let number=start;number<=end;number++)addButton(String(number),number,false,number===page,`${number}. sayfa`);
        if(end<pages){if(end<pages-1){const dots=document.createElement("span");dots.className="settings-page-dots";dots.textContent="…";controls.appendChild(dots)}addButton(String(pages),pages)}
        addButton('<i class="bi bi-chevron-right"></i>',page+1,page>=pages,false,"Sonraki sayfa");
        footer.append(info,controls);return footer;
    };
    try{
        const flash=JSON.parse(sessionStorage.getItem(APP_FLASH_STORAGE_KEY)||"null");
        sessionStorage.removeItem(APP_FLASH_STORAGE_KEY);
        if(flash?.message)showSettingsToast(flash.message,flash.type||"success");
    }catch{sessionStorage.removeItem(APP_FLASH_STORAGE_KEY)}
    const SETTINGS_PAGE_SIZE=10;
    const sortCachedSettingsItems=(items,sortBy,direction)=>[...items].sort((left,right)=>{
        let result=0;
        if(sortBy==="id")result=(Number(left.id)||0)-(Number(right.id)||0);
        else if(sortBy==="bank")result=String(left.bank_name||"").localeCompare(String(right.bank_name||""),"tr",{sensitivity:"base",numeric:true});
        else result=String(left.card_last_4||"").localeCompare(String(right.card_last_4||""),"tr",{numeric:true});
        if(result===0)result=(Number(left.id)||0)-(Number(right.id)||0);
        return direction==="asc"?result:-result;
    });
    const cachedPageData=(items,page)=>{const total=items.length,pages=Math.max(1,Math.ceil(total/SETTINGS_PAGE_SIZE)),safePage=Math.min(Math.max(1,page),pages);return{page:safePage,pages,total,items:items.slice((safePage-1)*SETTINGS_PAGE_SIZE,safePage*SETTINGS_PAGE_SIZE)}};
    function renderCardBankNames(){
        if(!cardBankNameList)return;
        cardBankNameList.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(element=>bootstrap.Tooltip.getInstance(element)?.dispose());
        cardBankNameList.replaceChildren();if(cardBankPagination)cardBankPagination.replaceChildren();
        const sorted=sortCachedSettingsItems(cardMappingItems,currentSettingsSort,currentSettingsDirection);const data=cachedPageData(sorted,currentCardPage);currentCardPage=data.page;
        if(!data.total){setListMessage(cardBankNameList,"Kayıtlı kart-banka eşlemesi bulunmuyor.");return}
        const table=document.createElement("div");table.className="settings-mapping-table";
        data.items.forEach(item=>{
                const row=document.createElement("div");row.className="settings-mapping-row";
                const checkbox=document.createElement("input");checkbox.type="checkbox";checkbox.value=item.id;checkbox.className="form-check-input";checkbox.setAttribute("aria-label",`${item.bank_name} •••• ${item.card_last_4} eşlemesini seç`);
                checkbox.checked=selectedCardMappings.has(item.id);row.classList.toggle("selected",checkbox.checked);
                checkbox.addEventListener("change",()=>{checkbox.checked?selectedCardMappings.add(item.id):selectedCardMappings.delete(item.id);row.classList.toggle("selected",checkbox.checked);updateCardDeleteButton()});
                row.addEventListener("click",event=>{if(checkbox.disabled||event.target.closest("button,input,.settings-bank-editor"))return;checkbox.checked=!checkbox.checked;checkbox.dispatchEvent(new Event("change"))});
                const recordId=document.createElement("span");recordId.className="settings-record-id";recordId.textContent=`#${item.id}`;
                const bankCell=document.createElement("div");bankCell.className="settings-bank-cell";
                const bank=document.createElement("span");bank.className="settings-bank-name";bank.textContent=item.bank_name;
                bankCell.append(bank);
                const card=document.createElement("span");card.className="settings-card-number";card.textContent=`•••• ${item.card_last_4}`;
                const status=document.createElement("span");
                status.className="badge card-tracking-status";
                status.dataset.status=item.status;
                status.textContent=item.status==="active"?"Açık":"Kapalı";
                const closedDate=document.createElement("span");
                closedDate.className="card-tracking-date";
                if(item.closed_date){
                    const label=document.createElement("span");
                    label.className="visually-hidden";
                    label.textContent="Kapanış zamanı: ";
                    closedDate.append(label,item.closed_date);
                }
                const tracking=document.createElement("div");
                tracking.className="card-tracking-details";
                tracking.append(status,closedDate);
                row.append(checkbox,recordId,bankCell,card,tracking);table.appendChild(row);
        });cardBankNameList.appendChild(table);cardBankPagination?.appendChild(createSettingsPagination(data,page=>{currentCardPage=page;renderCardBankNames()}));
        setupTooltips(table);
    }
    async function loadCardBankNames(){
        setListMessage(cardBankNameList,"Kart eşlemeleri yükleniyor...",true);if(cardBankPagination)cardBankPagination.replaceChildren();selectedCardMappings.clear();updateCardDeleteButton();
        try{const data=await apiRequest("/settings/card-bank-names?sort_by=id&direction=desc&all_records=true",{method:"GET",csrf:false},"Ayarlar yüklenemedi.");cardMappingItems=data.items||[];currentCardPage=1;renderCardBankNames();return true}
        catch(error){setListMessage(cardBankNameList,error.message||"Ayarlar yüklenemedi.",false,"error");return false}
    }
    function disposeStatementEditors(){
        if(!statementSettingsList)return;
        disposeBankPickers(statementSettingsList);
        statementSettingsList.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(el=>bootstrap.Tooltip.getInstance(el)?.dispose());
    }
    function renderStatementSettings(){
        if(!statementSettingsList)return;
        disposeStatementEditors();
        statementSettingsList.replaceChildren();if(statementPagination)statementPagination.replaceChildren();
        const sorted=sortCachedSettingsItems(statementItems,currentStatementSort,currentStatementDirection);const data=cachedPageData(sorted,currentStatementPage);currentStatementPage=data.page;
        if(!data.total){setListMessage(statementSettingsList,"Kayıtlı ekstre bulunmuyor.");return}
        data.items.forEach(item=>{
            const row=document.createElement("div");row.className="settings-statement-row";
            const pendingChange=pendingStatementChanges.get(item.id);if(pendingChange)row.classList.add("has-pending-change");
            const checkbox=document.createElement("input");checkbox.type="checkbox";checkbox.className="form-check-input";checkbox.value=String(item.id);checkbox.setAttribute("aria-label",`#${item.id} numaralı ekstreyi seç`);checkbox.checked=selectedStatements.has(item.id);row.classList.toggle("selected",checkbox.checked);
            checkbox.addEventListener("change",()=>{checkbox.checked?selectedStatements.add(item.id):selectedStatements.delete(item.id);row.classList.toggle("selected",checkbox.checked);updateStatementButtons()});
            row.addEventListener("click",event=>{if(checkbox.disabled||event.target.closest("button,input,.settings-bank-editor"))return;checkbox.checked=!checkbox.checked;checkbox.dispatchEvent(new Event("change"))});
            const recordId=document.createElement("span");recordId.className="settings-record-id";recordId.textContent=`#${item.id}`;
            const bankCell=document.createElement("div");bankCell.className="settings-bank-cell";
            const originalBank=(item.bank_name||"-").split(" (*",1)[0];
            const bank=document.createElement("span");bank.className="settings-bank-name";bank.textContent=pendingChange?.bank_name||item.bank_name||"-";bank.title=bank.textContent;
            const changedBadge=document.createElement("span");changedBadge.className="settings-changed-badge";changedBadge.innerHTML='<i class="bi bi-pencil-fill"></i> Düzenlendi';changedBadge.hidden=!pendingChange;bankCell.append(bank,changedBadge);
            const card=document.createElement("span");card.className="settings-card-number";card.textContent=item.card_last_4&&item.card_last_4!=="-"?`•••• ${item.card_last_4}`:"-";
            const edit=document.createElement("button");edit.type="button";edit.className="settings-mapping-edit";edit.setAttribute("aria-label",`#${item.id} banka adını düzenle`);edit.setAttribute("data-bs-toggle","tooltip");edit.setAttribute("data-bs-title","Banka adını düzenle");edit.innerHTML='<i class="bi bi-pencil"></i>';
            edit.addEventListener("click",()=>{
                bootstrap.Tooltip.getInstance(edit)?.hide();
                edit.hidden=true;checkbox.disabled=true;
                const editor=document.createElement("div");editor.className="settings-bank-editor";
                const fields=document.createElement("div");
                fields.className="review-bank-fields";
                fields.append(document.getElementById("statementBankFields").content.cloneNode(true));
                const draft=pendingStatementChanges.get(item.id);
                const {bank:input,toggle}=initializeBankPicker(fields,{
                    id:"statement-bank-"+item.id,
                    selection:draft?.bank_name||item.bank_option||""
                });
                const save=document.createElement("button");save.type="button";save.className="settings-inline-action save";save.setAttribute("aria-label","Düzenlemeyi uygula");save.innerHTML='<i class="bi bi-check-lg"></i>';
                const cancel=document.createElement("button");cancel.type="button";cancel.className="settings-inline-action cancel";cancel.setAttribute("aria-label","Düzenlemeyi iptal et");cancel.innerHTML='<i class="bi bi-x-lg"></i>';
                const closeEditor=()=>{disposeBankPickers(editor);editor.remove();bank.hidden=false;changedBadge.hidden=!pendingStatementChanges.has(item.id);edit.hidden=false;checkbox.disabled=false};
                const cancelEditor=()=>{pendingStatementChanges.delete(item.id);row.classList.remove("has-pending-change");bank.textContent=item.bank_name||"-";changedBadge.hidden=true;updateStatementButtons();closeEditor()};
                const applyDraft=()=>{
                    const bankName=input.value;
                    if(!bankName){
                        toggle.classList.add("is-invalid");
                        toggle.setAttribute("aria-invalid","true");
                        toggle.focus();
                        return;
                    }
                    if(bankName===originalBank){
                        pendingStatementChanges.delete(item.id);
                        row.classList.remove("has-pending-change");
                        bank.textContent=item.bank_name||"-";
                    }else{
                        pendingStatementChanges.set(item.id,{id:item.id,old_name:item.bank_name,bank_name:bankName});
                        row.classList.add("has-pending-change");
                        bank.textContent=bankName;
                    }
                    bank.title=bank.textContent;
                    updateStatementButtons();
                    closeEditor();
                };
                save.addEventListener("click",applyDraft);
                cancel.addEventListener("click",cancelEditor);
                fields.addEventListener("keydown",event=>{
                    if(toggle.classList.contains("show"))return;
                    if(event.key==="Escape"){event.preventDefault();event.stopPropagation();cancelEditor()}
                });
                bank.hidden=true;changedBadge.hidden=true;editor.append(fields,save,cancel);bankCell.appendChild(editor);toggle.focus();
            });
            row.append(checkbox,recordId,bankCell,card,edit);statementSettingsList.appendChild(row);
        });
        statementPagination?.appendChild(createSettingsPagination(data,page=>{currentStatementPage=page;renderStatementSettings()}));
        setupTooltips(statementSettingsList);
    }
    async function loadStatementSettings(){
        if(!statementSettingsList)return false;
        disposeStatementEditors();
        setListMessage(statementSettingsList,"Ekstre kayıtları yükleniyor...",true);if(statementPagination)statementPagination.replaceChildren();selectedStatements.clear();updateStatementButtons();
        try{
            const data=await apiRequest("/settings/statements?sort_by=id&direction=desc&all_records=true",{method:"GET",csrf:false},"Ekstre kayıtları alınamadı.");statementItems=data.items||[];currentStatementPage=1;renderStatementSettings();return true;
        }catch(error){setListMessage(statementSettingsList,error.message||"Ekstre kayıtları alınamadı.",false,"error");return false}
    }
    async function loadStatistics(){
        if(!statisticsContent||!statisticsLoading||!statisticsError)return;
        statisticsLoading.hidden=false;statisticsContent.hidden=true;statisticsError.hidden=true;
        try{
            const data=await apiRequest("/settings/statistics",{method:"GET",csrf:false},"İstatistikler alınamadı.");
            statisticsContent.replaceChildren();
            const summary=document.createElement("div");summary.className="statistics-summary";
            const failedLogin=data.last_failed_login;const loginCard=document.createElement("div");loginCard.className="statistics-card failed-login";
            const loginIcon=document.createElement("span");loginIcon.className="statistics-icon";loginIcon.innerHTML='<i class="bi bi-shield-x"></i>';
            const loginCopy=document.createElement("span");const loginLabel=document.createElement("small");loginLabel.textContent="Son Başarısız Giriş";const loginTime=document.createElement("strong");loginTime.textContent=failedLogin?.attempted_at||"Kayıt yok";const loginMeta=document.createElement("em");loginMeta.textContent=failedLogin?`Kullanıcı: ${failedLogin.username} · IP: ${failedLogin.client_ip}`:"Başarısız giriş denemesi bulunmuyor.";loginCopy.append(loginLabel,loginTime,loginMeta);loginCard.append(loginIcon,loginCopy);summary.appendChild(loginCard);
            [["bi-files","İşlenmiş ekstreler",data.total||0,"Eksik verili kayıtlar hariç"],["bi-exclamation-triangle","Eksik Veri",data.review_required||0,"Ayrı kontrol edilmesi gereken kayıtlar"]].forEach(([icon,label,value,note],index)=>{const card=document.createElement("div");card.className=`statistics-card${index?" review":""}`;card.innerHTML=`<span class="statistics-icon"><i class="bi ${icon}"></i></span><span><small>${label}</small><strong>${value}</strong><em>${note}</em></span>`;summary.appendChild(card)});
            const years=document.createElement("div");years.className="statistics-years";
            const heading=document.createElement("div");heading.className="statistics-years-heading";heading.innerHTML='<strong>Yıllara göre ekstreler</strong><span>Eksik verili kayıtlar hariç</span>';years.appendChild(heading);
            const maxTotal=Math.max(1,...(data.years||[]).map(item=>Number(item.total)||0));
            (data.years||[]).forEach(item=>{const row=document.createElement("div");row.className="statistics-year-row";row.innerHTML=`<strong>${item.year}</strong><span class="statistics-year-bar"><i style="width:${(Number(item.total)||0)/maxTotal*100}%"></i></span><b>${item.total}</b>`;years.appendChild(row)});
            if(!(data.years||[]).length){const empty=document.createElement("div");empty.className="scan-empty";empty.textContent="İstatistik oluşturulabilecek ekstre bulunmuyor.";years.appendChild(empty)}
            statisticsContent.append(summary,years);statisticsLoading.hidden=true;statisticsContent.hidden=false;
        }catch(error){statisticsLoading.hidden=true;statisticsError.textContent=error.message||"İstatistikler alınamadı.";statisticsError.hidden=false}
    }
    const parameterFieldNames={PDF_MAX_PAGES:"pdf_max_pages",MAIL_SCAN_TIME:"mail_scan_time",DUE_REMINDER_TIME:"due_reminder_time",DELAYED_MAIL_NOTIFICATION_TIME:"delayed_mail_notification_time"};
    const closeParameterTimePickers=except=>document.querySelectorAll(".parameter-time-panel").forEach(panel=>{if(panel!==except){panel.hidden=true;panel.parentElement?.querySelector(".parameter-time-control")?.setAttribute("aria-expanded","false")}});
    document.addEventListener("pointerdown",event=>{if(!event.target.closest(".parameter-time-control-wrap"))closeParameterTimePickers()});
    const updateParameterSaveButton=()=>{
        if(!saveParameterSettingsBtn)return;
        saveParameterSettingsBtn.disabled=!Array.from(editableParameterList?.querySelectorAll("[data-parameter-key]")||[]).some(input=>input.value!==savedParameterValues[input.dataset.parameterKey]);
    };
    const appendDefaultNote=(container,value)=>{
        if(value==null || value==="")return;
        const note=document.createElement("em");
        note.textContent=`Varsayılan: ${value}`;
        container.append(note);
    };
    const renderParameterSettings=data=>{
        editableParameterList.replaceChildren();readonlyParameterList?.replaceChildren();savedParameterValues={};parameterLabels={};
        (data.editable||[]).forEach(item=>{
            savedParameterValues[item.key]=item.value;
            parameterLabels[item.key]=item.label;
            const row=document.createElement("div");row.className="parameter-row editable";
            const copy=document.createElement("span");copy.className="parameter-copy";
            const title=document.createElement("strong");title.textContent=item.label;
            const description=document.createElement("small");description.textContent=item.description;
            copy.append(title,description);
            const controlWrap=document.createElement("div");controlWrap.className=item.type==="number"?"parameter-number-control-wrap":"parameter-time-control-wrap";
            if(item.type==="number"){
                const input=document.createElement("input");input.type="number";input.required=true;input.className="form-control parameter-number-control";input.min="1";input.step="1";input.value=item.value;input.dataset.parameterKey=item.key;input.setAttribute("aria-label",item.label);
                input.addEventListener("input",updateParameterSaveButton);
                controlWrap.append(input);
                appendDefaultNote(controlWrap,item.default);
                row.append(copy,controlWrap);editableParameterList.appendChild(row);return;
            }
            const input=document.createElement("button");input.type="button";input.className="parameter-time-control";input.value=item.value;input.dataset.parameterKey=item.key;input.setAttribute("aria-label",`${item.label}: ${item.value}`);input.setAttribute("aria-expanded","false");
            const timeText=document.createElement("span");timeText.textContent=item.value;
            const clockIcon=document.createElement("i");clockIcon.className="bi bi-clock";clockIcon.setAttribute("aria-hidden","true");input.append(timeText,clockIcon);
            const panel=document.createElement("div");panel.className="parameter-time-panel";panel.hidden=true;
            let selectedHour=item.value.split(":")[0];
            const makeColumn=(limit,type)=>{const column=document.createElement("div");column.className="parameter-time-column";column.setAttribute("aria-label",type==="hour"?"Saat":"Dakika");for(let number=0;number<=limit;number++){const value=String(number).padStart(2,"0");const option=document.createElement("button");option.type="button";option.textContent=value;option.className="parameter-time-option";if((type==="hour"?selectedHour:item.value.split(":")[1])===value)option.classList.add("selected");option.addEventListener("click",()=>{column.querySelectorAll(".selected").forEach(item=>item.classList.remove("selected"));option.classList.add("selected");if(type==="hour"){selectedHour=value;return}input.value=`${selectedHour}:${value}`;timeText.textContent=input.value;input.setAttribute("aria-label",`${item.label}: ${input.value}`);panel.hidden=true;input.setAttribute("aria-expanded","false");updateParameterSaveButton()});column.appendChild(option)}return column};
            panel.append(makeColumn(23,"hour"),makeColumn(59,"minute"));
            input.addEventListener("click",()=>{const opening=panel.hidden;closeParameterTimePickers(panel);panel.hidden=!opening;input.setAttribute("aria-expanded",String(opening))});
            controlWrap.append(input);
            appendDefaultNote(controlWrap,item.default);
            controlWrap.append(panel);row.append(copy,controlWrap);editableParameterList.appendChild(row);
        });
        (data.readonly||[]).forEach(item=>{
            const row=document.createElement("div");row.className="parameter-row readonly";
            const copy=document.createElement("span");copy.className="parameter-copy";
            const title=document.createElement("strong");title.textContent=item.label;
            copy.append(title);
            appendDefaultNote(copy,item.default);
            const value=document.createElement("span");value.className="parameter-value";value.textContent=item.value;
            row.append(copy,value);readonlyParameterList?.appendChild(row);
        });
        updateParameterSaveButton();
    };
    const loadParameterSettings=async()=>{
        if(parameterSettingsLoaded)return;
        parameterSettingsLoading.hidden=false;parameterSettingsContent.hidden=true;parameterSettingsError.hidden=true;
        try{const data=await apiRequest("/settings/parameters",{method:"GET",csrf:false},"Parametreler yüklenemedi.");renderParameterSettings(data);parameterSettingsLoaded=true;parameterSettingsLoading.hidden=true;parameterSettingsContent.hidden=false}
        catch(error){parameterSettingsLoading.hidden=true;parameterSettingsError.querySelector("span").textContent=error.message||"Parametreler yüklenemedi.";parameterSettingsError.hidden=false}
    };
    document.addEventListener("integrations:updated",()=>{parameterSettingsLoaded=false});
    const activateSettingsTab=async tabName=>{
        settingsTabs.forEach(item=>{const active=item.dataset.settingsTab===tabName;item.classList.toggle("active",active);item.setAttribute("aria-selected",String(active))});
        settingsPanels.forEach(panel=>{panel.hidden=panel.dataset.settingsPanel!==tabName});
        if(tabName==="parameters")await loadParameterSettings();
        if(tabName==="storage")await loadDiskUsage();
        if(tabName==="statistics")await loadStatistics();
    };
    settingsTabs.forEach(button=>button.addEventListener("click",()=>activateSettingsTab(button.dataset.settingsTab)));
    const updateSortButtons=(selector,dataKey,activeSort,direction)=>{
        document.querySelectorAll(selector).forEach(item=>{
            const active=item.dataset[dataKey]===activeSort;
            item.classList.toggle("active",active);item.setAttribute("aria-selected",String(active));item.setAttribute("aria-sort",active?(direction==="asc"?"ascending":"descending"):"none");
            const icon=item.querySelector(".sort-icon");if(icon)icon.className=`bi ${active?(direction==="asc"?"bi-arrow-up":"bi-arrow-down"):"bi-arrow-down-up"} sort-icon`;
            item.title=active?`${direction==="asc"?"Artan":"Azalan"} sıralama · yönü değiştirmek için tekrar tıklayın`:"Bu sütuna göre sırala";
        });
    };
    updateSortButtons("[data-settings-sort]","settingsSort",currentSettingsSort,currentSettingsDirection);
    updateSortButtons("[data-statement-sort]","statementSort",currentStatementSort,currentStatementDirection);
    document.querySelectorAll("[data-settings-sort]").forEach(button=>button.addEventListener("click",async()=>{
        const nextSort=button.dataset.settingsSort;
        if(nextSort===currentSettingsSort)currentSettingsDirection=currentSettingsDirection==="asc"?"desc":"asc";
        else{currentSettingsSort=nextSort;currentSettingsDirection=nextSort==="id"?"desc":"asc"}
        currentCardPage=1;
        updateSortButtons("[data-settings-sort]","settingsSort",currentSettingsSort,currentSettingsDirection);
        renderCardBankNames();
    }));
    const geminiSetup=document.getElementById("geminiSetup");
    document.addEventListener("integrations:updated",event=>{
        if(geminiSetup)geminiSetup.hidden=event.detail.gemini_ready;
    });
    settingsModal?.addEventListener("show.bs.modal",event=>{
        if(telegramChatEnabledSetting)telegramChatEnabledSetting.checked=savedTelegramChatEnabled;
        if(telegramNotificationsEnabledSetting)telegramNotificationsEnabledSetting.checked=savedTelegramNotificationsEnabled;
        if(saveAccountSettingsBtn)saveAccountSettingsBtn.disabled=true;
        document.querySelectorAll("#parameterSettingsContent .collapse.show").forEach(item=>bootstrap.Collapse.getOrCreateInstance(item,{toggle:false}).hide());
        if(geminiSetup?.contains(event.relatedTarget)){
            settingsModal.querySelector('[data-settings-tab="integrations"]').click();
            return;
        }
        activateSettingsTab(document.body.dataset.passwordError==="true"?"security":"telegram");
    });
    const configureNestedModal=(element,zIndex,backdropZ)=>{
        element?.addEventListener("shown.bs.modal",()=>{
            element.style.zIndex=String(zIndex);
            const backdrops=document.querySelectorAll(".modal-backdrop");
            if(backdrops.length)backdrops[backdrops.length-1].style.zIndex=String(backdropZ);
        });
        element?.addEventListener("hidden.bs.modal",()=>{
            if(document.querySelector(".modal.show"))document.body.classList.add("modal-open");
        });
    };
    [failedNotificationsModalElement,cardBankSettingsModalElement,statementSettingsModalElement,document.getElementById("managedUserActionsModal")].forEach(element=>configureNestedModal(element,1070,1060));
    [settingsDeleteModalElement,statementSaveModalElement,statementDeleteModalElement,failedNotificationDeleteModalElement,parameterSettingsConfirmModalElement].forEach(element=>configureNestedModal(element,1090,1080));
    settingsModal?.addEventListener("hidden.bs.modal",()=>{
        selectedCardMappings.clear();currentCardPage=1;cardMappingsLoaded=false;updateCardDeleteButton();
        pendingStatementChanges.clear();selectedStatements.clear();currentStatementPage=1;statementSettingsLoaded=false;updateStatementButtons();
        currentFailedPage=1;failedNotificationsLoaded=false;selectedFailedNotifications.clear();updateFailedNotificationActions();
        parameterSettingsLoaded=false;
    });
    saveParameterSettingsBtn?.addEventListener("click",async()=>{
        const inputs=Array.from(editableParameterList.querySelectorAll("[data-parameter-key]"));
        if(inputs.some(input=>input.type==="number"?!input.reportValidity():!/^\d{2}:\d{2}$/.test(input.value)))return;
        const changes=inputs.filter(input=>input.value!==savedParameterValues[input.dataset.parameterKey]);
        if(!changes.length)return;
        pendingParameterBody={};parameterSettingsConfirmSummary.replaceChildren();
        changes.forEach(input=>{
            const key=input.dataset.parameterKey;pendingParameterBody[parameterFieldNames[key]]=input.value;
            const row=document.createElement("div");row.className="settings-save-summary-item";
            const label=document.createElement("strong");label.textContent=parameterLabels[key]||key;
            const values=document.createElement("span");values.textContent=`${savedParameterValues[key]} → ${input.value}`;
            row.append(label,values);parameterSettingsConfirmSummary.appendChild(row);
        });
        inputs.forEach(input=>{if(input.type!=="number"&&!(parameterFieldNames[input.dataset.parameterKey] in pendingParameterBody))pendingParameterBody[parameterFieldNames[input.dataset.parameterKey]]=input.value});
        parameterSettingsConfirmModal?.show();
    });
    confirmParameterSettingsBtn?.addEventListener("click",async()=>{
        if(!pendingParameterBody)return;
        setButtonLoading(confirmParameterSettingsBtn,true,"Kaydediliyor...");
        try{const data=await apiRequest("/settings/parameters",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(pendingParameterBody)},"Parametreler kaydedilemedi.");renderParameterSettings(data);parameterSettingsConfirmModal?.hide();showSettingsToast(data.message||"Parametreler kaydedildi.","success");pendingParameterBody=null}
        catch(error){parameterSettingsConfirmModal?.hide();showSettingsToast(error.message||"Parametreler kaydedilemedi.","danger")}
        finally{setButtonLoading(confirmParameterSettingsBtn,false);updateParameterSaveButton()}
    });
    openCardBankSettingsBtn?.addEventListener("click",async()=>{
        cardBankSettingsModal?.show();
        if(!cardMappingsLoaded){cardMappingsLoaded=await loadCardBankNames()}
    });
    statementSettingsToggle?.addEventListener("click",async()=>{
        statementSettingsModal?.show();
        if(!statementSettingsLoaded)statementSettingsLoaded=await loadStatementSettings();
    });
    document.querySelectorAll("[data-statement-sort]").forEach(button=>button.addEventListener("click",async()=>{
        const nextSort=button.dataset.statementSort;
        if(nextSort===currentStatementSort)currentStatementDirection=currentStatementDirection==="asc"?"desc":"asc";
        else{currentStatementSort=nextSort;currentStatementDirection=nextSort==="id"?"desc":"asc"}
        currentStatementPage=1;
        updateSortButtons("[data-statement-sort]","statementSort",currentStatementSort,currentStatementDirection);
        renderStatementSettings();
    }));
    const updateFailedNotificationActions=()=>{
        const disabled=selectedFailedNotifications.size===0;
        if(retryFailedNotificationsBtn)retryFailedNotificationsBtn.disabled=disabled;
        if(deleteFailedNotificationsBtn)deleteFailedNotificationsBtn.disabled=disabled;
        if(failedSelectedCount)failedSelectedCount.textContent=`${selectedFailedNotifications.size} seçili`;
        if(failedSelectAllCheckbox){failedSelectAllCheckbox.checked=failedNotificationKeys.length>0&&selectedFailedNotifications.size===failedNotificationKeys.length;failedSelectAllCheckbox.indeterminate=selectedFailedNotifications.size>0&&selectedFailedNotifications.size<failedNotificationKeys.length}
    };
    const loadFailedNotifications=async()=>{
        if(!failedNotificationsList)return;
        setListMessage(failedNotificationsList,"Başarısız bildirimler yükleniyor...",true);if(failedNotificationsPagination)failedNotificationsPagination.replaceChildren();
        selectedFailedNotifications.clear();failedNotificationKeys=[];failedSelectAllCheckbox=null;updateFailedNotificationActions();
        try{
            const data=await apiRequest(`/settings/telegram/failed-notifications?page=${currentFailedPage}`,{method:"GET",csrf:false},"Başarısız bildirimler alınamadı.");
            currentFailedPage=Number(data.page)||1;
            failedNotificationsList.replaceChildren();
            const items=data.items||[];
            if(!items.length){setListMessage(failedNotificationsList,"Kalıcı olarak başarısız bildirim bulunmuyor.");failedNotificationsLoaded=true;return}
            failedNotificationKeys=items.map(item=>item.key);
            const header=document.createElement("div");header.className="settings-outbox-header";
            failedSelectAllCheckbox=document.createElement("input");failedSelectAllCheckbox.type="checkbox";failedSelectAllCheckbox.className="form-check-input";failedSelectAllCheckbox.setAttribute("aria-label","Tüm başarısız bildirimleri seç");header.appendChild(failedSelectAllCheckbox);
            ["Bildirim","Planlanan","Başarısız Oldu","Deneme","Hata"].forEach(text=>{const cell=document.createElement("span");cell.textContent=text;header.appendChild(cell)});
            failedNotificationsList.appendChild(header);
            failedSelectAllCheckbox.addEventListener("change",()=>{const checked=failedSelectAllCheckbox.checked;selectedFailedNotifications.clear();failedNotificationsList.querySelectorAll(".settings-outbox-row").forEach(row=>{const checkbox=row.querySelector('input[type="checkbox"]');checkbox.checked=checked;row.classList.toggle("selected",checked);if(checked)selectedFailedNotifications.add(checkbox.value)});updateFailedNotificationActions()});
            items.forEach(item=>{
                const label=document.createElement("div");label.className="settings-outbox-row";
                const checkbox=document.createElement("input");checkbox.type="checkbox";checkbox.className="form-check-input";checkbox.value=item.key;
                const title=document.createElement("strong");title.className="settings-outbox-title";title.textContent=(item.message||"Telegram bildirimi").split("\n")[0];title.title=item.message||"Telegram bildirimi";
                const planned=document.createElement("span");planned.className="settings-outbox-time";planned.textContent=item.intended_at_display||"-";
                const failed=document.createElement("span");failed.className="settings-outbox-time failed";failed.textContent=item.failed_at_display||"-";
                const attempts=document.createElement("span");attempts.className="settings-outbox-attempts";attempts.textContent=`${item.attempts}`;
                const error=document.createElement("button");error.type="button";error.className="settings-outbox-error";error.setAttribute("aria-expanded","false");error.setAttribute("title","Hata detayını aç");
                const errorText=document.createElement("span");errorText.textContent=item.status==="uncertain"?"Teslimi belirsiz":item.last_error||"Bilinmeyen hata";const errorIcon=document.createElement("i");errorIcon.className="bi bi-chevron-down";error.append(errorText,errorIcon);
                const detail=document.createElement("div");detail.className="settings-outbox-detail";detail.textContent=item.last_error||"Bilinmeyen hata";detail.hidden=true;
                if(item.status==="uncertain"){
                    const preview=document.createElement("p");preview.textContent=item.message;
                    const confirm=document.createElement("button");confirm.type="button";confirm.className="btn btn-modal-submit";confirm.textContent="Teslim edildi olarak işaretle";
                    confirm.addEventListener("click",async()=>{
                        confirm.disabled=true;
                        try{
                            const data=await apiRequest("/settings/telegram/failed-notifications/confirm",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({keys:[item.key]})});
                            showSettingsToast(data.message,"success");
                            await loadFailedNotifications();
                        }catch(error){showSettingsToast(error.message,"error");confirm.disabled=false}
                    });
                    detail.append(preview,confirm);
                }
                error.addEventListener("click",event=>{event.stopPropagation();const open=detail.hidden;detail.hidden=!open;label.classList.toggle("detail-open",open);error.setAttribute("aria-expanded",String(open));error.title=open?"Hata detayını kapat":"Hata detayını aç";errorIcon.className=`bi bi-chevron-${open?"up":"down"}`});
                label.addEventListener("click",event=>{if(event.target.closest("button,input"))return;checkbox.checked=!checkbox.checked;checkbox.dispatchEvent(new Event("change"))});
                label.append(checkbox,title,planned,failed,attempts,error,detail);failedNotificationsList.appendChild(label);
                checkbox.addEventListener("change",()=>{checkbox.checked?selectedFailedNotifications.add(item.key):selectedFailedNotifications.delete(item.key);label.classList.toggle("selected",checkbox.checked);updateFailedNotificationActions()});
            });
            failedNotificationsPagination?.appendChild(createSettingsPagination(data,async page=>{currentFailedPage=page;failedNotificationsLoaded=await loadFailedNotifications()}));
            failedNotificationsLoaded=true;
        }catch(error){setListMessage(failedNotificationsList,error.message||"Başarısız bildirimler alınamadı.",false,"error")}
    };
    failedNotificationsToggle?.addEventListener("click",async()=>{
        failedNotificationsModal?.show();
        if(!failedNotificationsLoaded)await loadFailedNotifications();
    });
    cardBankSettingsModalElement?.addEventListener("hidden.bs.modal",()=>{
        selectedCardMappings.clear();cardMappingItems=[];currentCardPage=1;currentSettingsSort="id";currentSettingsDirection="desc";cardMappingsLoaded=false;updateCardDeleteButton();updateSortButtons("[data-settings-sort]","settingsSort",currentSettingsSort,currentSettingsDirection);
        if(cardBankNameList)setListMessage(cardBankNameList,"Kart eşlemeleri yükleniyor...");if(cardBankPagination)cardBankPagination.replaceChildren();
    });
    statementSettingsModalElement?.addEventListener("hidden.bs.modal",()=>{
        pendingStatementChanges.clear();selectedStatements.clear();statementItems=[];currentStatementPage=1;currentStatementSort="id";currentStatementDirection="desc";statementSettingsLoaded=false;updateStatementButtons();updateSortButtons("[data-statement-sort]","statementSort",currentStatementSort,currentStatementDirection);
        disposeStatementEditors();
        if(statementSettingsList)setListMessage(statementSettingsList,"Ekstre kayıtları yükleniyor...");if(statementPagination)statementPagination.replaceChildren();
    });
    failedNotificationsModalElement?.addEventListener("hidden.bs.modal",()=>{
        currentFailedPage=1;failedNotificationsLoaded=false;selectedFailedNotifications.clear();failedNotificationKeys=[];failedSelectAllCheckbox=null;updateFailedNotificationActions();
        if(failedNotificationsList)setListMessage(failedNotificationsList,"Bildirimler yükleniyor...");if(failedNotificationsPagination)failedNotificationsPagination.replaceChildren();
    });
    retryFailedNotificationsBtn?.addEventListener("click",async()=>{
        setButtonLoading(retryFailedNotificationsBtn,true,"Kuyruğa alınıyor...");
        try{
            const data=await apiRequest("/settings/telegram/failed-notifications/retry",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({keys:Array.from(selectedFailedNotifications)})},"Bildirimler yeniden kuyruğa alınamadı.");
            showSettingsToast(data.message||"Bildirimler yeniden kuyruğa alındı.","success");failedNotificationsLoaded=false;await loadFailedNotifications();
        }catch(error){showSettingsToast(error.message||"Bildirimler yeniden kuyruğa alınamadı.","danger")}finally{setButtonLoading(retryFailedNotificationsBtn,false);updateFailedNotificationActions()}
    });
    deleteFailedNotificationsBtn?.addEventListener("click",()=>failedNotificationDeleteModal?.show());
    confirmFailedNotificationDeleteBtn?.addEventListener("click",async()=>{
        setButtonLoading(confirmFailedNotificationDeleteBtn,true,"Siliniyor...");
        try{
            const data=await apiRequest("/settings/telegram/failed-notifications/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({keys:Array.from(selectedFailedNotifications)})},"Bildirimler silinemedi.");
            failedNotificationDeleteModal?.hide();showSettingsToast(data.message||"Başarısız bildirimler silindi.","success");failedNotificationsLoaded=false;await loadFailedNotifications();
        }catch(error){showSettingsToast(error.message||"Bildirimler silinemedi.","danger")}finally{setButtonLoading(confirmFailedNotificationDeleteBtn,false);updateFailedNotificationActions()}
    });
    if(document.body.dataset.passwordError==="true")settingsModalInstance?.show();
    saveAccountSettingsBtn?.addEventListener("click",async()=>{
        saveAccountSettingsBtn.disabled=true;
        try{
            const preferences={
                telegram_chat_enabled:telegramChatEnabledSetting.checked,
                telegram_notifications_enabled:telegramNotificationsEnabledSetting.checked
            };
            const data=await apiRequest("/settings/account",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(preferences)},"Hesap ayarları kaydedilemedi.");
            const enabled=Boolean(data.telegram_chat_enabled);
            savedTelegramChatEnabled=enabled;
            savedTelegramNotificationsEnabled=data.telegram_notifications_enabled;
            document.getElementById("telegramChatForm").hidden=!savedTelegramNotificationsEnabled;
            document.getElementById("telegramSendingDisabled").hidden=savedTelegramNotificationsEnabled;
            const chatToggle=document.getElementById("telegramChatToggle");
            const chatPanel=document.getElementById("telegramChatPanel");
            if(chatToggle)chatToggle.hidden=!enabled;
            if(!enabled&&chatPanel)closeTelegramChat();
            showSettingsToast("Telegram ayarları kaydedildi.");
        }catch(error){showAppFeedback(error.message||"Hesap ayarları kaydedilemedi.","Ayarlar kaydedilemedi")}
        finally{updateTelegramSaveButton()}
    });
    telegramChatEnabledSetting?.addEventListener("change",updateTelegramSaveButton);
    telegramNotificationsEnabledSetting?.addEventListener("change",updateTelegramSaveButton);
    deleteCardBankNamesBtn?.addEventListener("click",()=>{if(selectedCardMappings.size){settingsDeleteSummary.replaceChildren();cardMappingItems.filter(item=>selectedCardMappings.has(item.id)).forEach(item=>{const row=document.createElement("div");row.className="settings-save-summary-item";const card=document.createElement("strong");card.textContent=`•••• ${item.card_last_4}`;const bank=document.createElement("span");bank.textContent=item.bank_name;row.append(card,bank);settingsDeleteSummary.appendChild(row)});settingsDeleteModal?.show()}});
    confirmSettingsDeleteBtn?.addEventListener("click",async()=>{
        if(!selectedCardMappings.size)return;
        setButtonLoading(confirmSettingsDeleteBtn,true,"Siliniyor...");
        try{
            const cards=Array.from(selectedCardMappings);
            const data=await apiRequest("/settings/card-bank-names/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({cards})},"Kayıtlar silinemedi.");settingsDeleteModal?.hide();cardMappingsLoaded=await loadCardBankNames();
            showSettingsToast(`${data.deleted||cards.length} kart-banka eşlemesi silindi.`,"success");
        }catch(error){showSettingsToast(error.message||"Kayıtlar silinemedi.","danger");updateCardDeleteButton()}
        finally{setButtonLoading(confirmSettingsDeleteBtn,false)}
    });
    saveStatementsBtn?.addEventListener("click",()=>{
        if(!pendingStatementChanges.size)return;
        statementSaveSummary.replaceChildren();
        pendingStatementChanges.forEach(change=>{const row=document.createElement("div");row.className="settings-save-summary-item";const id=document.createElement("strong");id.textContent=`#${change.id}`;const names=document.createElement("span");names.textContent=`${change.old_name} → ${change.bank_name}`;row.append(id,names);statementSaveSummary.appendChild(row)});
        statementSaveModal?.show();
    });
    confirmStatementSaveBtn?.addEventListener("click",async()=>{
        if(!pendingStatementChanges.size)return;
        setButtonLoading(confirmStatementSaveBtn,true,"Güncelleniyor...");
        try{
            const changes=Array.from(pendingStatementChanges.values(),change=>({id:change.id,bank_name:change.bank_name}));
            const data=await apiRequest("/settings/statements/update",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({changes})},"Ekstre banka adları güncellenemedi.");
            pendingStatementChanges.clear();updateStatementButtons();statementSaveModal?.hide();statementSettingsLoaded=await loadStatementSettings();
            showSettingsToast(`${data.updated||changes.length} ekstre güncellendi.`,"success");
        }catch(error){showSettingsToast(error.message||"Ekstre banka adları güncellenemedi.","danger")}
        finally{setButtonLoading(confirmStatementSaveBtn,false)}
    });
    deleteStatementsBtn?.addEventListener("click",()=>{
        if(!selectedStatements.size)return;
        statementDeleteSummary.replaceChildren();
        statementItems.filter(item=>selectedStatements.has(item.id)).forEach(item=>{const row=document.createElement("div");row.className="settings-save-summary-item";const id=document.createElement("strong");id.textContent=`#${item.id}`;const info=document.createElement("span");info.textContent=`${item.bank_name||"-"} · ${item.card_last_4&&item.card_last_4!=="-"?`•••• ${item.card_last_4}`:"Kart bilgisi yok"}`;row.append(id,info);statementDeleteSummary.appendChild(row)});
        statementDeleteModal?.show();
    });
    confirmStatementDeleteBtn?.addEventListener("click",async()=>{
        if(!selectedStatements.size)return;
        setButtonLoading(confirmStatementDeleteBtn,true,"Siliniyor...");
        try{
            const ids=Array.from(selectedStatements);
            const data=await apiRequest("/settings/statements/delete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({ids})},"Ekstreler silinemedi.");
            ids.forEach(id=>pendingStatementChanges.delete(id));statementDeleteModal?.hide();statementSettingsLoaded=await loadStatementSettings();
            showSettingsToast(data.message||`${ids.length} ekstre silindi.`,"success");
        }catch(error){statementDeleteModal?.hide();statementSettingsLoaded=await loadStatementSettings();showSettingsToast(error.message||"Ekstreler silinemedi.","danger");updateStatementButtons()}
        finally{setButtonLoading(confirmStatementDeleteBtn,false)}
    });
    initializePasswordForm();
}

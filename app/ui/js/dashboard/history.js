import { apiRequest } from '../api.js';
import { setListMessage } from './feedback.js';
import { formatDateDisplay } from './jobs.js?v=2';

export function initializeHistory(){
    function addLogItem(container,log,before=null){
        const item=document.createElement("div");item.className="activity-log-item";
        const header=document.createElement("div");header.className="d-flex justify-content-between align-items-center gap-2";
        const action=document.createElement("div");action.className="scan-item-title";action.textContent=log.action;
        const date=document.createElement("div");date.className="scan-item-meta text-nowrap";date.textContent=log.created_at;
        header.append(action,date);
        const details=document.createElement("div");details.className="scan-item-meta mt-1 log-item-details";details.textContent=log.details;
        const meta=document.createElement("div");meta.className="scan-item-meta mt-1";meta.textContent=`Kullanıcı: ${log.username} | IP: ${log.client_ip}`;
        item.append(header,details,meta);container.insertBefore(item,before);
    }
    function createMoreButton(handler){
        const button=document.createElement("button");button.type="button";button.className="load-more-logs";
        button.innerHTML='<i class="bi bi-plus-circle me-1"></i>Daha fazla';button.addEventListener("click",handler);return button;
    }
    const activityLogModal=document.getElementById("activityLogModal");
    if(activityLogModal){
        let category="all",offset=0,loadedCategory=null,requestVersion=0;
        const list=document.getElementById("activityLogList");
        const loadLogs=async(reset=false)=>{
            const version=++requestVersion;
            if(reset){offset=0;setListMessage(list,"Loglar yükleniyor...",true)}
            const data=await apiRequest(`/activity-logs?offset=${offset}&category=${encodeURIComponent(category)}`,{method:"GET",csrf:false},"Loglar yüklenemedi.");if(version!==requestVersion)return;
            list.querySelector(".load-more-logs")?.remove();
            if(reset)list.replaceChildren();
            data.logs.forEach(log=>addLogItem(list,log));offset+=data.logs.length;loadedCategory=category;
            if(!offset)setListMessage(list,"Bu kategoride kayıt bulunmuyor.");
            else if(data.has_more){
                const more=createMoreButton(async()=>{more.disabled=true;try{await loadLogs(false)}catch{more.disabled=false}});
                list.appendChild(more);
            }
        };
        activityLogModal.querySelectorAll("[data-log-category]").forEach(button=>button.addEventListener("click",async()=>{
            if(button.dataset.logCategory===category&&loadedCategory===category)return;
            category=button.dataset.logCategory;
            activityLogModal.querySelectorAll("[data-log-category]").forEach(item=>{
                const active=item===button;item.classList.toggle("active",active);item.setAttribute("aria-selected",String(active));
            });
            try{await loadLogs(true)}catch{loadedCategory=null;setListMessage(list,"Loglar yüklenemedi. Tekrar deneyin.",false,"error")}
        }));
        activityLogModal.addEventListener("show.bs.modal",async()=>{
            // PDF görüntüleme gibi modal dışı işlemler yeni log ekleyebilir.
            // Modal her açıldığında en güncel kayıtları getir.
            try{await loadLogs(true)}catch{loadedCategory=null;setListMessage(list,"Loglar yüklenemedi. Tekrar deneyin.",false,"error")}
        });
    }
    function addScanHistoryItem(container,scan,before){
        const row=document.createElement("div");row.className="scan-list-item";
        const header=document.createElement("div");header.className="d-flex justify-content-between align-items-center gap-2";
        const title=document.createElement("div");title.className="scan-item-title";title.textContent=`${scan.scan_type} tarama — ${{success:"Tamamlandı",partial:"Kısmen tamamlandı",error:"Başarısız",cancelled:"İptal edildi"}[scan.status]||scan.status||"Tamamlandı"}`;
        const date=document.createElement("div");date.className="scan-item-meta";date.textContent=scan.scanned_at;
        header.append(title,date);
        const count=document.createElement("div");count.className="scan-item-meta";count.textContent=`${scan.added_count} yeni ekstre eklendi`;
        row.append(header,count);
        if(scan.error){const error=document.createElement("div");error.className="text-warning small";error.textContent=scan.error;row.appendChild(error)}
        [...(scan.added_items||[])].sort((a,b)=>Number(Boolean(a.needs_review))-Number(Boolean(b.needs_review))).forEach(entry=>{
            const detail=document.createElement("div");detail.className=`scan-history-entry${entry.needs_review?" needs-review":""}`;
            const missingName=!entry.bank_name||/^HATA\s*-|^(Okunamayan|Sorunlu) ekstre$/i.test(entry.bank_name);
            const entryUid=entry.uid;
            const htmlFailure=entry.source_type==="mail_body"&&missingName;
            if(htmlFailure){
                const errorLabel=document.createElement("span");errorLabel.className="scan-history-entry-label";errorLabel.textContent=`• UID ${entryUid||"-"}: HTML ekstresi işlenemedi. Detaylar için loglara bakın.`;detail.appendChild(errorLabel);
                if(entry.needs_review){const warning=document.createElement("span");warning.className="scan-review-label";warning.innerHTML='<i class="bi bi-exclamation-circle-fill" aria-hidden="true"></i><span>Eksik Veri</span>';detail.appendChild(warning)}
                row.appendChild(detail);return;
            }
            const entryName=entry.needs_review&&missingName&&entryUid?`UID ${entryUid}`:entry.bank_name||"Ekstre";
            const label=document.createElement("span");label.className="scan-history-entry-label";label.textContent=`• ${entryName}${entry.needs_review?"":entry.statement_date?" · "+formatDateDisplay(entry.statement_date):""}`;detail.appendChild(label);
            if(entry.needs_review){const warning=document.createElement("span");warning.className="scan-review-label";warning.innerHTML='<i class="bi bi-exclamation-circle-fill" aria-hidden="true"></i><span>Eksik Veri</span>';detail.appendChild(warning)}
            row.appendChild(detail);
            if(entry.needs_review&&entry.message){const reason=document.createElement("div");reason.className="scan-item-meta result-review-reason";reason.textContent=`• ${entryName}: ${entry.message}`;row.appendChild(reason)}
        });
        container.insertBefore(row,before);
    }
    const scanHistoryModal=document.getElementById("scanHistoryModal");
    if(scanHistoryModal){let loaded=false;let offset=0;scanHistoryModal.addEventListener("show.bs.modal",async()=>{
        if(loaded)return;loaded=true;const list=document.getElementById("scanHistoryList");setListMessage(list,"Tarama geçmişi yükleniyor...",true);
        const load=()=>apiRequest(`/scan-history?offset=${offset}`,{method:"GET",csrf:false},"Tarama geçmişi yüklenemedi.");
        try{const data=await load();list.replaceChildren();data.items.forEach(item=>addScanHistoryItem(list,item,null));offset+=data.items.length;
            if(!data.items.length)setListMessage(list,"Henüz mail taraması yapılmadı.");
            else if(data.has_more){const more=createMoreButton(async()=>{more.disabled=true;try{const next=await load();next.items.forEach(item=>addScanHistoryItem(list,item,more));offset+=next.items.length;if(!next.has_more)more.remove();else more.disabled=false}catch{more.disabled=false}});list.appendChild(more)}
        }catch{loaded=false;setListMessage(list,"Tarama geçmişi yüklenemedi. Tekrar deneyin.",false,"error")}
    })}
    function addNotificationItem(container,item,before){
        const row=document.createElement("div");row.className=`scan-list-item${item.is_read?" notification-read":""}`;
        row.dataset.notificationKeys=JSON.stringify(item.notification_keys||[item.notification_key].filter(Boolean));
        const heading=document.createElement("div");heading.className="notification-item-heading";
        const title=document.createElement("div");title.className="scan-item-title";title.textContent=`${item.scan_type} tarama — ${item.added_count||0} yeni ekstre`;
        const date=document.createElement("div");date.className="scan-item-meta notification-date";date.textContent=item.scanned_at;
        heading.append(title,date);
        const addedItems=Array.isArray(item.added_items)?item.added_items:[];
        row.appendChild(heading);
        if(addedItems.length){const statementList=document.createElement("div");statementList.className="notification-statement-list";[...addedItems].sort((a,b)=>Number(Boolean(a.needs_review))-Number(Boolean(b.needs_review))).forEach(entry=>{
            const statement=document.createElement("div");statement.className=`notification-statement${entry.needs_review?" needs-review":""}`;
            const uid=entry.uid;
            const missingName=!entry.bank_name||/^HATA\s*-|^(Okunamayan|Sorunlu) ekstre$/i.test(entry.bank_name);
            const entryName=entry.needs_review&&missingName?(uid?`UID ${uid}`:"Eksik verili ekstre"): `${entry.bank_name||"Ekstre"}${entry.statement_date?" · "+formatDateDisplay(entry.statement_date):""}`;
            const label=document.createElement("span");label.className="notification-statement-name";label.textContent=`• ${entryName}`;
            statement.appendChild(label);
            if(entry.needs_review){const warning=document.createElement("span");warning.className="notification-review-label";warning.innerHTML='<i class="bi bi-exclamation-circle-fill" aria-hidden="true"></i><span>Eksik Veri</span>';statement.appendChild(warning)}
            statementList.appendChild(statement);
        });row.appendChild(statementList)}
        container.insertBefore(row,before);
    }
    const notificationsModal=document.getElementById("notificationsModal");
    const notificationBadge=document.getElementById("notificationBadge");
    const updateNotificationBadge=count=>{
        if(!notificationBadge)return;
        notificationBadge.textContent=count>9?"9+":String(count);
        notificationBadge.classList.toggle("d-none",count<1);
    };
    const refreshNotificationBadge=async()=>{try{const data=await apiRequest("/notifications/unread-count",{method:"GET",csrf:false},"Bildirim sayısı alınamadı.");updateNotificationBadge(Number(data.count)||0)}catch{}};
    window.setInterval(refreshNotificationBadge,60000);
    if(notificationsModal){let loaded=false;let offset=0;notificationsModal.addEventListener("show.bs.modal",async()=>{
        loaded=true;offset=0;const list=document.getElementById("notificationList");setListMessage(list,"Bildirimler yükleniyor...",true);
        const load=()=>apiRequest(`/notifications?offset=${offset}`,{method:"GET",csrf:false},"Bildirimler yüklenemedi.");
        try{const data=await load();list.replaceChildren();data.items.forEach(item=>addNotificationItem(list,item,null));offset+=data.items.length;
            const markRead=async()=>{const keys=Array.from(list.querySelectorAll("[data-notification-keys]"),item=>{try{return JSON.parse(item.dataset.notificationKeys||"[]")}catch{return[]}}).flat();if(!keys.length)return;try{await apiRequest("/notifications/read",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded"},body:new URLSearchParams({notification_keys:JSON.stringify(keys)})},"Bildirimler okundu olarak işaretlenemedi.");await refreshNotificationBadge()}catch(error){console.error(error)}};
            markRead();
            if(!data.items.length)setListMessage(list,"Yeni ekstre bildirimi yok.");
            else if(data.has_more){const more=createMoreButton(async()=>{more.disabled=true;try{const next=await load();next.items.forEach(item=>addNotificationItem(list,item,more));offset+=next.items.length;markRead();if(!next.has_more)more.remove();else more.disabled=false}catch{more.disabled=false}});list.appendChild(more)}
        }catch{loaded=false;setListMessage(list,"Bildirimler yüklenemedi. Tekrar deneyin.",false,"error")}
    })}
}

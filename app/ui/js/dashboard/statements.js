function toggleMonth(button){
    const card=button.closest(".month-card");
    const content=card.querySelector(".month-content");
    const icon=button.querySelector(".month-toggle-icon");
    const isOpen=button.getAttribute("aria-expanded")==="true";
    const month=card.getAttribute("data-month");
    content.classList.toggle("collapsed",isOpen);
    icon.classList.toggle("closed",isOpen);
    button.setAttribute("aria-expanded",!isOpen);
    localStorage.setItem(`month-${month}`,isOpen?"closed":"open");
}
function filterStatements(){
    const query=(document.getElementById("statementSearch")?.value||"").trim().toLocaleLowerCase("tr-TR");
    let totalVisible=0;
    document.querySelectorAll(".month-card").forEach(card=>{
        const rows=Array.from(card.querySelectorAll(".statement-row"));
        let visibleInMonth=0;
        rows.forEach(row=>{
            const searchable=(row.dataset.search||"").toLocaleLowerCase("tr-TR");
            const matches=!query||searchable.includes(query);
            row.style.display=matches?"":"none";
            if(matches){visibleInMonth++;totalVisible++}
        });
        card.style.display=rows.length===0?!query?"":"none":visibleInMonth>0?"":"none";
    });
    const noResults=document.getElementById("noFilterResults");
    if(noResults)noResults.style.display=query&&totalVisible===0?"block":"none";
}
function sortTable(header,colIndex,type){
    const tbody=header.closest("table").querySelector("tbody");
    const table=header.closest("table");
    const rows=Array.from(tbody.querySelectorAll("tr"));
    const isAsc=header.getAttribute("data-asc")==="true";
    const dir=isAsc?-1:1;
    const nextAsc=!isAsc;
    table.querySelectorAll("th.sortable").forEach(item=>{
        if(item!==header){
            item.classList.remove("sort-active");
            item.removeAttribute("data-asc");
            item.setAttribute("aria-sort","none");
            const itemIcon=item.querySelector(".sort-icon");
            if(itemIcon)itemIcon.className="bi bi-arrow-down-up sort-icon";
        }
    });
    header.classList.add("sort-active");
    header.setAttribute("data-asc",nextAsc.toString());
    header.setAttribute("aria-sort",nextAsc?"ascending":"descending");
    const activeIcon=header.querySelector(".sort-icon");
    if(activeIcon)activeIcon.className=`bi bi-arrow-${nextAsc?"up":"down"} sort-icon`;
    const sortLabel = table.closest(".statement-list")?.querySelector(".mobile-sort-label");
    if (sortLabel) sortLabel.textContent = `${header.textContent.trim()} · ${nextAsc ? "Artan" : "Azalan"}`;
    rows.sort((a,b)=>{
        const cellA=a.children[colIndex].dataset.sort ?? a.children[colIndex].innerText.trim();
        const cellB=b.children[colIndex].dataset.sort ?? b.children[colIndex].innerText.trim();
        if (!cellA || !cellB) return Number(!cellA) - Number(!cellB);
        let result;
        if(type==="number")result=(parseFloat(cellA.replace(/[^0-9.-]+/g,""))||0)-(parseFloat(cellB.replace(/[^0-9.-]+/g,""))||0);
        else if(type==="date")result=cellA.localeCompare(cellB);
        else result=cellA.localeCompare(cellB,"tr",{sensitivity:"base"});
        if(result!==0)return result*dir;
        if(colIndex===2)return(a.dataset.bankSort||"").localeCompare(b.dataset.bankSort||"","tr",{sensitivity:"base"});
        return 0;
    });
    rows.forEach(row=>tbody.appendChild(row));
}

export { filterStatements, sortTable, toggleMonth };

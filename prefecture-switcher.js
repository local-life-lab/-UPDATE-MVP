(function(){
  const current = () => new URLSearchParams(window.location.search).get("prefecture") === "shimane" ? "shimane" : "yamaguchi";
  function ensureSelector(){
    let selector=document.getElementById("prefecture-select");
    if(!selector){
      const header=document.querySelector(".site-header");
      if(header){
        const wrapper=document.createElement("div");
        wrapper.className="prefecture-switch";
        wrapper.innerHTML='<label for="prefecture-select">表示エリア</label><select id="prefecture-select" aria-label="表示する都道府県"><option value="yamaguchi">山口県</option><option value="shimane">島根県（準備中）</option></select>';
        header.appendChild(wrapper);
        selector=wrapper.querySelector("select");
      }
    }
    if(selector&&!selector.dataset.bound){
      selector.dataset.bound="true";
      selector.addEventListener("change",()=>{
        const url=new URL(window.location.href);
        if(selector.value==="shimane")url.searchParams.set("prefecture","shimane");
        else url.searchParams.delete("prefecture");
        window.location.assign(url.href);
      });
    }
    if(selector)selector.value=current();
  }
  window.syncPrefectureLinks=function(prefecture){
    const value=prefecture==="shimane"?"shimane":"yamaguchi";
    document.querySelectorAll("a[href]").forEach(link=>{
      const raw=link.getAttribute("href");
      if(!raw||raw.startsWith("#")||raw.startsWith("mailto:")||raw.startsWith("tel:"))return;
      try{
        const url=new URL(raw,window.location.href);
        if(url.origin!==window.location.origin)return;
        if(value==="shimane")url.searchParams.set("prefecture","shimane");
        else url.searchParams.delete("prefecture");
        link.href=url.pathname+url.search+url.hash;
      }catch(error){}
    });
  };
  function applyRegion(){
    const prefecture=current();
    ensureSelector();
    window.syncPrefectureLinks(prefecture);
    if(prefecture!=="shimane"||document.getElementById("prefecture-hero"))return;
    const main=document.querySelector("main");
    if(!main||document.getElementById("prefecture-listing-prep"))return;
    const hero=main.querySelector(".detail-hero");
    if(hero){
      const heading=hero.querySelector("h1"),lead=hero.querySelector("p");
      if(heading)heading.textContent=heading.textContent.replace("山口県","島根県");
      if(lead)lead.textContent="島根県の情報は公開準備中です。情報源の拡充と掲載精度の検証が完了するまで、記事の掲載は行いません。";
    }
    const section=main.querySelector(".section");
    const prep=document.createElement("section");
    prep.id="prefecture-listing-prep";
    prep.className="prefecture-coming-soon";
    prep.innerHTML="<p class='section-kicker'>SHIMANE / PREPARATION</p><h2>島根県の情報は公開準備中です。</h2><p>現在は情報源の拡充と掲載精度の検証を行っています。山口県の情報が混ざらないよう、島根県の検索・一覧表示を停止しています。</p>";
    if(section){section.hidden=true;section.before(prep);}else main.appendChild(prep);
  }
  ensureSelector();
  applyRegion();
  document.addEventListener("click",event=>{
    const link=event.target.closest("a[href]");
    if(!link)return;
    try{
      const url=new URL(link.href,window.location.href);
      if(url.origin!==window.location.origin)return;
      if(current()==="shimane")url.searchParams.set("prefecture","shimane");
      else url.searchParams.delete("prefecture");
      link.href=url.href;
    }catch(error){}
  },true);
})();
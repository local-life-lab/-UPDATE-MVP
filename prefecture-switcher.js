(function(){
  const CATALOG_URL="data/prefecture_catalog.json";
  const params=new URLSearchParams(window.location.search);
  const selectedId=params.get("prefecture")||"yamaguchi";
  const selectorId="prefecture-select";
  const prepId="prefecture-listing-prep";
  function findPrefecture(catalog,id){return catalog.prefectures.find(item=>item.id===id);}
  function setQuery(id){
    const url=new URL(window.location.href);
    if(id==="yamaguchi")url.searchParams.delete("prefecture");
    else url.searchParams.set("prefecture",id);
    window.location.assign(url.href);
  }
  function fillSelector(catalog){
    const select=document.getElementById(selectorId);
    if(!select)return;
    select.replaceChildren();
    for(const item of catalog.prefectures){
      const option=document.createElement("option");
      option.value=item.id;
      option.textContent=item.name+(item.status==="active"?"":item.status==="preparing"?"（準備中）":"（未対応）");
      select.appendChild(option);
    }
    select.value=selectedId;
    if(!select.dataset.catalogBound){
      select.dataset.catalogBound="1";
      select.addEventListener("change",event=>{
        event.stopImmediatePropagation();
        setQuery(select.value);
      },true);
    }
  }
  function showPreparation(prefecture){
    if(document.getElementById("prefecture-hero")){
      const hero=document.getElementById("prefecture-hero");
      const subtitle=document.getElementById("hero-subtitle");
      const description=document.getElementById("hero-description");
      const art=document.getElementById("hero-art");
      if(subtitle)subtitle.textContent=prefecture.name+"のお店の開店・閉店・移転情報";
      if(description)description.textContent=prefecture.status==="preparing"
        ?prefecture.name+"の情報は公開準備中です。情報源と掲載精度を確認してから公開します。"
        :prefecture.name+"の情報はまだ準備されていません。";
      if(art){
        art.setAttribute("aria-label",prefecture.hero_alt||prefecture.name+"の地域情報イメージ");
        art.dataset.heroImageState="loading";
        const applyBackground=()=>{
          art.style.backgroundImage=prefecture.hero_image
            ?"linear-gradient(90deg,rgba(247,246,240,.08),rgba(22,65,48,.10)),url("+JSON.stringify(prefecture.hero_image)+")"
            :"linear-gradient(135deg,#d9dfd2,#aab8a7)";
        };
        if(prefecture.hero_image){
          const heroImage=new Image();
          heroImage.onload=()=>{applyBackground();art.dataset.heroImageState="loaded";};
          heroImage.onerror=()=>{art.style.backgroundImage="linear-gradient(135deg,#d9dfd2,#aab8a7)";art.dataset.heroImageState="error";};
          heroImage.src=prefecture.hero_image;
        }else{
          applyBackground();
          art.dataset.heroImageState="fallback";
        }
        let credit=art.querySelector(".hero-image-credit");
        if(prefecture.hero_credit_url){
          if(!credit){credit=document.createElement("div");credit.className="hero-image-credit";art.appendChild(credit);}
          credit.replaceChildren();
          const source=document.createElement("a");source.href=prefecture.hero_credit_url;source.target="_blank";source.rel="noopener noreferrer";source.textContent="写真："+(prefecture.hero_credit||"撮影者・ライセンス");credit.appendChild(source);
          if(prefecture.hero_license_url){const license=document.createElement("a");license.href=prefecture.hero_license_url;license.target="_blank";license.rel="noopener noreferrer";license.textContent="ライセンス";credit.appendChild(license);}
        }else if(credit)credit.remove();
      }
      const link=document.getElementById("hero-link");if(link)link.hidden=true;
      [".category-section",".about-section",".latest-section","#search-panel"].forEach(selector=>{
        document.querySelectorAll(selector).forEach(element=>element.hidden=true);
      });
      let notice=document.getElementById("prefecture-coming-soon");
      if(!notice){
        notice=document.createElement("section");
        notice.id="prefecture-coming-soon";
        notice.className="prefecture-coming-soon";
        hero.after(notice);
      }
      notice.innerHTML="<p class='section-kicker'>"+(prefecture.status==="preparing"?"PREPARATION":"NOT YET AVAILABLE")+"</p><h2>"+prefecture.name+"の情報は公開準備中です。</h2><p>都道府県ごとの情報源と掲載精度を確認できるまで、検索・記事一覧・自動公開は行いません。他の都道府県の情報が混ざることはありません。</p>";
      return;
    }
    const main=document.querySelector("main");
    if(!main)return;
    const hero=main.querySelector(".detail-hero");
    if(hero){
      const heading=hero.querySelector("h1"),lead=hero.querySelector("p");
      if(heading)heading.textContent=heading.textContent.replace(/^(山口県|島根県).*/,prefecture.name+"の店舗情報");
      if(lead)lead.textContent=prefecture.name+"の情報は公開準備中です。都道府県別の情報源・掲載精度の検証が完了するまで記事の掲載は行いません。";
    }
    const section=main.querySelector(".section");
    if(section)section.hidden=true;
    let notice=document.getElementById(prepId);
    if(!notice){
      notice=document.createElement("section");
      notice.id=prepId;
      notice.className="prefecture-coming-soon";
      notice.innerHTML="<p class='section-kicker'>REGION / PREPARATION</p><h2>"+prefecture.name+"の情報は公開準備中です。</h2><p>他の都道府県の情報が混ざらないよう、この地域の検索・一覧表示を停止しています。</p>";
      if(section)section.before(notice);else main.appendChild(notice);
    }
  }
  function syncLinks(){
    document.querySelectorAll("a[href]").forEach(link=>{
      const raw=link.getAttribute("href");
      if(!raw||raw.startsWith("#")||raw.startsWith("mailto:")||raw.startsWith("tel:"))return;
      try{
        const url=new URL(raw,window.location.href);
        if(url.origin!==window.location.origin)return;
        if(selectedId==="yamaguchi")url.searchParams.delete("prefecture");
        else url.searchParams.set("prefecture",selectedId);
        link.href=url.pathname+url.search+url.hash;
      }catch(error){}
    });
  }
  fetch(CATALOG_URL,{cache:"no-store"}).then(response=>{
    if(!response.ok)throw new Error("都道府県カタログを読み込めません");
    return response.json();
  }).then(catalog=>{
    fillSelector(catalog);
    const prefecture=findPrefecture(catalog,selectedId)||findPrefecture(catalog,"yamaguchi");
    if(!prefecture||!prefecture.enabled)showPreparation(prefecture||{name:"選択地域",status:"not_configured"});
    syncLinks();
  }).catch(error=>{
    console.error(error);
    const select=document.getElementById(selectorId);
    if(select)select.disabled=true;
  });
  document.addEventListener("click",event=>{
    const link=event.target.closest("a[href]");
    if(!link)return;
    try{
      const url=new URL(link.href,window.location.href);
      if(url.origin!==window.location.origin)return;
      if(selectedId==="yamaguchi")url.searchParams.delete("prefecture");
      else url.searchParams.set("prefecture",selectedId);
      link.href=url.href;
    }catch(error){}
  },true);
})();
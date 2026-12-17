(function () {
  "use strict";

  // Resolve from this script URL so the project also works under GitHub Pages subpaths.
  const scriptUrl = document.currentScript ? document.currentScript.src : window.location.href;
  const catalogUrl = new URL("./data/prefecture_catalog.json", scriptUrl);
  const selectorId = "prefecture-select";
  const heroId = "prefecture-hero";
  const noticeId = "prefecture-coming-soon";

  function selectedPrefectureId() {
    return new URL(window.location.href).searchParams.get("prefecture") || "yamaguchi";
  }

  function setPrefecture(id) {
    const url = new URL(window.location.href);
    if (id === "yamaguchi") url.searchParams.delete("prefecture");
    else url.searchParams.set("prefecture", id);
    window.location.assign(url.href);
  }

  function paintHero(prefecture) {
    const art = document.getElementById("hero-art");
    if (!art) return;

    art.setAttribute("aria-label", prefecture.hero_alt || prefecture.name + "の地域イメージ");
    art.dataset.heroImageState = "loading";
    const photoUrl = prefecture.hero_image ? new URL(prefecture.hero_image, document.baseURI).href : "";
    const illustrationUrl = prefecture.hero_art_image ? new URL(prefecture.hero_art_image, document.baseURI).href : "";
    let pair = art.querySelector(".hero-visual-pair");
    if (!pair) {
      pair = document.createElement("div");
      pair.className = "hero-visual-pair";
      art.prepend(pair);
    }
    pair.replaceChildren();
    const addVisual = function(url, className, label) {
      if (!url) return Promise.resolve(false);
      return new Promise(function(resolve) {
        const image = new Image();
        image.className = className;
        image.alt = label;
        image.onload = function() { pair.appendChild(image); resolve(true); };
        image.onerror = function() { resolve(false); };
        image.src = url;
      });
    };
    Promise.all([
      addVisual(photoUrl, "hero-visual-photo", prefecture.name + "の風景写真"),
      addVisual(illustrationUrl, "hero-visual-illustration", prefecture.name + "のオリジナル水彩イラスト")
    ]).then(function(results) {
      art.dataset.heroImageState = results.some(Boolean) ? "loaded" : "error";
    });

    const oldCredit = art.querySelector(".hero-image-credit");
    if (oldCredit) oldCredit.remove();
    if (prefecture.hero_credit_url) {
      const credit = document.createElement("div");
      credit.className = "hero-image-credit";
      const source = document.createElement("a");
      source.href = prefecture.hero_credit_url;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      source.textContent = "写真：" + (prefecture.hero_credit || "撮影者・ライセンス");
      credit.appendChild(source);
      if (prefecture.hero_license_url) {
        const license = document.createElement("a");
        license.href = prefecture.hero_license_url;
        license.target = "_blank";
        license.rel = "noopener noreferrer";
        license.textContent = "ライセンス";
        credit.appendChild(license);
      }
      art.appendChild(credit);
    }
  }

  function updateHome(prefecture) {
    const subtitle = document.getElementById("hero-subtitle");
    const description = document.getElementById("hero-description");
    const link = document.getElementById("hero-link");
    const region = document.getElementById("hero-photo-region");
    const sideNote = document.getElementById("hero-side-note");
    const isActive = prefecture.enabled === true && prefecture.status === "active";

    paintHero(prefecture);
    if (subtitle) subtitle.textContent = prefecture.name + "のお店の開店・閉店・移転情報";
    if (region) region.textContent = "in " + (prefecture.id === "yamaguchi" ? "Yamaguchi" : prefecture.name);
    if (sideNote) sideNote.textContent = "LOCAL INFORMATION / " + prefecture.name.toUpperCase();
    if (description) {
      description.textContent = isActive
        ? "新しくできるお店。街を離れるお店。現在は" + prefecture.name + "の情報をお届けします。"
        : prefecture.name + "の情報は公開準備中です。情報源と掲載精度を確認してから公開します。";
    }
    if (link) link.hidden = !isActive;

    [".category-section", ".about-section", ".latest-section"].forEach(function (selector) {
      document.querySelectorAll(selector).forEach(function (element) {
        element.hidden = !isActive;
      });
    });

    let notice = document.getElementById(noticeId);
    if (!isActive) {
      if (!notice) {
        notice = document.createElement("section");
        notice.id = noticeId;
        notice.className = "prefecture-coming-soon";
        document.getElementById(heroId).after(notice);
      }
      notice.innerHTML =
        "<p class='section-kicker'>PREPARATION</p><h2>" +
        prefecture.name +
        "の情報は公開準備中です。</h2><p>都道府県ごとの情報源と掲載精度を確認できるまで、検索・記事一覧・自動公開は行いません。他の都道府県の情報が混ざることはありません。</p>";
    } else if (notice) {
      notice.remove();
    }
  }

  function updateOtherPage(prefecture) {
    const main = document.querySelector("main");
    if (!main) return;
    const isActive = prefecture.enabled === true && prefecture.status === "active";
    const section = main.querySelector(".section");
    const notice = document.getElementById("prefecture-listing-prep");
    if (section) section.hidden = !isActive;
    if (!isActive) {
      const hero = main.querySelector(".detail-hero");
      const heading = hero && hero.querySelector("h1");
      const lead = hero && hero.querySelector("p");
      if (heading) heading.textContent = prefecture.name + "の店舗情報";
      if (lead) lead.textContent = prefecture.name + "の情報は公開準備中です。都道府県別の情報源・掲載精度の検証が完了するまで記事の掲載は行いません。";
      if (!notice) {
        const block = document.createElement("section");
        block.id = "prefecture-listing-prep";
        block.className = "prefecture-coming-soon";
        block.innerHTML = "<p class='section-kicker'>REGION / PREPARATION</p><h2>" + prefecture.name + "の情報は公開準備中です。</h2><p>他の都道府県の情報が混ざらないよう、この地域の検索・一覧表示を停止しています。</p>";
        if (section) section.before(block);
        else main.appendChild(block);
      }
    } else if (notice) {
      notice.remove();
    }
  }

  function fillSelector(catalog, selectedId) {
    const select = document.getElementById(selectorId);
    if (!select) return;
    select.replaceChildren();
    catalog.prefectures.forEach(function (prefecture) {
      const option = document.createElement("option");
      option.value = prefecture.id;
      option.textContent = prefecture.name +
        (prefecture.status === "active" ? "" : prefecture.status === "preparing" ? "（準備中）" : "（未対応）");
      select.appendChild(option);
    });
    select.value = selectedId;
    select.addEventListener("change", function () {
      setPrefecture(select.value);
    });
  }

  function syncInternalLinks(selectedId) {
    document.querySelectorAll("a[href]").forEach(function (link) {
      const raw = link.getAttribute("href");
      if (!raw || raw.charAt(0) === "#" || /^(mailto:|tel:|javascript:)/i.test(raw)) return;
      try {
        const url = new URL(raw, window.location.href);
        if (url.origin !== window.location.origin) return;
        if (selectedId === "yamaguchi") url.searchParams.delete("prefecture");
        else url.searchParams.set("prefecture", selectedId);
        link.href = url.pathname + url.search + url.hash;
      } catch (error) {
        // Leave non-standard links untouched.
      }
    });
  }

  fetch(catalogUrl.href, { cache: "no-store" })
    .then(function (response) {
      if (!response.ok) throw new Error("Prefecture catalog HTTP " + response.status);
      return response.json();
    })
    .then(function (catalog) {
      const selectedId = selectedPrefectureId();
      const prefecture = catalog.prefectures.find(function (item) {
        return item.id === selectedId;
      }) || catalog.prefectures.find(function (item) {
        return item.id === catalog.default_prefecture;
      });
      if (!prefecture) throw new Error("Default prefecture is missing from catalog");

      document.body.dataset.prefecture = prefecture.id;
      document.documentElement.dataset.prefecture = prefecture.id;
      fillSelector(catalog, prefecture.id);
      if (document.getElementById(heroId)) updateHome(prefecture);
      else updateOtherPage(prefecture);
      syncInternalLinks(prefecture.id);
    })
    .catch(function (error) {
      console.error("[prefecture-switcher]", error);
      const select = document.getElementById(selectorId);
      if (select) {
        select.disabled = true;
        select.title = "都道府県情報を読み込めませんでした。ページを再読み込みしてください。";
      }
    });
})();

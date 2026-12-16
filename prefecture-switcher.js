(function(){
  const selected = new URLSearchParams(window.location.search).get("prefecture") === "shimane" ? "shimane" : "yamaguchi";
  const selector = document.getElementById("prefecture-select");
  window.syncPrefectureLinks = function(prefecture) {
    const value = prefecture === "shimane" ? "shimane" : "yamaguchi";
    document.querySelectorAll("a[href]").forEach(link => {
      const raw = link.getAttribute("href");
      if (!raw || raw.startsWith("#") || raw.startsWith("mailto:") || raw.startsWith("tel:")) return;
      try {
        const url = new URL(raw, window.location.href);
        if (url.origin !== window.location.origin) return;
        if (value === "shimane") url.searchParams.set("prefecture", "shimane");
        else url.searchParams.delete("prefecture");
        link.href = url.pathname + url.search + url.hash;
      } catch (error) {}
    });
  };
  if (selector) {
    selector.value = selected;
    if (!document.getElementById("prefecture-hero")) {
      selector.addEventListener("change", function() {
        const url = new URL(window.location.href);
        if (selector.value === "shimane") url.searchParams.set("prefecture", "shimane");
        else url.searchParams.delete("prefecture");
        window.location.assign(url.href);
      });
    }
  }
  window.syncPrefectureLinks(selected);
})();
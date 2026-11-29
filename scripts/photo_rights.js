/* Shared photo-rights validation for editorial review and isolated admin tests. */
(function (root) {
  "use strict";
  function validate(record) {
    var r = record || {};
    var missing = [];
    function httpUrl(value) {
      try {
        var url = new URL(String(value || ""));
        return url.protocol === "https:" || url.protocol === "http:";
      } catch (error) { return false; }
    }
    function add(label, ok) { if (!ok) missing.push(label); }
    add("写真URL", httpUrl(r.image_url));
    add("出典・許可確認先URL", httpUrl(r.image_source_url));
    add("写真クレジット", !!String(r.image_credit || "").trim());
    add("権利確認状態", ["許可確認済み", "利用条件確認済み"].indexOf(r.image_rights_status) >= 0);
    add("写真の権利者・許可元", !!String(r.image_rights_holder || "").trim());
    add("許可された掲載範囲", !!String(r.image_permission_scope || "").trim());
    var date = String(r.image_checked_at || "");
    var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
    var validDate = false;
    if (match) {
      var year = Number(match[1]), month = Number(match[2]), day = Number(match[3]);
      var parsed = new Date(year, month - 1, day);
      validDate = parsed.getFullYear() === year && parsed.getMonth() === month - 1 && parsed.getDate() === day;
    }
    add("権利確認日", validDate);
    add("許可・利用条件の確認メモ", !!String(r.image_permission_note || "").trim());
    return { valid: missing.length === 0, missing: missing };
  }
  root.YLUPhotoRights = { validate: validate };
})(typeof window !== "undefined" ? window : globalThis);

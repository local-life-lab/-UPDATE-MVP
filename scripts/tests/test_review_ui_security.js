"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const page = fs.readFileSync("admin/review.html", "utf8");
const validator = fs.readFileSync("scripts/photo_rights.js", "utf8");
const testPage = fs.readFileSync("admin/photo-rights-test.html", "utf8");

function requireText(source, value, label) {
  assert.ok(source.includes(value), "Missing security safeguard: " + label);
}

// Token entry and handling: transient password input, memory-only use, and clearing.
requireText(page, 'id="privateSyncToken" type="password" autocomplete="off"', "password token field");
requireText(page, 'var privateSyncToken="";', "in-memory token variable");
requireText(page, '"Authorization":"Bearer "+privateSyncToken', "Bearer authorization header");
requireText(page, 'fetch("https://api.github.com"+path', "HTTPS GitHub API origin");
assert.equal((page.match(/el\("privateSyncToken"\)\.value="";privateSyncToken="";/g) || []).length, 4,
  "Token must be cleared after each load/save success and failure path");
assert.ok(!/localStorage\.(?:setItem|getItem)\([^\n)]*privateSyncToken/.test(page),
  "Token must never be read from or written to localStorage");
assert.ok(!/sessionStorage\.(?:setItem|getItem)\([^\n)]*privateSyncToken/.test(page),
  "Token must never be read from or written to sessionStorage");

// Validate URLs before using source-provided links.
requireText(page, 'u.protocol==="https:"||u.protocol==="http:"', "HTTP(S)-only URL validation");
requireText(page, 'target="_blank" rel="noopener noreferrer"', "safe new-tab link attributes");

// Dynamic values interpolated into HTML must pass through the escaping helper.
requireText(page, 'var esc=function(v){return String(v==null?"":v).replace(/[&<>"\']/g', "HTML escaping helper");
[
  'esc(row.title||"タイトル未設定")',
  'esc(row.exclusion_reason||"理由不明")',
  'esc(row.source_name||"情報元不明")',
  'esc(row.body_excerpt||"本文抜粋なし")',
  'esc(d.title||"タイトル未設定")',
  'esc(d.municipality||d.municipality_group||"地域未特定")',
  'esc(d.body_excerpt||"本文抜粋なし。元記事を直接確認してください。")',
  'esc(r.headline||d.suggested_headline||d.title||"")',
  'esc(r.image_permission_note||"")'
].forEach((value) => requireText(page, value, "escaped dynamic HTML value: " + value));

// Photo-rights checks now live in the shared validator, not inline in review.html.
[
 'imageRightsHolder=el("imageRightsHolder").value.trim()',
 'imagePermissionScope=el("imagePermissionScope").value.trim()',
 'imageCheckedAt=el("imageCheckedAt").value',
 'imagePermissionNote=el("imagePermissionNote").value.trim()',
 'rec.image_rights_holder=imageApproved?imageRightsHolder:""',
 'rec.image_permission_scope=imageApproved?imagePermissionScope:""',
 'rec.image_checked_at=imageApproved?imageCheckedAt:""',
 'rec.image_permission_note=imageApproved?imagePermissionNote:""',
 'window.YLUPhotoRights.validate(',
 'imageUsageApproved',
 'scripts/photo_rights.js'
].forEach((value) => requireText(page, value, "photo-rights review persistence: " + value));
[
 'root.YLUPhotoRights = { validate: validate }',
 'url.protocol === "https:" || url.protocol === "http:"',
 'image_checked_at',
 'image_permission_note'
].forEach((value) => requireText(validator, value, "shared photo-rights validator: " + value));

// The manual test page is deliberately isolated from approval and private-repository sync.
[
 'ylu_photo_rights_test_v1',
 'test_only:true',
 'window.YLUPhotoRights.validate',
 '本番の審査候補・承認データ・非公開リポジトリ・公開処理には送信されません'
].forEach((value) => requireText(testPage, value, "isolated test page: " + value));
assert.ok(!testPage.includes("api.github.com"), "Test page must not call GitHub API");
assert.ok(!testPage.includes("privateSyncToken"), "Test page must not handle private sync tokens");
assert.ok(!testPage.includes("approved_ids"), "Test page must not manipulate approval IDs");
console.log("Admin token handling, safe rendering, shared photo-rights validation, and isolated test page checks passed.");

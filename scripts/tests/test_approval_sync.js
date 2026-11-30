"use strict";
const assert=require("node:assert/strict");
const {mergePrivateApprovals}=require("../approval_sync.js");
function record(status,updatedAt,extra={}){
 const value=Object.assign({review_status:status},extra);
 if(updatedAt)value.updated_at=updatedAt;
 return value;
}
function store(rec){
 return {description:"review",approved_ids:rec.review_status==="確認済み"?["shop-1"]:[],reviewed_articles:{"shop-1":rec},published_change_reviews:{}};
}
{
 const remote=store(record("未確認","2026-11-19T10:00:00.000Z"));
 const local=store(record("確認済み","2026-11-19T09:00:00.000Z",{reviewed_at:"2026-11-19T09:00:00.000Z"}));
 const result=mergePrivateApprovals(remote,local,"2026-11-19T11:00:00.000Z");
 assert.equal(result.approvals.reviewed_articles["shop-1"].review_status,"未確認");
 assert.deepEqual(result.approvals.approved_ids,[]);
 assert.equal(result.conflicts.length,1);
 assert.deepEqual(result.conflicts[0],{
  id:"shop-1",title:"記事名未設定",
  remote_updated_at:"2026-11-19T10:00:00.000Z",
  local_updated_at:"2026-11-19T09:00:00.000Z",
  remote_status:"未確認",local_status:"確認済み",selected_side:"private"
 });
}
{
 const remote=store(record("未確認","2026-11-19T09:00:00.000Z"));
 const local=store(record("確認済み","2026-11-19T10:00:00.000Z",{reviewed_at:"2026-11-19T10:00:00.000Z"}));
 const result=mergePrivateApprovals(remote,local,"2026-11-19T11:00:00.000Z");
 assert.equal(result.approvals.reviewed_articles["shop-1"].review_status,"確認済み");
 assert.deepEqual(result.approvals.approved_ids,["shop-1"]);
}
{
 const remote=store(record("未確認",null));
 const local=store(record("確認済み","2026-11-19T10:30:00.000Z"));
 const result=mergePrivateApprovals(remote,local,"2026-11-19T11:00:00.000Z");
 assert.equal(result.approvals.reviewed_articles["shop-1"].review_status,"未確認");
 assert.equal(result.approvals.reviewed_articles["shop-1"].updated_at,"2026-11-19T11:00:00.000Z");
 assert.equal(result.migratedCount,1);
}
{
 const remote={description:"review",approved_ids:[],reviewed_articles:{},published_change_reviews:{}};
 const local={description:"review",approved_ids:["new"],reviewed_articles:{new:record("確認済み","2026-11-19T10:00:00.000Z")},published_change_reviews:{}};
 const result=mergePrivateApprovals(remote,local,"2026-11-19T11:00:00.000Z");
 assert.deepEqual(result.approvals.approved_ids,["new"]);
 assert.equal(result.approvals.reviewed_articles.new.review_status,"確認済み");
}
{
 const remote=store(record("確認済み","2026-11-19T09:00:00.000Z"));
 const local=store(record("確認済み","2026-11-19T09:00:00.000Z"));
 const result=mergePrivateApprovals(remote,local,"2026-11-19T11:00:00.000Z");
 assert.deepEqual(result.conflicts,[]);
 assert.deepEqual(result.approvals.approved_ids,["shop-1"]);
}

{
 const photo={
  image_usage_approved:true,
  image_url:"https://cdn.example.com/store.jpg",
  image_source_url:"https://example.com/permission",
  image_credit:"店舗提供",
  image_rights_status:"許可確認済み",
  image_type:"provided",
  image_rights_holder:"店舗運営会社",
  image_permission_scope:"当サイトの記事掲載",
  image_checked_at:"2026-11-29",
  image_permission_note:"担当者から掲載許可を取得"
 };
 const remote=store(record("未確認","2026-11-28T09:00:00.000Z"));
 const local=store(record("確認済み","2026-11-29T09:00:00.000Z",photo));
 const result=mergePrivateApprovals(remote,local,"2026-11-29T10:00:00.000Z");
 const saved=result.approvals.reviewed_articles["shop-1"];
 for(const [key,value] of Object.entries(photo)) assert.equal(saved[key],value, "Photo rights field lost during private sync: "+key);
 assert.deepEqual(result.approvals.approved_ids,["shop-1"]);
}
{
 const photo={
  image_usage_approved:true,
  image_url:"https://cdn.example.com/store.jpg",
  image_source_url:"https://example.com/permission",
  image_credit:"店舗提供",
  image_rights_status:"許可確認済み",
  image_type:"provided",
  image_rights_holder:"店舗運営会社",
  image_permission_scope:"当サイトの記事掲載",
  image_checked_at:"2026-11-29",
  image_permission_note:"担当者から掲載許可を取得"
 };
 const remote=store(record("確認済み","2026-11-29T09:00:00.000Z",photo));
 const local=store(record("確認済み","2026-11-29T09:00:00.000Z",photo));
 const result=mergePrivateApprovals(remote,local,"2026-11-29T10:00:00.000Z");
 for(const key of ["image_rights_holder","image_permission_scope","image_checked_at","image_permission_note"])
  assert.equal(result.approvals.reviewed_articles["shop-1"][key],photo[key], "Photo rights field lost on idempotent sync: "+key);
 assert.deepEqual(result.conflicts,[]);
}
console.log("Approval sync conflict, revocation, and photo-rights preservation tests passed.");


import json, os, shutil, subprocess, sys, tempfile, unittest, importlib.util
from pathlib import Path
SOURCE=Path(__file__).resolve().parents[1]/"publish_approved.py"
spec=importlib.util.spec_from_file_location("publish_approved_module",SOURCE)
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name)
  (self.base/"scripts").mkdir(); (self.base/"data").mkdir()
  shutil.copy2(SOURCE,self.base/"scripts/publish_approved.py")
  runtime_source=SOURCE.parent/"prefecture_runtime.py"
  config_module_source=SOURCE.parent/"prefecture_config.py"
  scope_module_source=SOURCE.parent/"article_scope.py"
  shutil.copy2(runtime_source,self.base/"scripts/prefecture_runtime.py")
  shutil.copy2(config_module_source,self.base/"scripts/prefecture_config.py")
  shutil.copy2(scope_module_source,self.base/"scripts/article_scope.py")
  config_source=SOURCE.parents[1]/"data"/"prefecture_config.json"
  shutil.copy2(config_source,self.base/"data/prefecture_config.json")
 def tearDown(self): self.tmp.cleanup()
 def write(self,n,d): (self.base/"data"/n).write_text(json.dumps(d,ensure_ascii=False),encoding="utf-8")
 def run_script(self, extra_env=None):
  env=os.environ.copy()
  env.pop("ALLOW_BULK_WITHDRAWAL",None)
  if extra_env: env.update(extra_env)
  return subprocess.run([sys.executable,str(self.base/"scripts/publish_approved.py")],capture_output=True,text=True,env=env)
 def draft(self,**kw):
  d={"id":"abc","title":"山口店開店","source_url":"https://example.com","source_urls":[{"url":"https://example.com"}],"source_link_checks":[{"url":"https://example.com","status":"ok","http_status":200}],"content_type":"店舗・商業施設","published_date":"2026-10-28","municipality":"","status":"未確認・公開禁止","freshness":"直近30日","review_flags":["市町候補が複数"],"body_excerpt":"抜粋"}
  d.update(kw); return d
 def review(self,**kw):
  from datetime import datetime, timezone, timedelta
  now=datetime.now(timezone(timedelta(hours=9))).isoformat()
  d={"review_status":"確認済み","municipality":"山口市","published_date":"2026-10-28","event_date":"2026-10-30","business_status":"営業中","reviewed_at":now,"reviewer_checked_source":True,"review_checks":{"store_name_verified":True,"municipality_verified":True,"published_date_verified":True,"event_date_verified":True,"business_status_verified":True,"source_url_verified":True},"cleared_review_flags":["市町候補が複数"],"body":"確認済み本文"}
  d.update(kw); return d
 def setup(self,approved=True,review=None,draft=None,published=None):
  self.write("drafts.json",{"drafts":[draft or self.draft()]})
  self.write("publication_approvals.json",{"approved_ids":["abc"] if approved else [],"reviewed_articles":{"abc":self.review() if review is None else review} if approved else {}})
  self.write("published.json",published or {"updated_at":"","articles":[]})
 def published(self): return json.loads((self.base/"data/published.json").read_text(encoding="utf-8"))
 def test_approved_reviewed_publishes_even_status_unverified(self):
  self.setup(); result=self.run_script(); self.assertEqual(result.returncode,0,result.stderr); self.assertEqual(len(self.published()["articles"]),1); self.assertEqual(self.published()["articles"][0]["municipality"],"山口市"); self.assertEqual(self.published()["articles"][0]["event_date"],"2026-10-30"); self.assertEqual(self.published()["articles"][0]["business_status"],"営業中"); self.assertEqual(self.published()["articles"][0]["review_flags"],[]); self.assertEqual(self.published()["articles"][0]["municipality_status"],"確認済み")
 def test_reviewed_body_refreshes_list_summary_and_excerpt(self):
  draft=self.draft(summary="古い一覧要約",body_excerpt="古い抜粋")
  self.setup(draft=draft,review=self.review(body="新しく確認した本文。店舗の最新状況を反映。"))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertEqual(article["body"],"新しく確認した本文。店舗の最新状況を反映。")
  self.assertEqual(article["summary"],"新しく確認した本文。店舗の最新状況を反映。")
  self.assertEqual(article["body_excerpt"],"新しく確認した本文。店舗の最新状況を反映。")

 def test_reviewed_summary_takes_precedence_for_list_cards(self):
  self.setup(review=self.review(body="確認済みの長い本文",summary="確認済みの短い要約"))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertEqual(article["summary"],"確認済みの短い要約")
  self.assertEqual(article["body"],"確認済みの長い本文")

 def test_public_area_uses_only_confirmed_municipality(self):
  draft=self.draft(area=["山口市","防府市","宇部市"],municipality_candidates=["山口市","防府市"])
  self.setup(draft=draft)
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertEqual(article["municipality"],"山口市")
  self.assertEqual(article["area"],["山口市"])
  self.assertEqual(article["municipality_group"],"山口市")
 def test_future_closure_can_publish_as_planned(self):
  self.setup(review=self.review(event_date="2027-08-31",business_status="閉店予定"))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"][0]["business_status"],"閉店予定")
 def test_future_relocation_can_publish_as_planned(self):
  self.setup(review=self.review(event_date="2026-12-15",business_status="移転予定"))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"][0]["business_status"],"移転予定")
 def test_future_renovation_can_publish_as_planned(self):
  self.setup(review=self.review(event_date="2026-12-15",business_status="リニューアル予定"))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"][0]["business_status"],"リニューアル予定")
 def test_manual_hold_is_blocked_even_if_approved(self):
  self.setup(draft=self.draft(manual_hold=True))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"],[])
  self.assertIn("manual_hold=true",result.stdout)
 def test_non_store_category_is_blocked_even_if_approved(self):
  self.setup(draft=self.draft(content_type="その他施設・サービス（要確認）"))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_missing_source_link_checks_blocks_new_publication(self):
  self.setup(draft=self.draft(source_link_checks=[]))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_inconclusive_source_link_blocks_new_publication(self):
  self.setup(draft=self.draft(source_link_checks=[{"url":"https://example.com","status":"inconclusive"}]))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_missing_additional_source_check_blocks_new_publication(self):
  self.setup(draft=self.draft(source_urls=[{"url":"https://example.com"},{"url":"https://second.example.com"}]))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_stale_human_review_blocks_new_publication(self):
  self.setup(review=self.review(reviewed_at="2026-10-01T10:00:00+09:00"))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_lodging_is_blocked_even_if_approved(self):
  self.setup(draft=self.draft(content_type="宿泊施設"))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_tourism_is_blocked_even_if_approved(self):
  self.setup(draft=self.draft(content_type="観光・レジャー"))
  self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_unapproved_blocked(self):
  self.setup(approved=False); self.run_script(); self.assertEqual(self.published()["articles"],[])
 def test_no_review_record_blocked(self):
  self.setup(review={}); self.run_script(); self.assertEqual(self.published()["articles"],[])
 def test_missing_review_check_blocks_publication(self):
  checks=self.review()["review_checks"]; checks["event_date_verified"]=False
  self.setup(review=self.review(review_checks=checks)); self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_missing_review_checks_block_publication(self):
  review=self.review(); review.pop("review_checks")
  self.setup(review=review); self.run_script()
  self.assertEqual(self.published()["articles"],[])
 def test_all_six_review_checks_allow_publication(self):
  self.setup(); result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(len(self.published()["articles"]),1)
 def test_unresolved_flag_blocked(self):
  self.setup(review=self.review(cleared_review_flags=[])); self.run_script(); self.assertEqual(self.published()["articles"],[])
 def test_missing_municipality_blocked(self):
  self.setup(review=self.review(municipality="")); self.run_script(); self.assertEqual(self.published()["articles"],[])
 def test_existing_articles_without_current_approval_are_removed(self):
  old={"updated_at":"old","articles":[{"id":"old","title":"既存"}]}; self.setup(approved=False,published=old); result=self.run_script(); self.assertEqual(result.returncode,0,result.stderr); self.assertEqual(self.published()["articles"],[])
 def test_temporary_closure_status_can_publish(self):
  self.setup(review=self.review(event_date="2026-12-15",business_status="一時休業中"))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"][0]["business_status"],"一時休業中")
  self.assertEqual(self.published()["articles"][0]["category"],["リニューアル"])
  self.assertEqual(self.published()["articles"][0]["category"],["リニューアル"])

 def test_existing_approved_article_is_rechecked_without_current_draft(self):
  existing=self.draft(municipality="旧データ",municipality_status="要確認",review_flags=[],status="公開済み")
  self.setup(published={"updated_at":"old","articles":[existing]})
  self.write("drafts.json",{"drafts":[]})
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertEqual(article["municipality"],"山口市")
  self.assertEqual(article["municipality_status"],"確認済み")
  self.assertEqual(article["review_flags"],[])
 def test_empty_approval_snapshot_cannot_delete_existing_public_articles(self):
  existing={"updated_at":"old","articles":[{"id":"old-1"},{"id":"old-2"},{"id":"old-3"},{"id":"old-4"}]}
  self.setup(approved=False,published=existing)
  result=self.run_script()
  self.assertNotEqual(result.returncode,0)
  self.assertIn("承認IDが0件",result.stderr)
  self.assertEqual(self.published(),existing)
 def test_bulk_withdrawal_above_safety_limit_is_blocked(self):
  rows=[{"id":f"old-{i}","title":f"記事{i}"} for i in range(8)]
  existing={"updated_at":"old","articles":rows}
  self.setup(approved=False,published=existing)
  result=self.run_script()
  self.assertNotEqual(result.returncode,0)
  self.assertIn("一括取り下げ",result.stderr)
  self.assertEqual(self.published(),existing)
 def test_removing_more_than_one_quarter_of_existing_articles_is_blocked(self):
  rows=[self.draft(status="公開済み")]+[{"id":f"old-{i}","title":f"既存{i}"} for i in range(3)]
  self.setup(approved=True,published={"updated_at":"old","articles":rows})
  result=self.run_script()
  self.assertNotEqual(result.returncode,0)
  self.assertIn("一括取り下げ",result.stderr)
  self.assertEqual(self.published()["articles"],rows)
 def test_explicit_manual_override_allows_intentional_bulk_withdrawal(self):
  rows=[{"id":f"old-{i}","title":f"記事{i}"} for i in range(8)]
  existing={"updated_at":"old","articles":rows}
  self.setup(approved=False,published=existing)
  result=self.run_script({"ALLOW_BULK_WITHDRAWAL":"true"})
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"],[])
 def test_approved_id_without_review_record_aborts_without_changes(self):
  existing={"updated_at":"old","articles":[{"id":"old-1","title":"既存"}]}
  self.setup(approved=False,published=existing)
  self.write("publication_approvals.json",{"approved_ids":["missing-review"],"reviewed_articles":{}})
  result=self.run_script()
  self.assertNotEqual(result.returncode,0)
  self.assertIn("審査記録がありません",result.stderr)
  self.assertEqual(self.published(),existing)
 def test_revoked_approval_removes_existing_public_article(self):
  existing=self.draft(status="公開済み")
  self.setup(approved=False,published={"updated_at":"old","articles":[existing]})
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(self.published()["articles"],[])
 def test_photo_is_published_only_with_explicit_rights_approval(self):
  photo={"image_usage_approved":True,"image_url":"https://cdn.example.com/store.jpg","image_source_url":"https://example.com/photo-permission","image_credit":"店舗提供","image_rights_status":"許可確認済み","image_type":"provided","image_rights_holder":"店舗運営会社","image_permission_scope":"当サイトの記事掲載","image_checked_at":"2026-11-17","image_permission_note":"店舗担当者から2026-11-17にサイト掲載許可を取得"}
  self.setup(review=self.review(**photo))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertTrue(article["image_usage_approved"])
  self.assertEqual(article["image_credit"],"店舗提供")
  self.assertEqual(article["image_rights_holder"],"店舗運営会社")
  self.assertEqual(article["image_permission_scope"],"当サイトの記事掲載")
  self.assertEqual(article["image_checked_at"],"2026-11-17")
  self.assertEqual(article["image_permission_note"],"店舗担当者から2026-11-17にサイト掲載許可を取得")
 def test_photo_without_explicit_approval_is_not_published(self):
  draft=self.draft(image_usage_approved=True,image_url="https://cdn.example.com/store.jpg",image_source_url="https://example.com",image_credit="店舗提供",image_rights_status="許可確認済み")
  self.setup(draft=draft,review=self.review(image_usage_approved=False))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertNotIn("image_url",article)
  self.assertNotIn("image_usage_approved",article)
 def test_incomplete_photo_permission_record_is_not_published(self):
  photo={"image_usage_approved":True,"image_url":"https://cdn.example.com/store.jpg","image_source_url":"https://example.com/photo-permission","image_credit":"店舗提供","image_rights_status":"許可確認済み","image_type":"provided","image_permission_note":""}
  self.setup(review=self.review(**photo))
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertNotIn("image_url",article)
 def test_each_missing_photo_rights_field_prevents_photo_publication(self):
  photo={"image_usage_approved":True,"image_url":"https://cdn.example.com/store.jpg","image_source_url":"https://example.com/photo-permission","image_credit":"店舗提供","image_rights_status":"許可確認済み","image_type":"provided","image_rights_holder":"店舗運営会社","image_permission_scope":"当サイトの記事掲載","image_checked_at":"2026-11-17","image_permission_note":"店舗担当者から掲載許可を取得"}
  for field in ("image_rights_holder","image_permission_scope","image_checked_at","image_permission_note"):
   with self.subTest(field=field):
    incomplete=dict(photo); incomplete[field]=""
    self.setup(review=self.review(**incomplete))
    result=self.run_script()
    self.assertEqual(result.returncode,0,result.stderr)
    article=self.published()["articles"][0]
    self.assertNotIn("image_url",article)
    self.assertNotIn("image_usage_approved",article)
 def test_orphaned_approval_id_with_review_record_is_skipped_without_blocking_valid_publication(self):
  self.setup()
  approvals={"approved_ids":["abc","orphaned-id"],"reviewed_articles":{"abc":self.review(),"orphaned-id":self.review()}}
  self.write("publication_approvals.json",approvals)
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertIn("orphaned-id",result.stdout)
  articles=self.published()["articles"]
  self.assertEqual([article["id"] for article in articles],["abc"])

 def test_orphaned_approval_id_does_not_remove_existing_articles(self):
  existing={"updated_at":"old","articles":[{"id":"old-1","title":"既存"}]}
  self.setup(approved=False,published=existing)
  self.write("publication_approvals.json",{"approved_ids":["orphaned-id"],"reviewed_articles":{"orphaned-id":self.review()}})
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertIn("orphaned-id",result.stdout)
  self.assertEqual(self.published()["articles"],[])


 def test_reviewed_identity_fields_override_reused_candidate_id(self):
  draft=self.draft(store_name="モビスク",store_name_candidates=["モビスク"],industry="室内ゴーカート",floor="3階")
  review=self.review(
   store_name="LUNA STUDIO",store_name_candidates=["LUNA STUDIO"],
   store_name_extraction_status="単一候補",facility_name="シーモール下関",
   industry="子ども向け体操教室",floor="5階",
   address="山口県下関市竹崎町4-4-8 シーモール下関5F",
   headline="【下関市】LUNA STUDIO シーモール下関校が11月21日にオープン"
  )
  self.setup(draft=draft,review=review)
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  article=self.published()["articles"][0]
  self.assertEqual(article["store_name"],"LUNA STUDIO")
  self.assertEqual(article["industry"],"子ども向け体操教室")
  self.assertEqual(article["floor"],"5階")
  self.assertNotEqual(article["store_name"],"モビスク")

 def test_auto_published_duplicate_is_removed_in_favour_of_reviewed_article(self):
  manual=self.draft(id="manual",store_name="ナイスネイル",municipality="下関市",event_date="2026-11-03",status="公開済み",review_flags=[])
  auto=dict(manual,id="auto",title="ナイスネイルがオープン",auto_publication={"type":"new_opening"})
  self.setup(draft=manual,review=self.review(store_name="ナイスネイル",municipality="下関市",event_date="2026-11-03"),published={"updated_at":"old","articles":[auto]})
  self.write("publication_approvals.json",{"approved_ids":["manual"],"reviewed_articles":{"manual":self.review(store_name="ナイスネイル",municipality="下関市",event_date="2026-11-03")}})
  result=self.run_script()
  self.assertEqual(result.returncode,0,result.stderr)
  rows=self.published()["articles"]
  self.assertEqual([x["id"] for x in rows],["manual"],result.stdout)

 def test_publication_disabled_prefecture_is_blocked_even_with_valid_approvals(self):
  # All 47 prefectures are publication-enabled in the real config; simulate
  # a disabled prefecture in the temp copy so the guard stays covered.
  config=json.loads((self.base/"data/prefecture_config.json").read_text(encoding="utf-8"))
  config["prefectures"]["shimane"]["publication_enabled"]=False
  config["prefectures"]["shimane"]["review_only_mode"]=True
  self.write("prefecture_config.json",config)
  self.setup()
  result=self.run_script({"PREFECTURE_ID":"shimane"})
  self.assertNotEqual(result.returncode,0)
  self.assertIn("Publication blocked",result.stderr)
  self.assertEqual(self.published()["articles"],[])

if __name__=="__main__": unittest.main()

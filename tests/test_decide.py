"""決策與草稿規劃的回歸測試。只用虛構資料（example.com、假名），不碰 Outlook。

執行：runtime\\python\\python.exe -B -I -X utf8 -m unittest discover -s tests -p "test_*.py"
"""
import json, sys, tempfile, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'app'
sys.path[:0] = [str(APP / 'decide'), str(APP / 'core'), str(APP)]
import decide as D          # noqa: E402
import compose as C         # noqa: E402

OWN = 'sales@example-own.test'


def row(**kw):
    """一封虛構來信的決策輸入（等同 Get-DecisionInput 的輸出）。"""
    r = dict(id='t1', time='2026-01-05T09:00:00', thread='', subject='詢問', sender='',
             address='buyer@example.com', blocked=False, direct=True, origin='external',
             toCount=1, selfNames=['sales'], attachments=0, flagged=False, truncated=False,
             body='您好，\n請問這個品項的交期是否可以提前？\n謝謝')
    r.update(kw)
    return r


class NoPersonalRules(unittest.TestCase):
    """每個測試都改用暫存的規則檔，絕不讀取使用者自己的 reply-rules.json。"""
    rules = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._file = D.RULES_FILE
        D.RULES_FILE = Path(self.tmp.name) / 'reply-rules.json'
        if self.rules is not None:
            D.RULES_FILE.write_text(json.dumps(self.rules, ensure_ascii=False), 'utf-8')
        D._rules_cache[:] = [None, None]

    def tearDown(self):
        D.RULES_FILE = self._file
        D._rules_cache[:] = [None, None]
        self.tmp.cleanup()


class SafetyGates(NoPersonalRules):
    def test_cc_only_is_not_drafted(self):
        r = D.decide(row(direct=False))
        self.assertEqual(r['action'], '待確認')
        self.assertFalse(r['plans'])

    def test_blocked_or_truncated_needs_review(self):
        self.assertEqual(D.decide(row(blocked=True))['action'], '待確認')
        self.assertEqual(D.decide(row(truncated=True, body=''))['action'], '待確認')

    def test_do_not_forward_is_held(self):
        r = D.decide(row(body='請協助報價，此信請勿轉寄給其他人。'))
        self.assertEqual(r['action'], '待確認')
        self.assertIn('轉寄限制', r['reason'])

    def test_sensitive_payment_change_is_held(self):
        r = D.decide(row(body='我們的匯款帳戶已更改，請更新付款資料。'))
        self.assertEqual(r['action'], '待確認')

    def test_cancel_and_on_hold(self):
        for body in ('這張詢價先暫緩，請先不要處理。', '請取消上次的需求。', 'Please put this on hold.'):
            self.assertEqual(D.decide(row(body=body))['action'], '待確認', body)

    def test_no_reply_needed_can_archive(self):
        r = D.decide(row(subject='資料更新', body='僅供知悉，無需處理。', attachments=0, flagged=False))
        self.assertEqual(r['action'], '建議歸檔')

    def test_no_reply_with_attachment_is_not_archived(self):
        r = D.decide(row(subject='資料更新', body='僅供知悉，無需處理。', attachments=1))
        self.assertNotEqual(r['action'], '建議歸檔')

    def test_multi_department_clues_need_owner(self):
        body = '請問交期是否可以提前？另外請確認新版圖面的規格。'
        r = D.decide(row(subject='交期與圖面', body=body))
        self.assertEqual(r['action'], '待確認')
        self.assertFalse(r['plans'])

    def test_quality_complaint_takes_priority_over_other_departments(self):
        body = '請問交期是否可以提前？另外上批貨有不良品，請協助確認品質問題。'
        r = D.decide(row(subject='交期與品質', body=body))
        self.assertEqual(r['action'], '回覆＋轉發')
        self.assertTrue(r['plans'][1]['to'].startswith('品保'))


class Routing(NoPersonalRules):
    def test_external_rfq_with_drawing_goes_to_engineering(self):
        r = D.decide(row(subject='詢價', body='請報價，附件為圖面與規格，請確認可行性。', attachments=1))
        self.assertEqual(r['action'], '回覆＋轉發')
        self.assertEqual([p['kind'] for p in r['plans']], ['回覆', '轉發'])
        self.assertTrue(r['plans'][1]['to'].startswith('工程'))

    def test_delivery_question_goes_to_production(self):
        r = D.decide(row(subject='交期確認', body='請問這張訂單的交期可以提前嗎？'))
        self.assertEqual(r['action'], '回覆＋轉發')
        self.assertTrue(r['plans'][1]['to'].startswith('生管'))

    def test_same_subject_different_sender_decided_independently(self):
        a = D.decide(row(id='a', address='a@example.com', subject='詢價', body='請報價，附圖面與規格。'))
        b = D.decide(row(id='b', address='b@example.org', subject='詢價', body='請報價，附圖面與規格。'))
        self.assertEqual(a['action'], b['action'])
        self.assertNotEqual(a['plans'][0]['key'], b['plans'][0]['key'])


class Compose(NoPersonalRules):
    def test_reply_draft_text_and_tag(self):
        plan = C.compose(row(subject='一般詢問', body='請問可以提供型錄嗎？'), {})
        self.assertEqual(plan['tag'], '待回覆')
        self.assertEqual([d['kind'] for d in plan['drafts']], ['reply'])
        self.assertTrue(plan['drafts'][0]['text'].startswith('您好'))

    def test_english_mail_gets_english_reply(self):
        plan = C.compose(row(subject='Question', body='Hello,\nCould you send us the catalog?\nThanks'), {})
        self.assertTrue(plan['drafts'][0]['text'].startswith('Hello'))

    def test_held_mail_has_no_drafts(self):
        plan = C.compose(row(body='此信請勿轉寄。請報價。'), {})
        self.assertEqual(plan, {'tag': '待確認', 'drafts': []})


class PersonalRulesNever(NoPersonalRules):
    rules = {'never': ['@example.com']}

    def test_never_sender_is_skipped(self):
        plan = C.compose(row(), {})
        self.assertEqual(plan['tag'], '依規則略過')
        self.assertFalse(plan['drafts'])

    def test_more_specific_always_wins(self):
        D.RULES_FILE.write_text(json.dumps({'never': ['@example.com'], 'always': ['vip@example.com']}), 'utf-8')
        D._rules_cache[:] = [None, None]
        r = D.decide(row(address='vip@example.com'))
        self.assertNotEqual(r['action'], '依規則略過')


class PersonalRulesSkipForward(NoPersonalRules):
    rules = {'skipForward': True}

    def test_skip_forward_keeps_only_reply(self):
        r = D.decide(row(subject='詢價', body='請報價，附圖面與規格。', attachments=1))
        self.assertEqual(r['action'], '回覆')
        self.assertEqual([p['kind'] for p in r['plans']], ['回覆'])


class BrokenRulesFallBackToDefaults(NoPersonalRules):
    def test_broken_rules_file(self):
        D.RULES_FILE.write_text('{not json', 'utf-8')
        D._rules_cache[:] = [None, None]
        self.assertTrue(D.personal_rules().get('_broken'))
        self.assertEqual(D.decide(row(direct=False))['action'], '待確認')


if __name__ == '__main__':
    unittest.main()

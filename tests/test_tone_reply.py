"""AI 語氣回信的檢查規則：要求方向、中文數字、前一封自己寫的信。只用虛構資料，不啟動 AI 模型。"""
import sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'local_ai' / 'tone'))
import reply as R           # noqa: E402

PHOTO = 'my customer ask me for a picture with PE-film.\nPlease send it to me.\n\nMany thanks!'
HOURS = '佳玲你好,\n\n圖面如附請確認。\n\n胡小雲'
SUBJ = 'RE: AB14912 to AB14918 工時'


class Mirrored(unittest.TestCase):
    def test_reversed(self):
        for inc, sub, out in [
            (PHOTO, 'Bundling', 'Hi Clara,\nPlease send us the picture with PE-film. Thank you.'),
            (HOURS, SUBJ, '小雲你好，\n請確認這七個附件的工時，謝謝。'),
            (HOURS, SUBJ, '小雲你好，\n圖面請確認，謝謝。'),
            ('我的客戶想看有包 PE 膜的照片,麻煩寄給我,謝謝!', '包裝', '您好:\n請提供相關照片,謝謝!'),
            ('請提供這批貨的檢驗報告,客戶在催。', '報告', '您好:\n請提供檢驗報告,謝謝!'),
            ('Could you please provide the test report for this cable?', 'Report', 'Please provide the test report.'),
        ]:
            with self.subTest(out=out):
                self.assertTrue(R.mirrored(inc, sub, out))

    def test_normal(self):
        for inc, sub, out in [
            (PHOTO, 'Bundling', 'Hi Clara,\nWe will check and send you the picture with PE-film.'),
            (HOURS, SUBJ, '收到,我確認後回覆您,謝謝!'),
            ('請提供這批貨的檢驗報告。', '報告', '我會請工程提供檢驗報告後回覆您。'),
            ('請提供線材報價,謝謝', '詢價', '請提供圖面以便報價,謝謝'),
            ('Please provide a quotation for this cable.', 'RFQ', 'Please send us the drawing of the cable.'),
            ('Please quote this cable.', 'RFQ', 'Please confirm the cable length.'),
            ('附件是新版圖面,請查收。', '圖面', '收到,請確認樣品何時寄出,謝謝!'),
        ]:
            with self.subTest(out=out):
                self.assertFalse(R.mirrored(inc, sub, out))


class Numbers(unittest.TestCase):
    def test_invented(self):
        self.assertEqual(R.invented('請確認這七個附件', SUBJ), ['七'])
        self.assertEqual(R.invented('共 7 個', SUBJ), ['7'])
        self.assertEqual(R.invented('十二張圖', '圖面 3 張'), ['十二'])

    def test_known(self):
        self.assertEqual(R.invented('七個附件', '附上 7 個檔案'), [])
        self.assertEqual(R.invented('7 個附件', '附上七個檔案'), [])
        self.assertEqual(R.invented('十二張', '共 12 張'), [])
        self.assertEqual(R.invented('有一個問題，請等一下', ''), [])


class Previous(unittest.TestCase):
    BODY = HOURS + '\n\nFrom: MSL 王佳玲 <me@example.test>\nSent: Monday\nTo: x\nCc: y\nSubject: s\n\n小雲你好,\n請幫忙盡快提供此圖面，謝謝\n\nFrom: 別人 <z@example.com>\nSubject: old\n\n更早的信'

    def test_mine(self):
        got = R.previous(self.BODY, ['me@example.test'])
        self.assertIn('請幫忙盡快提供此圖面', got)
        self.assertNotIn('更早的信', got)
        self.assertNotIn('Subject', got)

    def test_not_mine(self):
        self.assertEqual(R.previous(self.BODY, ['e@example.test']), '')
        self.assertEqual(R.previous(HOURS, ['me@example.test']), '')


class Retry(unittest.TestCase):
    def run_with(self, *outs):
        job = dict(subject='Bundling', name='Clara', address='c@example.com', time='2026-12-21T00:00:00', body=PHOTO,
                   pool=[dict(to=['c@example.com'], time='2026-12-01T00:00:00', conv='x', subject='s', text='Noted, thanks.', kind='一般')])
        with mock.patch.object(R, 'generate', side_effect=outs) as g:
            return R.reply(job), g.call_count

    def test_retry_then_ok(self):
        out, n = self.run_with('Please send us the picture.', 'We will send you the picture.')
        self.assertEqual((out['text'], n), ('We will send you the picture.', 2))

    def test_fallback_to_template(self):
        out, n = self.run_with('Please send us the picture.', 'Please send the picture.')
        self.assertEqual((out, n), ({'skip': 'AI 把要求寫反'}, 2))

    def test_good_first_time(self):
        self.assertEqual(self.run_with('We will send you the picture.')[1], 1)


if __name__ == '__main__':
    unittest.main()

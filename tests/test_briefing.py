"""早報「今日跟進事項」逐封列出信件的回歸測試。只用虛構資料，不碰 Outlook。"""
import re, sys, unittest
from collections import Counter
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'app'
sys.path[:0] = [str(APP)]
from briefing import executive as E, summary as S      # noqa: E402

MARK = 'mail:([0-9A-F]{64})'


def case(n, label, opened='2026-01-05T09:00:00'):
    op = dict(kind='reply', token=f't{n}')
    return f'C{n}', dict(source=f'{n:064X}', label=f'{label} · C{n}', opened=opened, ops={'o': op}, uncertain={},
                         rows=[('o', 'B', 'verified', opened or '2026-01-05T09:00:00', None, None)],
                         branches={}, needs=None)


def page(cases):
    metrics = []
    S.daily(date(2026, 1, 6), dict(cases), {}, {}, metrics)
    return E.render(date(2026, 1, 6), metrics, ({}, Counter(), Counter()))


class Subjects(unittest.TestCase):
    def test_every_mail_listed_under_its_contact(self):
        html = page([case(1, 'Ann', '2026-01-06T09:00:00'), case(2, 'Ann'), case(3, 'Bob')])
        self.assertIn('Ann　回覆　2 件', html)
        self.assertEqual(html.count('<!--mail:'), 3)
        ann = html.split('Ann　')[1].split('</table>')[0]
        self.assertEqual([int(x, 16) for x in re.findall(MARK, ann)], [2, 1])   # 舊的在前
        self.assertIn('01/05　', ann)

    def test_beyond_eight_groups_still_listed(self):
        html = page([case(i, f'P{i}') for i in range(1, 13)])
        self.assertIn('另有 4 件', html)
        self.assertEqual(len(set(re.findall(MARK, html))), 12)

    def test_moved_mail_not_listed(self):
        a, b = case(1, 'Ann'), case(2, 'Bob')
        a[1]['moved'] = True
        html = page([a, b])
        self.assertEqual([int(x, 16) for x in re.findall(MARK, html)], [2])
        self.assertNotIn('Ann', html)
        self.assertIn('1 件', html)
        self.assertIn('Ann', S.daily(date(2026, 1, 6), dict([a, b]), {}, {}, []))   # 日報仍保留

    def test_deleted_mail_not_listed(self):
        a, b = case(1, 'Ann'), case(2, 'Bob')
        a[1]['deleted'] = True
        self.assertEqual([int(x, 16) for x in re.findall(MARK, page([a, b]))], [2])

    def test_missing_received_time(self):
        html = page([case(1, 'Ann', None), case(2, 'Ann')])
        self.assertEqual(html.count('<!--mail:'), 2)


if __name__ == '__main__':
    unittest.main()

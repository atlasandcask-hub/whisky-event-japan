import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import sync_events as sync

SOURCE = ROOT / 'tests/fixtures/sheet_public_2026-11-05.csv'
BEFORE = ROOT / 'tests/fixtures/events_before_2026-11-05.json'


def encode(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.events = json.loads((ROOT / 'tests/fixtures/events_after_2026-11-05.json').read_text())
        self.rows = list(csv.DictReader(io.StringIO(SOURCE.read_text())))

    def build(self, rows=None, events=None):
        return sync.build_events(encode(self.rows if rows is None else rows),
                                 self.events if events is None else events)

    def test_variable_date_labels_preserved(self):
        labels = {
            '2023年歳暮初出／2026歳暮掲載': '2026-12-05',
            '過去発売（具体日未確認）': '2026-12-05',
            '開始日未公表／2026/12/08締切': '2026-12-05',
            '未公表（旧2026年12月下旬）': '2026-12-05',
            '2026年12月上旬（詳細日未公表）': '2026-12-01',
            '2026年12月（詳細日未公表）': '2026-12-01',
            '2026年12月5日': '2026-12-05',
            '提供開始・終了日未公表（公式掲載の飲み比べプラン）': '2026-12-05',
            '定期開催（月・水・金・土、個別日程未確認）': '2026-12-05',
        }
        for label, expected in labels.items():
            with self.subTest(label=label):
                rows = [dict(r) for r in self.rows]
                rows[0].update(開催日=label, 確認日='2026/12/05')
                event = next(e for e in self.build(rows) if e['id'] == rows[0]['ID'])
                self.assertEqual(event['date'], expected)
                self.assertEqual(event['dateLabel'], label)

    def test_invalid_dates_and_missing_confirmation_are_rejected(self):
        for label in ('2026/12/32', '2026年12月32日', '2026年13月', '不明な文字列', ''):
            with self.subTest(label=label), self.assertRaises(ValueError):
                sync.parse_event_date(label, '2026/12/05')
        with self.assertRaises(ValueError):
            sync.parse_event_date('発売日未確認', '')

    def test_csv_download_remains_bounded(self):
        with patch.object(sync, 'MAX_CSV_BYTES', 8), patch.object(sync.urllib.request, 'urlopen', return_value=io.BytesIO(b'12345678')):
            self.assertEqual(sync.fetch_csv(), '12345678')
        with patch.object(sync, 'MAX_CSV_BYTES', 8), patch.object(sync.urllib.request, 'urlopen', return_value=io.BytesIO(b'1234567890')):
            with self.assertRaises(sync.SyncError):
                sync.fetch_csv()

    def test_migration_preserves_100_ids_and_every_other_field(self):
        before = json.loads(BEFORE.read_text())
        self.assertEqual(len(before), 100)
        self.assertEqual(sum(not e['publicDescription'] for e in before), 24)
        by_id = {e['id']: e for e in before}
        self.assertEqual(set(by_id), {e['id'] for e in self.events})
        changed = []
        for event in self.events:
            keys = {k for k in event if event[k] != by_id[event['id']][k]}
            if keys:
                self.assertEqual(keys, {'publicDescription'})
                changed.append(event['id'])
        self.assertEqual(len(changed), 26)
        self.assertEqual(sync.validate_events(self.events), [])
        self.assertTrue(all(e['publicDescription'].strip() for e in self.events))

    def test_sheet_103_rows_matches_public_100_and_two_round_trips(self):
        self.assertEqual(len(self.rows), 103)
        result = self.build()
        for _ in range(2):
            self.assertEqual({e['id']: e for e in result}, {e['id']: e for e in self.events})
            result = self.build(events=result)

    def test_24_blank_baseline_is_repaired_from_sheet(self):
        self.assertEqual(self.build(events=json.loads(BEFORE.read_text())), self.events)

    def test_one_or_18_missing_and_same_count_replacement_stop(self):
        for missing in [{self.events[0]['id']}, {f'WEJ-2026-{n:03}' for n in range(53, 71)}]:
            for replacement in [False, True]:
                rows = [dict(r) for r in self.rows if r['ID'] not in missing]
                if replacement:
                    rows.extend(dict(rows[0], ID=f'WEJ-2026-{900+n}') for n in range(len(missing)))
                with self.assertRaises(sync.SyncError):
                    self.build(rows)

    def test_unpublish_and_duplicate_stop(self):
        rows = [dict(r) for r in self.rows]
        rows[0]['掲載判定'] = '非掲載'
        with self.assertRaises(sync.SyncError): self.build(rows)
        with self.assertRaises(sync.SyncError): self.build(self.rows + [self.rows[0]])

    def test_id_keeps_description_after_title_date_change_and_blank_sheet(self):
        rows = [dict(r) for r in self.rows]
        rows[0].update(イベント名='変更した名称', 開催日='2027/01/12', 公開用説明='')
        event = next(e for e in self.build(rows) if e['id'] == rows[0]['ID'])
        old = next(e for e in self.events if e['id'] == rows[0]['ID'])
        self.assertEqual(event['publicDescription'], old['publicDescription'])
        self.assertEqual(event['date'], '2027-01-12')

    def test_new_event_requires_description_and_valid_addition_succeeds(self):
        extra = dict(self.rows[0], ID='WEJ-2026-999', 公開用説明='')
        with self.assertRaises(sync.SyncError): self.build(self.rows + [extra])
        extra['公開用説明'] = '公式情報から確認した追加イベントの案内です。'
        self.assertEqual(len(self.build(self.rows + [extra])), 101)

    def test_quarantine_only_invalid_new_rows_and_retry(self):
        good = dict(self.rows[0], ID='WEJ-2026-901', 公開用説明='公開用の案内です。', 備考='')
        blank = dict(good, ID='WEJ-2026-902', 公開用説明='')
        leak = dict(good, ID='WEJ-2026-903', 公開用説明='新規発見 Canva')
        bad_date = dict(good, ID='WEJ-2026-904', 開催日='2026/02/30')
        bad_url = dict(good, ID='WEJ-2026-905', 公式URL='http://example.com')
        same_note = dict(good, ID='WEJ-2026-906', 公開用説明='共有メモ', 備考='共有メモ')
        rows = [dict(r, 備考='') for r in self.rows] + [good, blank, leak, bad_date, bad_url, same_note]
        held = []
        result = sync.build_events(encode(rows), self.events, held=held)
        self.assertEqual({entry[0] for entry in held}, {r['ID'] for r in rows[-5:]})
        self.assertEqual({e['id'] for e in result}, {e['id'] for e in self.events} | {good['ID']})
        self.assertEqual(sync.validate_events(result), [])
        blank['公開用説明'] = '公開可能な説明です。'
        held = []
        next_result = sync.build_events(encode(rows), result, held=held)
        self.assertIn(blank['ID'], {e['id'] for e in next_result})
        self.assertNotIn(blank['ID'], {entry[0] for entry in held})

    def test_quarantine_cannot_bypass_existing_or_structural_checks(self):
        bad = [dict(r) for r in self.rows]
        bad[0]['公開用説明'] = '内部メモ'
        newer = dict(self.rows[0], ID='WEJ-2026-999', 公開用説明='')
        for rows in (bad, self.rows[1:], self.rows + [newer, newer], self.rows + [dict(newer, ID='')]):
            with self.assertRaises(sync.SyncError):
                sync.build_events(encode(rows), self.events, held=[])
        missing_column = [{k: v for k, v in r.items() if k != '公開用説明'} for r in self.rows]
        held = []
        result = sync.build_events(encode(missing_column + [dict(missing_column[0], ID='WEJ-2026-999')]), self.events, held=held)
        self.assertEqual(result, self.events)
        self.assertEqual([entry[0] for entry in held], ['WEJ-2026-999'])

    def test_appended_internal_note_preserves_previous_record_and_other_updates(self):
        rows = [dict(r) for r in self.rows]
        event_id = rows[0]['ID']
        previous = next(e for e in self.events if e['id'] == event_id)
        rows[0]['公開用説明'] = previous['publicDescription'] + '\n【確認回】Muse投稿管理 WEJ-2026-999'
        fresh = dict(rows[1], ID='WEJ-2026-999', 公開用説明='公開できる新しい案内です。')
        rows.append(fresh)
        held = []
        result = sync.build_events(encode(rows), self.events, held=held)
        self.assertEqual(next(e for e in result if e['id'] == event_id), previous)
        self.assertIn(fresh['ID'], {e['id'] for e in result})
        self.assertEqual([x[0] for x in held], [event_id])
        self.assertEqual(sync.validate_events(result), [])
        # 料金等の実質的な変更があるときは旧情報を機械的に公開しない。
        rows[0]['料金'] = '変更後の料金'
        with self.assertRaises(sync.SyncError):
            sync.build_events(encode(rows), self.events, held=[])

    def test_existing_blank_without_fallback_stops(self):
        rows = [dict(r) for r in self.rows]
        rows[0]['公開用説明'] = ''
        events = [dict(e, publicDescription='' if e['id'] == rows[0]['ID'] else e['publicDescription']) for e in self.events]
        with self.assertRaises(sync.SyncError): self.build(rows, events)

    def test_no_description_column_keeps_existing(self):
        rows = [{k: v for k, v in r.items() if k != '公開用説明'} for r in self.rows]
        self.assertEqual(self.build(rows), self.events)

    def test_internal_fields_never_published_and_public_leaks_stop(self):
        rows = [dict(r, 備考='Canva・Muse・Metricool制作履歴') for r in self.rows]
        self.assertEqual(self.build(rows), self.events)
        for marker in ['Canva', 'WEJ-CAND-001', 'GitHub', '既存DB', '制作履歴', 'Muse', 'Metricool']:
            for key in ['イベント名', '料金', '公開用説明']:
                bad = [dict(r) for r in rows]
                bad[0][key] = '案内 ' + marker
                with self.assertRaises(sync.SyncError): self.build(bad)
        rows[0]['公開用説明'] = rows[0]['備考'] = '関係者のみで共有する文章'
        with self.assertRaises(sync.SyncError): self.build(rows)

    def test_bad_date_url_and_missing_header_stop(self):
        for key, value in [('開催日', '2026/02/30'), ('公式URL', 'javascript:alert(1)')]:
            rows = [dict(r) for r in self.rows]; rows[0][key] = value
            with self.assertRaises(sync.SyncError): self.build(rows)
        with self.assertRaises(sync.SyncError): sync.build_events('ID\nx\n', self.events)

    def test_atomic_backup_dry_run_and_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'events.json'; backup = Path(directory) / 'events.json.backup'
            original = BEFORE.read_bytes(); output.write_bytes(original)
            with patch.object(sync, 'OUTPUT', output), patch.object(sync, 'BACKUP', backup), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(sync.sync(dry_run=True, fetch=lambda: SOURCE.read_text()), 0)
                self.assertEqual(output.read_bytes(), original); self.assertFalse(backup.exists())
                self.assertEqual(sync.sync(fetch=lambda: SOURCE.read_text()), 0)
                self.assertEqual(backup.read_bytes(), original)
                published = output.read_bytes()
                self.assertEqual(json.loads(published), self.events)
                self.assertEqual(sync.sync(fetch=lambda: 'invalid'), 1)
                self.assertEqual(output.read_bytes(), published)
                with patch.object(Path, 'replace', side_effect=OSError('failure')):
                    self.assertEqual(sync.sync(fetch=lambda: SOURCE.read_text()), 1)
                self.assertEqual(output.read_bytes(), published)
                self.assertFalse(output.with_suffix('.json.tmp').exists())

    def test_html_escapes_only_public_description(self):
        html = (ROOT / 'index.html').read_text()
        self.assertIn('esc(e.publicDescription)', html)
        self.assertNotIn('esc(e.description)', html)
        self.assertNotIn('e.備考', html)


if __name__ == '__main__': unittest.main()

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
from nominatif_desktop import main


class DesktopCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [patch.object(main, 'DATA_DIR', root), patch.object(main, 'SESSION_DIR', root / 'session'),
                        patch.object(main, 'STAGING_DIR', root / 'staging'), patch.object(main, 'DB_PATH', root / 'session' / 'session.duckdb'),
                        patch.object(main, 'SESSION_INITIALIZED', False)]
        for p in self.patches: p.start()
        main.initialize_session()
        self.root = root

    def tearDown(self):
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def create_csv(self, name, rows):
        path = self.root / name
        with path.open('w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Nominal Sisa Pendanaan Berjalan', 'Kode Kualitas Pendanaan', 'Hari Keterlambatan'])
            writer.writerows(rows)
        return path

    def commit(self, path, platform='Platform A'):
        return main.imports_commit(main.CommitRequest(files=[{'path': str(path), 'platform_name': platform,
            'reporting_period': '2026-10-01', 'expected_sha256': main.safe_candidate(str(path))['sha256']}]))

    def test_import_formula_boundaries_and_analysis_agree(self):
        path = self.create_csv('001_OKT26.csv', [
            ['Lender', '1234560101900001', '100', '1', '90'],
            ['Lender', '1234560101900001', '200', '3', '91'],
            ['Lender', '1234560101900001', '-50', '5', '120'],
            ['Lender', 'invalid', '100', '', ''],
        ])
        self.assertEqual(main.imports_review(main.ReviewRequest(paths=[str(path)]))['accepted'], 1)
        self.assertEqual(self.commit(path)['committed'], 1)
        summary = main.dashboard_summary(date(2026, 10, 1))['platforms'][0]
        self.assertEqual(summary['outstanding_amount'], 400)
        self.assertEqual(summary['twp90_amount'], 200)
        self.assertEqual(summary['twp90_percent'], 50)
        self.assertEqual(summary['npf_gross_amount'], 200)
        self.assertAlmostEqual(summary['npf_gross_percent'], 200 / 300 * 100)
        self.assertEqual(summary['negative_amount_rows'], 1)
        with main.database_connection() as db:
            result = json.loads(db.execute('SELECT summary_json FROM analysis_runs').fetchone()[0])[0]
        self.assertEqual(float(result['outstanding_amount']), 400)
        self.assertEqual(float(result['twp90_amount']), 200)
        self.assertEqual(main.borrower_exposures(date(2026, 10, 1))['missing_identity_rows'], 1)

    def test_duplicate_and_changed_file_are_not_committed(self):
        path = self.create_csv('first.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        old_hash = main.safe_candidate(str(path))['sha256']
        path.write_text(path.read_text() + '\n', encoding='utf-8')
        result = main.imports_commit(main.CommitRequest(files=[{'path': str(path), 'platform_name': 'A', 'reporting_period': '2026-10-01', 'expected_sha256': old_hash}]))
        self.assertEqual(result['failed'], 1)
        self.assertEqual(self.commit(path)['committed'], 1)
        self.assertEqual(self.commit(path)['failed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM loans').fetchone()[0], 1)

    def test_invalid_file_does_not_prevent_valid_file(self):
        valid = self.create_csv('valid.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        bad = self.root / 'bad.csv'
        bad.write_text('wrong,header\na,b\n', encoding='utf-8')
        files = [{'path': str(p), 'platform_name': 'A', 'reporting_period': '2026-10-01', 'expected_sha256': main.safe_candidate(str(p))['sha256']} for p in (valid, bad)]
        result = main.imports_commit(main.CommitRequest(files=files))
        self.assertEqual((result['committed'], result['failed']), (1, 1))

    def test_workbook_does_not_treat_hapus_buku_as_outstanding(self):
        path = self.root / 'test.xlsx'
        book = Workbook()
        book.active.title = 'Hapus Buku Pendanaan'
        headers = ['Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Nominal Sisa Pendanaan Berjalan']
        book.active.append(headers)
        book.active.append(['Writeoff', '1234560101900001', 999])
        sheet = book.create_sheet('Outstanding Pendanaan')
        sheet.append(headers)
        sheet.append(['Active', '1234560101900001', 100])
        book.save(path)
        _, rows = main.iter_source_rows(path)
        self.assertEqual(list(rows)[0][1][0], 'Active')
        book.remove(sheet)
        book.save(path)
        with self.assertRaisesRegex(ValueError, 'Hapus Buku'):
            main.iter_source_rows(path)

    def test_borrower_strict_thresholds_and_kol_differences(self):
        from uuid import uuid4
        rows = []
        def add(key, platform, amount, kol):
            rows.append((str(uuid4()), 1, platform, 'lender', None, 'Lender', key, '••••0001', key,
                         None, None, None, 0, amount, kol, 'sample.csv', date(2026, 10, 1)))
        add('exact', 'A', 100000000, 1)
        add('over', 'A', 100000001, 1)
        for platform in ('A', 'B', 'C', 'D'):
            add('four', platform, 1, 1)
        add('within', 'A', 1, 1)
        add('within', 'A', 1, 2)
        add('across', 'A', 1, 1)
        add('across', 'B', 1, 2)
        add('unknown', 'A', 1, None)
        with main.database_connection() as db:
            db.executemany('INSERT INTO loans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', rows)
        data = main.borrower_exposures(date(2026, 10, 1))
        items = {item['borrower_name']: item for item in data['items']}
        self.assertNotIn('exact', items)
        self.assertNotIn('unknown', items)
        self.assertTrue(items['over']['criteria_flags']['outstanding_gt_100m'])
        self.assertTrue(items['four']['criteria_flags']['platforms_gt3'])
        self.assertTrue(items['within']['within_platform_difference'])
        self.assertFalse(items['within']['across_platform_difference'])
        self.assertTrue(items['across']['across_platform_difference'])
        self.assertFalse(items['across']['within_platform_difference'])

    def test_zero_denominator_is_not_zero_percent(self):
        path = self.create_csv('zero.csv', [['Lender', '1234560101900001', '0', '1', '91']])
        self.assertEqual(self.commit(path)['committed'], 1)
        summary = main.dashboard_summary(date(2026, 10, 1))['platforms'][0]
        self.assertIsNone(summary['twp90_percent'])
        self.assertIsNone(summary['npf_gross_percent'])

    def test_staging_preserves_quoted_text_and_is_removed(self):
        name = 'Lender, "A"\nCabang'
        path = self.create_csv('quoted.csv', [[name, '1234560101900001', '100', '1', '0']])
        self.assertEqual(self.commit(path)['committed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT lender_name FROM loans').fetchone()[0], name)
        self.assertEqual(list(main.STAGING_DIR.iterdir()), [])

    def test_staging_is_removed_and_transaction_rolled_back_on_error(self):
        path = self.create_csv('overflow.csv', [['Lender', '1234560101900001', '9' * 30, '1', '0']])
        self.assertEqual(self.commit(path)['failed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM loans').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM submissions').fetchone()[0], 0)
        self.assertEqual(list(main.STAGING_DIR.iterdir()), [])


if __name__ == '__main__':
    unittest.main()

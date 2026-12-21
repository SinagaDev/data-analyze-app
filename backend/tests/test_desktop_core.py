import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from fastapi import HTTPException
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

    def test_discovery_parses_period_and_keeps_lender_code_out_of_platform(self):
        path = self.create_csv('820043_Oct26_OS_1.csv', [['Lender', '1234560101900001', '100', '1', '0']])

        candidate = main.imports_discover(main.DiscoverRequest(paths=[str(path)]))['items'][0]

        self.assertEqual(candidate['period_hint'], '2026-10-01')
        self.assertEqual(candidate['lender_hint'], '820043')
        self.assertNotIn('platform_hint', candidate)
        self.assertEqual(candidate['message'], 'Periode terdeteksi; pilih platform')
        self.assertEqual(main.filename_hint('810039_OKT26_OS_2.xlsx'), ('810039', '2026-10-01'))
        with main.database_connection() as db:
            platform_name = db.execute('SELECT platform_name FROM source_files WHERE file_name=?', [path.name]).fetchone()[0]
        self.assertIsNone(platform_name)

    def insert_loans(self, rows):
        from uuid import uuid4
        with main.database_connection() as db:
            for row in rows:
                db.execute("""INSERT INTO submissions(submission_id,file_id,reporting_period,platform_name,sha256,source_rows,accepted_rows,status)
                              VALUES (?,?,?,?,?,1,1,'committed')""", [row[0], str(uuid4()), row[16], row[2], str(uuid4())])
            db.executemany('''INSERT INTO loans (
                submission_id, source_row_no, platform_name, lender_id, lender_identity_no, lender_name,
                borrower_match_key, borrower_ref, borrower_name, loan_id, contract_no, credit_grade,
                days_past_due, outstanding_amount, quality_code, source_file, reporting_period
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''', rows)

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
        self.assertAlmostEqual(summary['twp90_percent'], 200 / 400 * 100)
        self.assertEqual(summary['npf_gross_amount'], 200)
        self.assertAlmostEqual(summary['npf_gross_percent'], 200 / 300 * 100)
        self.assertEqual(summary['negative_amount_rows'], 1)
        with main.database_connection() as db:
            result = json.loads(db.execute('SELECT summary_json FROM analysis_runs').fetchone()[0])[0]
        self.assertEqual(float(result['outstanding_amount']), 400)
        self.assertEqual(float(result['twp90_amount']), 200)
        self.assertEqual(main.borrower_exposures(date(2026, 10, 1))['missing_identity_rows'], 1)

    def test_import_keeps_rows_with_numeric_or_invalid_borrower_identity(self):
        path = self.root / 'numeric-identities.xlsx'
        book = Workbook()
        sheet = book.active
        sheet.title = 'Outstanding'
        sheet.append(['Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Nominal Sisa Pendanaan Berjalan'])
        sheet.append(['Lender', 1234560101900001, 100])
        sheet.append(['Lender', 'invalid', 200])
        book.save(path)

        review = main.imports_review(main.ReviewRequest(paths=[str(path)]))['items'][0]
        self.assertEqual((review['source_rows'], review['accepted_rows'], review['skipped_rows']), (2, 2, 0))
        self.assertEqual(review['warning_count'], 2)

        result = self.commit(path)
        self.assertEqual(result['committed'], 1)
        self.assertEqual(result['items'][0]['rows'], 2)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM current_loans').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT count(*) FROM current_loans WHERE borrower_match_key IS NULL').fetchone()[0], 1)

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

    def test_identical_files_in_same_discovery_batch_flag_later_candidate(self):
        first = self.create_csv('001_OKT26_part1.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        second = self.root / '001_OKT26_part2.csv'
        second.write_bytes(first.read_bytes())

        result = main.imports_discover(main.DiscoverRequest(paths=[str(first), str(second)]))

        self.assertEqual([item['status'] for item in result['items']], ['ready', 'duplicate'])
        self.assertIn('kandidat lain dalam batch', result['items'][1]['message'])

    def test_invalid_file_does_not_prevent_valid_file(self):
        valid = self.create_csv('valid.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        bad = self.root / 'bad.csv'
        bad.write_text('wrong,header\na,b\n', encoding='utf-8')
        files = [{'path': str(p), 'platform_name': 'A', 'reporting_period': '2026-10-01', 'expected_sha256': main.safe_candidate(str(p))['sha256']} for p in (valid, bad)]
        result = main.imports_commit(main.CommitRequest(files=files))
        self.assertEqual((result['committed'], result['failed']), (1, 1))

    def test_validation_report_saves_warnings_and_protects_source_files(self):
        source = self.create_csv('=source.csv', [['Lender', 'invalid', 'not a number', '9', 'DPD']])
        main.imports_discover(main.DiscoverRequest(paths=[str(source)]))
        destination = self.root.parent / 'validation-report.xlsx'
        item = main.ValidationItem(file_name='=source.csv', platform_name='=Platform', reporting_period='2026-10',
            valid=False, source_rows=1, accepted_rows=1, warning_count=1,
            warnings=[{'row': 2, 'field': 'outstanding_amount', 'reason': 'Nilai tidak valid'}], errors=['Header tidak valid'])
        result = main.export_validation_report(main.ValidationReportRequest(path=str(destination), items=[item]))
        self.assertEqual(result, {'status': 'complete', 'files': 1})
        report = load_workbook(destination, data_only=True)
        rows = list(report.active.values)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][0], "'=source.csv")
        self.assertEqual(rows[1][1], "'=Platform")
        self.assertEqual(rows[1][8:11], (2, 'outstanding_amount', 'Nilai tidak valid'))
        self.assertEqual(rows[2][-1], 'Header tidak valid')
        self.assertEqual(report.active.freeze_panes, 'A2')
        self.assertTrue(report.active.tables)
        report.close()
        with self.assertRaises(HTTPException):
            main.export_validation_report(main.ValidationReportRequest(path=str(source), items=[item]))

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
        _, rows, _, _ = main.iter_source_rows(path)
        self.assertEqual(list(rows)[0][1][0], 'Active')
        book.remove(sheet)
        book.save(path)
        with self.assertRaisesRegex(ValueError, 'Hapus Buku'):
            main.iter_source_rows(path)

    def test_selected_workbook_sheet_is_reviewed_imported_and_retained(self):
        path = self.root / 'sheets.xlsx'
        book = Workbook()
        book.active.title = 'Outstanding'
        headers = ['Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Nominal Sisa Pendanaan Berjalan']
        book.active.append(headers)
        book.active.append(['Default', '1234560101900001', 100])
        other = book.create_sheet('Pilihan')
        other.append(headers)
        other.append(['Dipilih', '1234560101900001', 200])
        book.create_sheet('Hapus Buku')
        book.save(path)
        candidate = main.imports_discover(main.DiscoverRequest(paths=[str(path)]))['items'][0]
        self.assertEqual(candidate['sheets'], ['Outstanding', 'Pilihan'])
        review = main.imports_review(main.ReviewRequest(paths=[str(path)], sheets={str(path): 'Pilihan'}))
        self.assertEqual(review['items'][0]['sheet_name'], 'Pilihan')
        result = main.imports_commit(main.CommitRequest(files=[{'path': str(path), 'platform_name': 'A', 'reporting_period': '2026-10-01', 'expected_sha256': candidate['sha256'], 'sheet_name': 'Pilihan'}]))
        self.assertEqual(result['committed'], 1)
        sid = result['items'][0]['submission_id']
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT lender_name FROM current_loans WHERE submission_id=?', [sid]).fetchone()[0], 'Dipilih')
        with self.assertRaisesRegex(ValueError, 'Hapus Buku'):
            main.iter_source_rows(path, 'Hapus Buku')

    def test_replacing_one_part_preserves_other_part_and_old_version(self):
        from uuid import UUID
        first = self.create_csv('part1.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        second = self.create_csv('part2.csv', [['Lender', '1234560101900001', '200', '2', '0']])
        replacement = self.create_csv('part1-new.csv', [['Lender', '1234560101900001', '300', '3', '91']])
        sid = self.commit(first, 'A')['items'][0]['submission_id']
        self.assertEqual(self.commit(second, 'A')['committed'], 1)
        payload = {'path': str(replacement), 'platform_name': 'A', 'reporting_period': '2026-10-01',
                   'expected_sha256': main.safe_candidate(str(replacement))['sha256'], 'replaces_submission_id': sid}
        result = main.imports_commit(main.CommitRequest(files=[payload]))
        self.assertEqual(result['committed'], 1, result)
        self.assertEqual(main.dashboard_summary(date(2026, 10, 1))['platforms'][0]['outstanding_amount'], 500)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM current_loans WHERE reporting_period=?', [date(2026, 10, 1)]).fetchone()[0], 2)
        history = main.list_submissions()['items']
        self.assertEqual(next(item for item in history if item['submission_id'] == sid)['status'], 'superseded')
        self.assertEqual(next(item for item in history if item['submission_id'] == result['items'][0]['submission_id'])['replaces_submission_id'], sid)
        self.assertTrue(first.exists())
        with self.assertRaises(HTTPException): main.delete_submission(UUID(sid))

    def test_failed_replacement_leaves_previous_version_active(self):
        first = self.create_csv('old.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        new = self.create_csv('new.csv', [['Lender', '1234560101900001', '300', '3', '91']])
        sid = self.commit(first, 'A')['items'][0]['submission_id']
        result = main.imports_commit(main.CommitRequest(files=[{'path': str(new), 'platform_name': 'B',
            'reporting_period': '2026-10-01', 'expected_sha256': main.safe_candidate(str(new))['sha256'],
            'replaces_submission_id': sid}]))
        self.assertEqual(result['failed'], 1)
        self.assertEqual(main.list_submissions()['items'][0]['status'], 'committed')
        self.assertEqual(main.dashboard_summary(date(2026, 10, 1))['platforms'][0]['outstanding_amount'], 100)

    def test_utf8_character_split_at_encoding_sample_boundary(self):
        path = self.root / 'encoding.csv'
        header = 'Nama Pemberi Dana,Nomor Identitas Penerima Dana,Nominal Sisa Pendanaan Berjalan\n'
        prefix = header + 'x' * (65535 - len(header.encode('utf-8')))
        path.write_bytes((prefix + '€' + ',1234560101900001,100\n').encode('utf-8'))
        _, rows, _, _ = main.iter_source_rows(path)
        with main.closing(rows):
            self.assertTrue(next(rows)[1][0].endswith('€'))

    def test_custom_header_and_column_mapping_are_used_for_review_and_import(self):
        path = self.root / 'custom.csv'
        path.write_text('catatan\nmetadata\nPemberi,NIK borrower,Saldo,Kolek\nLender,1234560101900001,100,3\n', encoding='utf-8')
        inspection = main.inspect_columns(main.ColumnInspection(path=str(path), header_row=3))
        self.assertEqual(inspection['headers'], ['Pemberi', 'NIK borrower', 'Saldo', 'Kolek'])
        mapping = {'lender_name': 0, 'borrower_identity_no': 1, 'outstanding_amount': 2, 'quality_code': 3}
        review = main.imports_review(main.ReviewRequest(paths=[str(path)], header_rows={str(path): 3}, column_mappings={str(path): mapping}))
        self.assertEqual(review['accepted'], 1)
        self.assertEqual(review['items'][0]['header_row'], 3)
        self.assertEqual(len(review['items'][0]['mapping']), 4)
        self.assertEqual(review['items'][0]['unmapped_columns'], [])
        payload = {'path': str(path), 'platform_name': 'A', 'reporting_period': '2026-10-01',
                   'expected_sha256': main.safe_candidate(str(path))['sha256'], 'header_row': 3, 'column_mapping': mapping}
        imported = main.imports_commit(main.CommitRequest(files=[payload]))
        self.assertEqual(imported['committed'], 1)
        self.assertEqual(main.dashboard_summary(date(2026, 10, 1))['platforms'][0]['npf_gross_amount'], 100)
        self.assertEqual(main.list_submissions()['items'][0]['import_options']['header_row'], 3)
        self.assertEqual(main.list_submissions()['items'][0]['import_options']['column_mapping'], mapping)
        with self.assertRaises(ValueError): main.map_columns(inspection['headers'], {'lender_name': 0, 'outstanding_amount': 0})

    def test_all_prd_outstanding_headers_are_recognized_for_mapping(self):
        from nominatif_desktop.main import HEADERS
        self.assertEqual(len(HEADERS), 42)
        expected = {
            'No': 'source_row_no', 'Kode Negara': 'lender_country_code',
            'Kode Jenis Kelamin': 'borrower_gender_code', 'Nama Produk Pendanaan': 'product_name',
            'Tenor': 'tenor_value', 'Pokok Pendanaan': 'principal_amount',
            'Kode Sifat Pendanaan': 'loan_nature_code',
        }
        self.assertEqual({header: HEADERS[header] for header in expected}, expected)
        mapping = main.map_columns(list(HEADERS), {})
        self.assertEqual(len(mapping), 42)
        self.assertEqual(mapping['outstanding_amount'], list(HEADERS).index('Nominal Sisa Pendanaan Berjalan'))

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
        self.insert_loans(rows)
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

    def test_missing_outstanding_is_not_reported_as_zero(self):
        path = self.create_csv('missing.csv', [['Lender', '1234560101900001', '', '3', '91']])
        self.assertEqual(self.commit(path)['committed'], 1)
        summary = main.dashboard_summary(date(2026, 10, 1))['platforms'][0]
        self.assertIsNone(summary['outstanding_amount'])
        self.assertIsNone(summary['twp90_amount'])
        self.assertEqual(summary['missing_amount_rows'], 1)
        borrower = main.borrower_exposures(date(2026, 10, 1))['items'][0]
        self.assertIsNone(borrower['total_outstanding'])

    def test_staging_preserves_quoted_text_and_is_removed(self):
        name = 'Lender, "A"\nCabang'
        path = self.create_csv('quoted.csv', [[name, '1234560101900001', '100', '1', '0']])
        self.assertEqual(self.commit(path)['committed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT lender_name FROM loans').fetchone()[0], name)
        self.assertEqual(list(main.STAGING_DIR.iterdir()), [])

    def test_staging_is_removed_and_transaction_rolled_back_on_error(self):
        path = self.create_csv('overflow.csv', [['Lender', '1234560101900001', '9' * 30, '1', '0']])
        with patch.object(main, 'parse_amount', side_effect=ValueError('synthetic failure')):
            self.assertEqual(self.commit(path)['failed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM loans').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM submissions').fetchone()[0], 0)
        self.assertEqual(list(main.STAGING_DIR.iterdir()), [])

    def test_invalid_numeric_values_remain_null_and_are_reported(self):
        path = self.create_csv('invalid.csv', [['Lender', '1234560101900001', '1,2345', '7', '-1']])
        review = main.imports_review(main.ReviewRequest(paths=[str(path)]))
        self.assertEqual({warning['field'] for warning in review['items'][0]['warnings']}, {'outstanding_amount', 'days_past_due', 'quality_code'})
        self.assertEqual(self.commit(path)['committed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT outstanding_amount, days_past_due, quality_code FROM loans').fetchone(), (None, None, None))
        summary = main.dashboard_summary(date(2026, 10, 1))['platforms'][0]
        self.assertEqual((summary['missing_amount_rows'], summary['missing_dpd_rows'], summary['missing_kol_rows']), (1, 1, 1))

    def test_csv_import_format_supports_locales_delimiters_and_encoding(self):
        path = self.root / 'lokal.csv'
        with path.open('w', newline='', encoding='cp1252') as file:
            writer = csv.writer(file, delimiter=';')
            writer.writerow(['Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Nominal Sisa Pendanaan Berjalan', 'Kode Kualitas Pendanaan', 'Hari Keterlambatan'])
            writer.writerow(['Pemberi Dana é', '1234560101900001', '1.234,56', '3', '1'])
        options = main.ImportFormat(csv_encoding='cp1252', csv_delimiter=';', number_locale='id')
        review = main.imports_review(main.ReviewRequest(paths=[str(path)], formats={str(path): options}))
        self.assertTrue(review['items'][0]['valid'])
        result = main._commit_import(main.CommitRequest(files=[{'path': str(path), 'platform_name': 'A', 'reporting_period': '2026-10-01',
            'expected_sha256': main.safe_candidate(str(path))['sha256'], 'format': options.model_dump()}]))
        self.assertEqual(result['committed'], 1)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT lender_name, outstanding_amount FROM loans').fetchone(), ('Pemberi Dana é', main.Decimal('1234.56')))
            stored = json.loads(db.execute('SELECT import_options FROM submissions').fetchone()[0])['format']
        self.assertEqual(stored, options.model_dump())

    def test_numeric_locale_does_not_reinterpret_numeric_xlsx_values(self):
        self.assertEqual(main.parse_amount('1.234,56', 'id'), main.Decimal('1234.56'))
        self.assertEqual(main.parse_amount('1,234.56', 'en'), main.Decimal('1234.56'))
        self.assertIsNone(main.parse_amount(1.234, 'id'))
        self.assertEqual(main.parse_amount(0, 'id'), main.Decimal('0'))

    def test_review_counts_all_warnings_while_limiting_preview(self):
        path = self.create_csv('warnings.csv', [['Lender', '1234560101900001', 'invalid', '1', '0']] * 60)
        result = main.imports_review(main.ReviewRequest(paths=[str(path)]))['items'][0]
        self.assertEqual(result['warning_count'], 60)
        self.assertEqual(len(result['warnings']), 50)

    def test_dashboard_export_keeps_summary_sheets_only_and_escapes_formulas(self):
        from uuid import uuid4
        path = self.create_csv('source.csv', [['=bad()', '1234560101900001', '100', '3', '91']])
        self.assertEqual(self.commit(path)['committed'], 1)
        rows = [(str(uuid4()), 1, 'A', None, None, 'Lender', f'key{i}', '••••1234', f'Borrower {i}',
                 None, None, None, 0, 1, 3, 'fixture.csv', date(2026, 10, 1)) for i in range(205)]
        self.insert_loans(rows)
        destination = self.root.parent / f'{uuid4()}.xlsx'
        try:
            result = main.export_dashboard(main.ExportRequest(path=str(destination), reporting_period='2026-10-01'))
            self.assertEqual(result['lender_kol_rows'], 2)
            book = load_workbook(destination, read_only=False, data_only=False)
            try:
                self.assertEqual(book.sheetnames, ['Dashboard', 'Cakupan', 'Ringkasan', 'Lender KOL'])
                lenders = list(book['Lender KOL'].values)
                self.assertEqual(len(lenders), 3)
                self.assertIn("'=bad()", [row[1] for row in lenders[1:]])
                self.assertTrue(book['Dashboard']._tables)
                self.assertTrue(book['Ringkasan']._tables)
                self.assertTrue(book['Lender KOL']._tables)
                self.assertTrue(all('Borrower' not in name and 'Pinjaman' not in name for name in book.sheetnames))
            finally:
                book.close()
        finally:
            destination.unlink(missing_ok=True)
        with self.assertRaises(HTTPException):
            main.export_dashboard(main.ExportRequest(path=str(path.with_suffix('.xlsx')), reporting_period='2026-10-01'))

    def test_submission_delete_updates_dashboard_without_deleting_source(self):
        path = self.create_csv('source.csv', [['Lender', '1234560101900001', '100', '3', '91']])
        result = self.commit(path)
        submission_id = result['items'][0]['submission_id']
        self.assertEqual(main.list_submissions()['items'][0]['submission_id'], submission_id)
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM current_loans WHERE reporting_period=?', [date(2026, 10, 1)]).fetchone()[0], 1)
        from uuid import UUID
        main.delete_submission(UUID(submission_id))
        self.assertTrue(path.exists())
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM current_loans WHERE reporting_period=?', [date(2026, 10, 1)]).fetchone()[0], 0)
        self.assertEqual(main.dashboard_summary(date(2026, 10, 1))['platforms'], [])
        self.assertEqual(main.list_submissions()['items'], [])

    def test_ddmmyyyy_birth_date_and_per_kol_borrower_export_count(self):
        from uuid import uuid4
        key, ref = main.borrower_identity_hash('1234560101900001', '01/01/1990')
        self.assertIsNotNone(key)
        self.assertEqual(ref, '••••0001')
        self.assertIsNone(main.borrower_identity_hash('1234560101900001', '02/01/1990')[0])

        rows = [
            (str(uuid4()), 1, 'A', 'l-1', None, 'Lender A', 'b-1', '••••0001', 'B1', None, None, 'A', 0, 100, 1, 'f.csv', date(2026, 10, 1)),
            (str(uuid4()), 2, 'A', 'l-1', None, 'Lender A', 'b-2', '••••0002', 'B2', None, None, 'A', 0, 100, 1, 'f.csv', date(2026, 10, 1)),
            (str(uuid4()), 3, 'A', 'l-1', None, 'Lender A', 'b-3', '••••0003', 'B3', None, None, 'A', 91, 50, 3, 'f.csv', date(2026, 10, 1)),
        ]
        self.insert_loans(rows)
        destination = self.root.parent / f'{uuid4()}.xlsx'
        try:
            main.export_dashboard(main.ExportRequest(path=str(destination), reporting_period='2026-10-01', matrix_platforms=['A']))
            book = load_workbook(destination, data_only=True)
            try:
                lender_kol_rows = list(book['Lender KOL'].values)[1:]
                by_kol = {str(r[6]): r[10] for r in lender_kol_rows}
                self.assertEqual(by_kol['1'], 2)
                self.assertEqual(by_kol['3'], 1)
                dash_texts = [str(cell) for row in book['Dashboard'].values for cell in row if cell is not None]
                self.assertTrue(any('Grade, Manfaat Ekonomi' in t for t in dash_texts))
            finally:
                book.close()
        finally:
            destination.unlink(missing_ok=True)

    def test_export_cannot_overwrite_source_xlsx(self):
        from uuid import uuid4
        path = self.root.parent / f'{uuid4()}.xlsx'
        book = Workbook()
        book.active.append(['Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Nominal Sisa Pendanaan Berjalan'])
        book.active.append(['Lender', '1234560101900001', 100])
        book.save(path)
        original = path.read_bytes()
        try:
            self.assertEqual(self.commit(path)['committed'], 1)
            with self.assertRaises(HTTPException):
                main.export_dashboard(main.ExportRequest(path=str(path), reporting_period='2026-10-01'))
            self.assertEqual(path.read_bytes(), original)
        finally:
            path.unlink(missing_ok=True)

    def test_sharepoint_incomplete_download_is_rejected_and_removed(self):
        from unittest.mock import MagicMock
        from nominatif_desktop.sharepoint_guest import RemoteFile
        item = RemoteFile('1', 'data.csv', 100, '', 'data.csv', 'text/csv', download_url='https://files.1drv.com/data')
        client = MagicMock()
        client._enumerate_guest_sharepoint.return_value = iter([item])
        response = client.client.stream.return_value.__enter__.return_value
        response.iter_bytes.return_value = iter([b'partial'])
        with patch('nominatif_desktop.sharepoint_guest.GuestClient', return_value=client):
            with self.assertRaises(HTTPException):
                main.imports_sharepoint(main.SharePointRequest(url='https://tenant.sharepoint.com/link'))
        self.assertEqual(list(main.STAGING_DIR.iterdir()), [])

    def test_manual_analysis_reuses_current_result_and_rejects_empty_period(self):
        with self.assertRaises(HTTPException):
            main.start_analysis(main.AnalysisRequest(reporting_period='2026-10-01'))
        path = self.create_csv('source.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        self.commit(path)
        result = main.start_analysis(main.AnalysisRequest(reporting_period='2026-10-01'))
        self.assertTrue(result['reused'])
        self.assertEqual(main.analysis_history(date(2026, 10, 1))['items'][0]['status'], 'completed')

    def test_analysis_history_and_reuse_are_separate_for_platform_scope(self):
        first = self.create_csv('first.csv', [['Lender A', '1234560101900001', '100', '1', '0']])
        second = self.create_csv('second.csv', [['Lender B', '1234560101900001', '200', '3', '91']])
        self.assertEqual(self.commit(first, 'A')['committed'], 1)
        self.assertEqual(self.commit(second, 'B')['committed'], 1)
        result = main.start_analysis(main.AnalysisRequest(reporting_period='2026-10-01', platforms=['A']))
        self.assertFalse(result['reused'])
        self.assertTrue(main.start_analysis(main.AnalysisRequest(reporting_period='2026-10-01', platforms=['A']))['reused'])
        history = main.analysis_history(date(2026, 10, 1), '["A"]')['items']
        self.assertEqual(history[0]['run_id'], result['run_id'])
        with main.database_connection() as db:
            summary = json.loads(db.execute('SELECT summary_json FROM analysis_runs WHERE run_id=?', [result['run_id']]).fetchone()[0])
        self.assertEqual([p['platform_name'] for p in summary], ['A'])

    def test_platform_scope_applies_to_all_analyses_and_export(self):
        from uuid import uuid4
        from json import dumps
        rows = []
        for platform, quality in [('A, Inc', 1), ('B', 3)]:
            rows.append((str(uuid4()), 1, platform, 'lender', None, 'Lender', 'same-key', '••••0001', 'Borrower',
                         None, None, None, 91, 100, quality, 'sample.csv', date(2026, 10, 1)))
        self.insert_loans(rows)
        scope = dumps(['A, Inc'])
        self.assertEqual([p['platform_name'] for p in main.dashboard_summary(date(2026, 10, 1), scope)['platforms']], ['A, Inc'])
        self.assertEqual([p['platform_name'] for p in main.lender_kol_distribution(date(2026, 10, 1), scope)['items']], ['A, Inc'])
        self.assertEqual(main.borrower_exposures(date(2026, 10, 1), platforms_json=scope)['total'], 0)
        self.assertEqual(main.borrower_exposures(date(2026, 10, 1))['total'], 1)
        destination = self.root.parent / f'{uuid4()}.xlsx'
        try:
            result = main.export_dashboard(main.ExportRequest(path=str(destination), reporting_period='2026-10-01', platforms=['A, Inc']))
            self.assertEqual(result['lender_kol_rows'], 1)
            book = load_workbook(destination, read_only=True)
            try: self.assertEqual(list(book['Lender KOL'].values)[1][0], 'A, Inc')
            finally: book.close()
        finally: destination.unlink(missing_ok=True)

    def test_borrower_evidence_respects_period_and_platform(self):
        first = self.create_csv('first.csv', [['Lender A', '1234560101900001', '100', '1', '0']])
        second = self.create_csv('second.csv', [['Lender B', '1234560101900001', '200', '3', '91']])
        self.commit(first, 'A')
        self.commit(second, 'B')
        key = main.borrower_identity_hash('1234560101900001', None)[0]
        result = main.borrower_loans(date(2026, 10, 1), key, '["B"]')
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['source_file'], 'second.csv')
        self.assertEqual(result['items'][0]['source_row_no'], 2)
        self.assertEqual(main.borrower_loans(date(2026, 11, 1), key)['total'], 0)

    def test_many_lenders_group_small_shares_without_double_counting_borrowers(self):
        from uuid import uuid4
        rows = []
        for i in range(51):
            rows.append((str(uuid4()), 1, 'A', f'id{i}', None, f'Lender {i}', 'borrower', '••••0001', 'Borrower',
                         None, None, None, 0, 10000 if i == 0 else 1, 1, 'fixture.csv', date(2026, 10, 1)))
        self.insert_loans(rows)
        result = main.lender_kol_distribution(date(2026, 10, 1))
        self.assertEqual(len(result['items']), 51)
        self.assertEqual(len(result['display_items']), 2)
        others = next(item for item in result['display_items'] if item['lender_key_type'] == 'grouped')
        self.assertEqual(others['grouped_count'], 50)
        self.assertEqual(others['outstanding_amount'], 50)
        self.assertEqual(others['borrower_count'], 1)
        self.assertEqual(others['loan_count'], 50)

    def test_lender_kol_detail_is_scoped_masked_and_paginated(self):
        from uuid import uuid4
        rows = [
            (str(uuid4()), 1, 'A', 'lender-1', None, 'Lender A', 'borrower-1', '••••0001', 'Borrower One',
             'loan-1', None, None, 0, 100, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 2, 'A', 'lender-1', None, 'Lender A', 'borrower-2', '••••0002', 'Borrower Two',
             'loan-2', None, None, 0, 200, None, 'part.csv', date(2026, 10, 1)),
        ]
        self.insert_loans(rows)
        distribution = main.lender_kol_distribution(date(2026, 10, 1))
        lender = distribution['items'][0]
        self.assertEqual(lender['outstanding_amount'], 300)
        self.assertEqual(lender['lender_share_percent'], 100)
        kol = {item['code']: item for item in lender['quality_codes']}
        self.assertAlmostEqual(kol['1']['outstanding_share_percent'], 100 / 3)
        self.assertEqual(kol[None]['borrower_count'], 1)

        with patch.object(main, '_lender_kol_distribution', side_effect=AssertionError("expected cached lender distribution")):
            page = main.lender_kol_loans(date(2026, 10, 1), 'A', lender['lender_ref'], offset=1, limit=1)
        self.assertEqual(page['total'], 2)
        self.assertEqual(len(page['items']), 1)
        self.assertEqual(page['items'][0]['source_row_no'], 2)
        self.assertEqual(page['items'][0]['borrower_ref'], '••••0002')
        with self.assertRaises(HTTPException):
            main.lender_kol_loans(date(2026, 10, 1), 'B', lender['lender_ref'])

    def test_lender_grouping_merges_name_variants_and_maps_ljk_codes(self):
        from nominatif_desktop.ljk_mapping import map_ljk_name
        from uuid import uuid4
        self.assertEqual(map_ljk_name('000542.0'), 'PT BANK JAGO Tbk')
        self.assertEqual(map_ljk_name('542,0'), 'PT BANK JAGO Tbk')
        rows = [
            (str(uuid4()), 1, 'A', 'l-1', 'id-1', 'Fermion Fund III', 'b-1', '••••0001', 'Borrower 1',
             'loan-1', None, None, 0, 300, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 2, 'A', 'l-2', 'id-2', '  fermion  fund iii ', 'b-1', '••••0001', 'Borrower 1',
             'loan-2', None, None, 0, 100, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 3, 'A', 'l-3', None, '000542', 'b-2', '••••0002', 'Borrower 2',
             'loan-3', None, None, 0, 200, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 4, 'A', 'l-4', None, 'JAGO', 'b-3', '••••0003', 'Borrower 3',
             'loan-4', None, None, 0, 150, 2, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 5, 'A', 'l-5', None, '542', 'b-2', '••••0002', 'Borrower 2',
             'loan-5', None, None, 0, 50, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 6, 'A', 'l-6', None, '000050', 'b-4', '••••0004', 'Borrower 4',
             'loan-6', None, None, 0, 200, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 7, 'A', 'l-7', 'id-7', 'Aplikasi Pintar Sejahtera', 'b-5', '••••0005', 'Borrower 5',
             'loan-7', None, None, 0, 100, 1, 'part.csv', date(2026, 10, 1)),
            (str(uuid4()), 8, 'A', 'l-8', 'id-8', '  aplikasi  pintar sejahtera ', 'b-6', '••••0006', 'Borrower 6',
             'loan-8', None, None, 0, 50, 1, 'part.csv', date(2026, 10, 1)),
        ]
        self.insert_loans(rows)
        distribution = main.lender_kol_distribution(date(2026, 10, 1))
        by_name = {item['lender_name']: item for item in distribution['items']}
        self.assertEqual(set(by_name), {
            'Fermion Fund III', 'Aplikasi Pintar Sejahtera', 'PT BANK JAGO Tbk', 'PT Standard Chartered Bank',
        })
        self.assertEqual(by_name['Fermion Fund III']['outstanding_amount'], 400)
        self.assertEqual(by_name['Fermion Fund III']['loan_count'], 2)
        self.assertEqual(by_name['Fermion Fund III']['borrower_count'], 1)
        self.assertEqual(by_name['Aplikasi Pintar Sejahtera']['outstanding_amount'], 150)
        self.assertEqual(by_name['Aplikasi Pintar Sejahtera']['loan_count'], 2)
        self.assertEqual(by_name['PT BANK JAGO Tbk']['outstanding_amount'], 400)
        self.assertEqual(by_name['PT BANK JAGO Tbk']['loan_count'], 3)
        self.assertEqual(by_name['PT BANK JAGO Tbk']['borrower_count'], 2)
        jago_loans = main.lender_kol_loans(date(2026, 10, 1), 'A', by_name['PT BANK JAGO Tbk']['lender_ref'])
        self.assertEqual(jago_loans['total'], 3)

    def test_loan_xlsx_export_scopes_rows_and_protects_source(self):
        from uuid import uuid4
        first = self.create_csv('first.csv', [['=formula', '1234560101900001', '100', '1', '0']])
        second = self.create_csv('second.csv', [['Lender', '1234560101900001', '200', '3', '91']])
        self.commit(first, 'A')
        self.commit(second, 'B')
        target = self.root.parent / f'{uuid4()}.xlsx'
        try:
            result = main.export_loans_xlsx(main.ExportRequest(path=str(target), reporting_period='2026-10-01', platforms=['A']))
            self.assertEqual(result['loan_rows'], 1)
            book = load_workbook(target, data_only=True)
            rows = list(book.active.values)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1][0], 'A')
            self.assertEqual(rows[1][1], "'=formula")
            self.assertEqual(rows[0][3], 'NIK')
            self.assertEqual(rows[1][3], '1234560101900001')
            self.assertTrue(book.active.tables)
            self.assertEqual(book.active.freeze_panes, 'A2')
            book.close()
            with self.assertRaises(HTTPException):
                main.export_loans_xlsx(main.ExportRequest(path=str(first), reporting_period='2026-10-01'))
        finally:
            target.unlink(missing_ok=True)

    def test_weighted_grade_me_matches_dashboard_export(self):
        from fastapi.testclient import TestClient

        path = self.root / 'portfolio.csv'
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow([
                'Nama Pemberi Dana', 'Nomor Identitas Penerima Dana',
                'Nominal Sisa Pendanaan Berjalan', 'Kode Kualitas Pendanaan',
                'Hari Keterlambatan', 'Credit Grade', 'Nominal Biaya Platform',
                'Nominal Bunga Yang Diterima Pemberi Dana', 'Pokok Pendanaan', 'Tenor',
            ])
            for grade, fee, interest, principal, tenor in [
                ('A+', '50', '50', '1000', '10'),
                ('A-', '100', '200', '5000', '20,0'),
                ('A', '', '9000', '10000', '30'),
                ('A', '9000', '9000', '10000', '0'),
                ('A', '9000', '9000', '0', '30'),
                ('B', '0', '0', '1000', '10'),
                ('C', '50', '50', '1000', 'invalid'),
            ]:
                writer.writerow(['Lender', '1234560101900001', '1000', '1', '0',
                                 grade, fee, interest, principal, tenor])
        self.assertEqual(self.commit(path)['committed'], 1)

        with tempfile.TemporaryDirectory() as export_dir, patch.object(main, 'TOKEN', 'test-token'):
            destination = Path(export_dir) / 'dashboard.xlsx'
            with TestClient(main.app, base_url='http://127.0.0.1', headers={'X-Session-Token': 'test-token'}) as client:
                response = client.get('/api/v1/dashboard/grade-me', params={
                    'reporting_period': '2026-10-01', 'platform_name': 'Platform A',
                })
                self.assertEqual(response.status_code, 200, response.text)
                grades = {item['grade']: item for item in response.json()['items']}
                self.assertAlmostEqual(grades['A']['average_me_percent'], 0.3636363636)
                self.assertEqual(grades['A']['me_contract_count'], 2)
                self.assertEqual(grades['A']['total_outstanding'], 5000)
                self.assertEqual(grades['B']['average_me_percent'], 0.0)
                self.assertEqual(grades['B']['me_contract_count'], 1)
                self.assertIsNone(grades['C']['average_me_percent'])
                self.assertEqual(grades['C']['me_contract_count'], 0)

                export = client.post('/api/v1/exports/dashboard', json={
                    'path': str(destination), 'reporting_period': '2026-10-01',
                    'matrix_platforms': ['Platform A'],
                })
                self.assertEqual(export.status_code, 200, export.text)

            workbook = load_workbook(destination, data_only=True)
            try:
                sheet = workbook['Dashboard']
                header = next(cell for cell in sheet['B'] if cell.value == 'ME Portofolio (%/hari)')
                for number, grade in enumerate('ABCDE', start=header.row + 1):
                    self.assertEqual(sheet.cell(number, 1).value, grade)
                    cell = sheet.cell(number, 2)
                    expected = grades[grade]['average_me_percent']
                    if expected is None:
                        self.assertEqual(cell.value, 'N/A')
                    else:
                        self.assertAlmostEqual(cell.value, expected)
                        self.assertEqual(cell.number_format, '0.0000"%"')
            finally:
                workbook.close()

    def test_extended_loan_fields_and_grade_me_summary(self):
        path = self.root / 'extended.csv'
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow([
                'Nama Pemberi Dana', 'Nomor Identitas Penerima Dana',
                'Nominal Sisa Pendanaan Berjalan', 'Kode Kualitas Pendanaan',
                'Hari Keterlambatan', 'Credit Grade', 'Nominal Biaya Platform',
                'Nominal Bunga Yang Diterima Pemberi Dana', 'Pokok Pendanaan',
                'Tenor', 'Kode Tipe Angsuran',
            ])
            writer.writerow(['Lender', '1234560101900001', '10000', '3', '91', 'A+', '10', '20', '1000', '30', '10'])
        self.assertEqual(self.commit(path)['committed'], 1)

        result = main.grade_me_summary(date(2026, 10, 1), 'Platform A')
        grade_a = next(item for item in result['items'] if item['grade'] == 'A')
        self.assertAlmostEqual(grade_a['average_me_percent'], 0.1)
        self.assertEqual(grade_a['total_outstanding'], 10000)
        self.assertEqual(grade_a['kol_shares']['3'], 100)
        self.assertEqual(grade_a['twp90_amount'], 10000)
        with main.database_connection() as db:
            stored = db.execute("""SELECT credit_grade, installment_type_code, platform_fee_amount,
                lender_interest_amount, principal_amount, tenor_value FROM loans""").fetchone()
        self.assertEqual(stored, ('A+', '10', 10, 20, 1000, '30'))
        self.assertEqual(main.installment_type_label('10'), 'Flat Installment')
        self.assertEqual(main.installment_type_label(10.0), 'Flat Installment')
        self.assertEqual(main.installment_type_label('unexpected'), 'unexpected')

    def test_lender_evidence_returns_full_nik_and_installment_label(self):
        path = self.root / 'evidence-fields.csv'
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow([
                'Nama Pemberi Dana', 'Nomor Identitas Penerima Dana', 'Tanggal Lahir',
                'Nominal Sisa Pendanaan Berjalan', 'Kode Kualitas Pendanaan', 'Credit Grade',
                'Nominal Biaya Platform', 'Nominal Bunga Yang Diterima Pemberi Dana',
                'Pokok Pendanaan', 'Tenor', 'Kode Tipe Angsuran',
            ])
            writer.writerow(['Lender', '1234560101900001', '1990-01-01', '100', '1', 'A+', '10', '20', '1000', '30', '20'])
        self.assertEqual(self.commit(path)['committed'], 1)
        lender = main.lender_kol_distribution(date(2026, 10, 1))['items'][0]
        result = main.lender_kol_loans(date(2026, 10, 1), 'Platform A', lender['lender_ref'])
        self.assertEqual(result['items'][0]['borrower_identity_no'], '1234560101900001')
        self.assertEqual(result['items'][0]['installment_type_code'], 'Bullet Payment')
        self.assertEqual(result['items'][0]['credit_grade'], 'A+')
        self.assertEqual(result['items'][0]['platform_fee_amount'], '10.00')
        self.assertEqual(result['items'][0]['lender_interest_amount'], '20.00')
        self.assertEqual(result['items'][0]['principal_amount'], '1000.00')
        self.assertEqual(result['items'][0]['tenor_value'], '30')
        with main.database_connection() as db:
            borrower_key = db.execute("SELECT borrower_match_key FROM current_loans LIMIT 1").fetchone()[0]
        evidence = main.borrower_loans(date(2026, 10, 1), borrower_key)
        self.assertEqual(evidence['items'][0]['installment_type_code'], 'Bullet Payment')
        self.assertEqual(evidence['items'][0]['credit_grade'], 'A+')
        self.assertEqual(evidence['items'][0]['platform_fee_amount'], '10.00')
        self.assertEqual(evidence['items'][0]['lender_interest_amount'], '20.00')
        self.assertEqual(evidence['items'][0]['principal_amount'], '1000.00')
        self.assertEqual(evidence['items'][0]['tenor_value'], '30')

    def test_filtered_borrower_and_lender_exports_include_all_scoped_rows(self):
        path = self.root / 'filtered-exports.csv'
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow([
                'Nama Pemberi Dana', 'Nomor Identitas Penerima Dana',
                'Nominal Sisa Pendanaan Berjalan', 'Kode Kualitas Pendanaan',
                'Hari Keterlambatan', 'Kode Tipe Angsuran',
            ])
            writer.writerow(['Lender', '1234560101900001', '100000001', '3', '91', '20'])
            writer.writerow(['Lender', '1234560101900002', '100', '1', '0', '10'])
        self.assertEqual(self.commit(path)['committed'], 1)
        lender = main.lender_kol_distribution(date(2026, 10, 1))['items'][0]
        borrower_path = self.root.parent / 'borrowers.xlsx'
        lender_path = self.root.parent / 'lender-borrowers.xlsx'
        try:
            borrower_result = main.export_borrowers_xlsx(main.FilteredExportRequest(
                path=str(borrower_path), reporting_period='2026-10-01', platforms=['Platform A'],
                criteria=['kol_3_5']))
            self.assertEqual(borrower_result['borrower_rows'], 1)
            from openpyxl import load_workbook
            borrower_workbook = load_workbook(borrower_path, data_only=True)
            borrower_rows = list(borrower_workbook.active.iter_rows(values_only=True))
            self.assertTrue(borrower_workbook.active.tables)
            self.assertEqual(borrower_workbook.active.freeze_panes, 'A2')
            borrower_workbook.close()
            self.assertEqual(borrower_rows[0][1], 'NIK')
            self.assertEqual(borrower_rows[1][1], '1234560101900001')

            lender_result = main.export_lender_borrowers_xlsx(main.LenderEvidenceExportRequest(
                path=str(lender_path), reporting_period='2026-10-01',
                platform_name='Platform A', lender_ref=lender['lender_ref']))
            self.assertEqual(lender_result['loan_rows'], 2)
            lender_workbook = load_workbook(lender_path, data_only=True)
            lender_rows = list(lender_workbook.active.iter_rows(values_only=True))
            self.assertEqual(len(lender_rows), 3)
            self.assertEqual(lender_rows[1][4], 'Bullet Payment')
            self.assertEqual(lender_rows[1][1], '1234560101900001')
            self.assertTrue(lender_workbook.active.tables)
            self.assertEqual(lender_workbook.active.freeze_panes, 'A2')
            lender_workbook.close()
        finally:
            borrower_path.unlink(missing_ok=True)
            lender_path.unlink(missing_ok=True)

    def test_local_api_rejects_wrong_token_and_origin(self):
        from fastapi.testclient import TestClient
        with patch.object(main, 'TOKEN', 'synthetic-token'):
            with TestClient(main.app, base_url='http://127.0.0.1') as client:
                self.assertEqual(client.get('/api/v1/session/status').status_code, 401)
                self.assertEqual(client.get('/api/v1/session/status', headers={'X-Session-Token': 'wrong'}).status_code, 401)
                self.assertEqual(client.get('/api/v1/session/status', headers={'X-Session-Token': 'synthetic-token', 'Origin': 'https://untrusted.example'}).status_code, 403)
                self.assertEqual(client.get('/api/v1/session/status', headers={'X-Session-Token': 'synthetic-token', 'Origin': 'tauri://localhost'}).status_code, 200)
                self.assertEqual(client.get('/api/v1/health', headers={'Host': 'untrusted.example'}).status_code, 400)

    def test_import_cancellation_rolls_back_current_file(self):
        import threading
        path = self.create_csv('cancel.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        request = main.CommitRequest(files=[{'path': str(path), 'platform_name': 'A', 'reporting_period': '2026-10-01', 'expected_sha256': main.safe_candidate(str(path))['sha256']}])
        cancel = threading.Event()
        result = main._commit_import(request, cancel, lambda *_: cancel.set())
        self.assertEqual((result['committed'], result['cancelled']), (0, 1))
        with main.database_connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM loans').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM submissions').fetchone()[0], 0)
        self.assertEqual(list(main.STAGING_DIR.iterdir()), [])

    def test_background_import_job_reports_completion(self):
        import time
        from uuid import UUID
        path = self.create_csv('job.csv', [['Lender', '1234560101900001', '100', '1', '0']])
        request = main.CommitRequest(files=[{'path': str(path), 'platform_name': 'A', 'reporting_period': '2026-10-01', 'expected_sha256': main.safe_candidate(str(path))['sha256']}])
        job_id = UUID(main.start_import_job(request)['job_id'])
        for _ in range(200):
            job = main.import_job_status(job_id)
            if job['status'] in {'completed', 'failed', 'cancelled'}: break
            time.sleep(0.01)
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(job['result']['committed'], 1)



if __name__ == '__main__':
    unittest.main()

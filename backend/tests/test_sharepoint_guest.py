import unittest
from unittest.mock import Mock

from nominatif_desktop.sharepoint_guest import GuestClient


class GuestFolderTests(unittest.TestCase):
    def test_lists_nested_public_folder(self):
        url = 'https://tenant.sharepoint.com/:f:/g/link'
        final = 'https://tenant.sharepoint.com/personal/u/onedrive.aspx?id=%2Fpersonal%2Fu%2FDocuments%2Freports'
        page = Mock(url=final, text='{"listUrl":"/personal/u/Documents",".driveUrl":"https://api.onedrive.com/v1.0/drives/d",".driveAccessToken":"authkey=token"}', is_redirect=False)
        root = Mock(status_code=200, json=lambda: {'id': 'root', 'name': 'reports', 'folder': {}})
        listing = Mock(status_code=200, json=lambda: {'value': [{'id': '1', 'name': '001_OKT26.csv', 'size': 123, 'file': {}, '@content.downloadUrlNoAuth': 'https://files.1drv.com/file'}]})
        client = GuestClient()
        client.client.close()
        client.client = Mock()
        client.client.get.side_effect = [page, root, listing]
        files = list(client._enumerate_guest_sharepoint(url))
        self.assertEqual([f.name for f in files], ['001_OKT26.csv'])
        self.assertEqual(files[0].size, 123)

    def test_rejects_untrusted_redirect_before_fetch(self):
        client = GuestClient()
        client.client.close()
        client.client = Mock()
        client.client.get.return_value = Mock(is_redirect=True, headers={'location': 'https://evil.example/path'})
        with self.assertRaises(ValueError):
            list(client._enumerate_guest_sharepoint('https://tenant.sharepoint.com/link'))
        self.assertEqual(client.client.get.call_count, 1)


if __name__ == '__main__':
    unittest.main()

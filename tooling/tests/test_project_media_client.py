import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from project_media_client import ProjectMedia

class ProjectMediaTest(unittest.TestCase):
    def test_engine_must_be_loopback_and_cannot_forward_credentials(self):
        with patch.dict(os.environ,{'TV7_ENGINE_URL':'http://localhost:7070','TV7_ENGINE_TOKEN':'fixture\nsecret'}):
            with self.assertRaisesRegex(ValueError,'token configuration') as error: ProjectMedia()
            self.assertNotIn('fixture',str(error.exception))
        for url in ('https://example.com','http://name:password@localhost','http://localhost/?token=x'):
            with patch.dict(os.environ,{'TV7_ENGINE_URL':url}):
                with self.assertRaises(ValueError): ProjectMedia()

    def test_package_cannot_escape_granted_roots(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside, patch.dict(os.environ,{'TV7_ENGINE_URL':'http://127.0.0.1:7070','TV7_MEDIA_ALLOWED_ROOTS':'[]'}):
            root=Path(directory).resolve();file=Path(outside)/'outside.mp4';file.write_bytes(b'fixture')
            (root/'package.json').write_text(json.dumps({'assets':[{'asset_id':'clip','role':'clip','uri':str(file),'sha256':'a'*64}]}))
            with patch.object(ProjectMedia,'request') as request:
                report=ProjectMedia().connect(root,'package.json')
                self.assertFalse(report['connected']);self.assertIn('outside',report['errors'][0]['message']);request.assert_not_called()

    def test_media_upload_streams_and_does_not_include_source_paths(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{'TV7_ENGINE_URL':'http://127.0.0.1:7070','TV7_MEDIA_ALLOWED_ROOTS':'[]'}):
            root=Path(directory).resolve();(root/'clip.mp4').write_bytes(b'fixture')
            (root/'package.json').write_text(json.dumps({'assets':[{'asset_id':'clip','role':'clip','uri':str(root/'clip.mp4'),'sha256':'a'*64}]}))
            captured=[]
            def send(path,data=None,headers=None):
                captured.append((path,b''.join(data),headers));return {'sha256':'a'*64}
            with patch.object(ProjectMedia,'request',side_effect=send):
                report=ProjectMedia().connect(root,'package.json')
            self.assertEqual(report['connected'],['clip']);self.assertIn(b'fixture',captured[0][1]);self.assertNotIn(str(root).encode(),captured[0][1]);self.assertEqual(len(captured[0][1]),int(captured[0][2]['Content-Length']))

    def test_settings_returns_only_configured_profile(self):
        with patch.dict(os.environ,{'TV7_ENGINE_URL':'http://127.0.0.1:7070','TV7_CREATOR_PROFILE_ID':'one'}), patch.object(ProjectMedia,'request',return_value={'profiles':[{'id':'other','producerSettings':{'private':'other'}},{'id':'one','producerSettings':{'display_name':'Example'}}]}):
            result=ProjectMedia().settings();self.assertEqual(result,{'creator_profile_id':'one','producer_settings':{'display_name':'Example'}})

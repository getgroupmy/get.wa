import os, tempfile, shutil, unittest, subprocess
from pathlib import Path
from unittest.mock import patch
from ops import manager as m

class SignedTags(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ssh-keygen'),'requires OpenSSH')
    def test_signed_release(self):
        previous=Path.cwd()
        self.addCleanup(os.chdir,previous)
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            os.chdir(d)
            try:
                m.run('ssh-keygen','-q','-t','ed25519','-N','','-f','release')
                allowed=d/'allowed'
                allowed.write_text('get-wa-release '+Path('release.pub').read_text())
                m.run('git','init','-q','-b','main','origin')
                os.chdir('origin')
                for k,v in [('user.email','test@localhost'),('user.name','WA Test'),('gpg.format','ssh'),('user.signingkey',str(d/'release'))]:
                    m.run('git','config',k,v)
                Path('VERSION').write_text('0.3.0')
                m.run('git','add','VERSION')
                m.run('git','commit','-m','test')
                m.run('git','tag','-s','v0.3.0','-m','test')
                m.run('git','tag','v0.2.0')
                os.chdir(d)
                m.run('git','clone','-q','origin','host')
                os.chdir('host')
                with patch.dict(os.environ,WA_ALLOWED_SIGNERS=str(allowed)):
                    self.assertEqual(m.latest(),'v0.3.0')
                    self.assertEqual(m.verify('v0.3.0'),m.run('git','rev-parse','HEAD'))
                    with self.assertRaises(subprocess.CalledProcessError):
                        m.verify('v0.2.0')
                    allowed.write_text('other '+(d/'release.pub').read_text())
                    with self.assertRaises(ValueError):
                        m.verify('v0.3.0')
            finally:
                os.chdir(previous)

import os, sqlite3, time
from pathlib import Path
folder=Path(os.environ.get('BACKUP_DIR','/backups'))
folder.mkdir(exist_ok=True)
dest=folder/time.strftime('wa-%Y%m%d-%H%M%S.db')
src=Path(os.getenv('DB','wa.db')).resolve()
with sqlite3.connect(src.as_uri()+'?mode=ro',uri=True) as source, sqlite3.connect(str(dest)+'.tmp') as out:
    source.backup(out)
    if out.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
        raise RuntimeError('Invalid snapshot')
os.replace(str(dest)+'.tmp',dest)
print(dest)

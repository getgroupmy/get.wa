"""Provision the dedicated Mac connector without printing its credential."""
import os, pathlib, plistlib, re, secrets, shutil, sys

os.umask(0o077)
base=pathlib.Path(__file__).resolve().parent
env=base.parent/'.env'
root=pathlib.Path.home()/'Library/Application Support/GET.WA/linked'
root.mkdir(parents=True,exist_ok=True)
node=shutil.which('node')
if not node or not env.is_file():
    sys.exit('Install Node 22.14+ and initialize GET.WA .env first.')
values=dict(line.split('=',1) for line in env.read_text().splitlines() if '=' in line and not line.startswith('#'))
if 'LINK_KEY' not in values and 'LINK_NUMBER' not in values:
    number=input('Authorized business number, including country code (digits only): ').strip()
    if not re.fullmatch('[1-9][0-9]{7,14}',number):
        sys.exit('Invalid business number')
    token=secrets.token_hex(32)
    with env.open('a') as f:
        f.write(f'\nLINK_NUMBER={number}\nLINK_KEY={token}\n')
else:
    token=values.get('LINK_KEY','')
    if not re.fullmatch('[a-f0-9]{64}',token) or not re.fullmatch('[1-9][0-9]{7,14}',values.get('LINK_NUMBER','')):
        sys.exit('Check LINK_KEY and LINK_NUMBER in .env')
(root/'token').write_text(token)
(root/'token').chmod(0o600)
agent=pathlib.Path.home()/'Library/LaunchAgents/my.get.wa.linked.plist'
agent.parent.mkdir(parents=True,exist_ok=True)
agent.write_bytes(plistlib.dumps(dict(Label='my.get.wa.linked',ProgramArguments=[node,str(base/'bridge.cjs')],
    RunAtLoad=True,KeepAlive=True,ThrottleInterval=30,StandardErrorPath=str(root/'bridge.log'))))
print('Connector configured. Recreate the gateway before enabling in the owner console.')

"""Run on the deployment Mac in a dedicated GET.WA checkout."""
import json, os, re, subprocess, time, urllib.request, shutil, sys
from pathlib import Path
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
URL='http://127.0.0.1:8765'
APK=ROOT/'apk'
def run(*cmd,timeout=1200,**kw):
    return subprocess.check_output(cmd,timeout=timeout,text=True,**kw).strip()

def version(tag):
    if not re.fullmatch(r'v?[0-9]+\.[0-9]+\.[0-9]+',tag):
        raise ValueError('Expected stable release')
    return tuple(map(int,tag.removeprefix('v').split('.')))

def latest():
    tags=run('git','ls-remote','--refs','--tags','origin',timeout=45)
    choices=[line.split('/')[-1] for line in tags.splitlines() if re.fullmatch(r'[a-f0-9]+\s+refs/tags/v\d+\.\d+\.\d+',line)]
    return max(choices,key=version,default='')

def verify(tag):
    version(tag)
    run('git','fetch','origin','tag',tag,timeout=120)
    ref='refs/tags/'+tag
    allowed=os.getenv('WA_ALLOWED_SIGNERS')
    if allowed:
        path=Path(allowed).resolve(strict=True)
        if path.is_relative_to(ROOT) or not path.is_file():
            raise ValueError('Pin SSH signers outside checkout')
        raw=run('git','-c','gpg.format=ssh','-c','gpg.ssh.allowedSignersFile='+str(path),
                'verify-tag',ref,stderr=subprocess.STDOUT,env=dict(os.environ,LC_ALL='C'))
        if 'Good "git" signature for get-wa-release with ' not in raw:
            raise ValueError('Untrusted release principal')
    else:
        fingerprint=os.environ['WA_SIGNER'].upper()
        if not re.fullmatch('[A-F0-9]{40,64}',fingerprint):
            raise ValueError('Invalid signing fingerprint')
        raw=run('git','verify-tag','--raw',ref,stderr=subprocess.STDOUT)
        if not any(line.startswith('[GNUPG:] VALIDSIG '+fingerprint+' ') for line in raw.splitlines()):
            raise ValueError('Untrusted signer')
    commit=run('git','rev-parse',ref+'^{commit}')
    if run('git','show',commit+':VERSION')!=tag[1:]:
        raise ValueError('Release mismatch')
    return commit

def clean():
    if run('git','status','--porcelain','--untracked-files=normal'):
        raise RuntimeError('Dirty deployment checkout')

def healthy(expected):
    for _ in range(45):
        try:
            with urllib.request.urlopen(URL+'/health',timeout=2) as r:
                if json.load(r)['version']==expected:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False

def deploy(tag):
    clean()
    old=run('git','rev-parse','HEAD')
    previous=Path('VERSION').read_text().strip()
    if version(tag)<=version(previous):
        raise ValueError('No higher version')
    new=verify(tag)
    run('git','merge-base','--is-ancestor',old,new)
    run('docker','compose','exec','-T','gateway','python','backup.py')
    try:
        run('git','switch','--detach',new)
        run('docker','compose','up','-d','--build')
        if not healthy(tag[1:]):
            raise RuntimeError('Health failed')
    except Exception:
        run('git','switch','--detach',old)
        run('docker','compose','up','-d','--build')
        if not healthy(previous):
            raise RuntimeError('Rollback failed')
        return 'Rolled back to '+previous
    return 'Updated to '+tag

def keychain_password():
    """Read the signing password from the macOS login Keychain, if it is there."""
    if sys.platform!='darwin':
        return ''
    try:
        return run('security','find-generic-password','-s','get-wa-android-signing','-w',timeout=20,stderr=subprocess.DEVNULL)
    except (OSError,subprocess.SubprocessError):
        return ''

def build(signed):
    clean()
    sign={k:os.environ.get('WA_SIGN_'+k,'') for k in ('FILE','STORE','ALIAS','PASSWORD')}
    if signed:
        # Looked up here as well as in start.sh, because a self-update restarts manager.py directly.
        sign['PASSWORD']=sign['PASSWORD'] or keychain_password()
        sign['STORE']=sign['STORE'] or sign['PASSWORD']
        if not all(sign.values()):
            raise RuntimeError('Signing configuration incomplete')
    variant='release' if signed else 'debug'
    commit=run('git','rev-parse','HEAD')
    code=str(int(time.time()))
    env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','JAVA_HOME','ANDROID_HOME','ANDROID_SDK_ROOT','LANG','TMPDIR')}
    if signed:
        env.update({'WA_SIGN_'+k:v for k,v in sign.items()})
    run('gradle','--no-daemon','-p','android','clean','assemble'+variant.title(),'-PbuildCode='+code,env=env)
    source=Path('android/build/outputs/apk')/variant/('android-'+variant+'.apk')
    if not source.is_file():
        raise RuntimeError('No signed APK produced')
    dest='get-wa.apk' if signed else 'debug.apk'
    shutil.copyfile(source,APK/(dest+'.tmp'))
    os.replace(APK/(dest+'.tmp'),APK/dest)
    result={'build':variant+' ready · '+code}
    if signed:
        result.update(apk=code,built_commit=commit)
    return result

def poll(state):
    req=urllib.request.Request(URL+'/manager/poll',data=json.dumps(state).encode(),
        headers={'Content-Type':'application/json','X-Manager-Key':os.environ['MANAGER_KEY']})
    with urllib.request.urlopen(req,timeout=8) as r:
        return json.load(r)

def decide(action,auto,running,tag):
    """After a tag check, return ('install', None) or ('report', message)."""
    newer=bool(tag) and version(tag)>version(running)
    if not newer:
        return 'report','Already current'
    if action=='update' or (not action and auto=='on'):
        return 'install',None
    if auto=='on':
        return 'report','Update available · '+tag+' · installing automatically'
    return 'report','Update available · '+tag+' · use Install latest verified release'

def describe(e):
    """A short, credential-free reason for the console. Details stay in the host log."""
    if isinstance(e,(RuntimeError,ValueError)) and str(e):
        return str(e)
    if isinstance(e,KeyError):
        return 'Missing setting '+str(e).strip("'")
    if isinstance(e,FileNotFoundError) and e.filename:
        return 'Command not found: '+Path(str(e.filename)).name
    if isinstance(e,subprocess.CalledProcessError):
        return Path(str(e.cmd[0])).name+' exited with code '+str(e.returncode)
    if isinstance(e,subprocess.TimeoutExpired):
        return Path(str(e.cmd[0])).name+' timed out'
    return type(e).__name__

def loop():
    APK.mkdir(exist_ok=True)
    state={}
    due=0
    backup_due=0
    while True:
        try:
            config=poll(state)
        except Exception as e:
            print('Manager offline',type(e).__name__,flush=True)
            time.sleep(15)
            continue
        state={}
        action=config['action']
        try:
            if time.time()>=backup_due and not action and os.getenv('WA_DAILY_BACKUP')=='1':
                backup_due=time.time()+3600
                run('docker','compose','exec','-T','gateway','python','backup.py')
                backup_due=time.time()+86400
                state['backup']=datetime.now(timezone.utc).isoformat()
            state['commit']=run('git','rev-parse','HEAD')
            if action in ('build','signed'):
                state.update(build(action=='signed'))
            elif action or time.time()>=due:
                # Only the scheduled check moves the schedule. A manual check or install keeps it.
                if not action:
                    due=time.time()+21600
                tag=latest()
                state.update(latest=tag or 'No stable tags',checked=datetime.now(timezone.utc).isoformat())
                step,message=decide(action,config['auto'],config['version'],tag)
                if step=='install':
                    state['result']=deploy(tag)
                    # Send status on the next iteration, then restart with updated code.
                    if state['result'].startswith('Updated'):
                        os.environ['WA_RESULT']=state['result']
                        os.execv(sys.executable,[sys.executable,'ops/manager.py'])
                else:
                    state['result']=message
                    if action and config['auto']=='on' and message.startswith('Update available'):
                        due=0  # auto-update installs it on the next pass instead of hours later
            state['next_check']=datetime.fromtimestamp(max(due,time.time()),timezone.utc).isoformat()
            if 'WA_RESULT' in os.environ:
                state['result']=os.environ.pop('WA_RESULT')
        except Exception as e:
            reason=describe(e)
            state['build' if action in ('build','signed') else 'result']='Failed · '+reason+' (see host log)'
            print('Operation failed:',type(e).__name__,reason,flush=True)
        time.sleep(10)

if __name__=='__main__':
    loop()

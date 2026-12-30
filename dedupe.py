from pathlib import Path
import argparse, csv, hashlib, os, tempfile
from collections import defaultdict
from pathlib import Path
import dropbox
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

SCOPES = ['https://www.googleapis.com/auth/drive.readonly']

def clients():
    db = dropbox.Dropbox(oauth2_refresh_token=os.environ['DROPBOX_REFRESH_TOKEN'], app_key=os.environ['DROPBOX_APP_KEY'], app_secret=os.environ['DROPBOX_APP_SECRET'],
        scope=["files.metadata.read", "files.content.read"])
    token = Path('google_token.json')
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES).run_local_server(port=0)
        token.write_text(creds.to_json())
    return db, build('drive', 'v3', credentials=creds)

def inventory(db, drive):
    result = db.files_list_folder('', recursive=True)
    while True:
        for f in result.entries:
            if isinstance(f, dropbox.files.FileMetadata):
                yield dict(provider='dropbox', id=f.id, name=f.path_display, size=f.size, version=f.rev, eligible=True)
        if not result.has_more: break
        result = db.files_list_folder_continue(result.cursor)
    page = None
    while True:
        result = drive.files().list(q="trashed = false and 'me' in owners", spaces='drive', fields='nextPageToken,files(id,name,size,version,mimeType,capabilities(canTrash),parents)', pageSize=1000, pageToken=page).execute()
        for f in result.get('files', []):
            if 'size' in f and not f['mimeType'].startswith('application/vnd.google-apps.'):
                yield dict(provider='drive', id=f['id'], name=f['name'], size=int(f['size']), version=f['version'], eligible=f.get('capabilities',{}).get('canTrash',False))
        page = result.get('nextPageToken')
        if not page: break

def local_inventory(folder):
    for path in Path(folder).resolve().rglob('*'):
        if path.is_file() and not path.is_symlink():
            stat = path.stat()
            yield dict(
                provider='local',
                id=str(path),
                name=str(path),
                size=stat.st_size,
                version=str(stat.st_mtime_ns),
                eligible=True
            )

def digest(f, db, drive):
    if f['provider'] == 'local':
        with open(f['id'], 'rb') as stream:
            result = hashlib.file_digest(stream, 'sha256').hexdigest()
        check_version(f, db, drive)
        return result
    h = hashlib.sha256(); count = 0
    if f['provider'] == 'dropbox':
        meta, response = db.files_download(f['id'], rev=f['version'])
        with response:
            for chunk in response.iter_content(1024*1024):
                h.update(chunk); count += len(chunk)
    else:
        with tempfile.TemporaryFile() as tmp:
            dl = MediaIoBaseDownload(tmp, drive.files().get_media(fileId=f['id']), chunksize=8*1024*1024)
            done = False
            while not done: _, done = dl.next_chunk(num_retries=5)
            tmp.seek(0)
            while chunk := tmp.read(1024*1024):
                h.update(chunk); count += len(chunk)
    if count != f['size']: raise RuntimeError('File size changed during scan')
    check_version(f, db, drive)
    return h.hexdigest()

def check_version(f, db, drive):
    if f['provider'] == 'local':
        stat = Path(f['id']).stat()
        if str(stat.st_mtime_ns) != f['version'] or stat.st_size != f['size']:
            raise RuntimeError('Local file changed during scan')
        return
    if f['provider']=='dropbox':
        m = db.files_get_metadata(f['id'])
        valid = isinstance(m, dropbox.files.FileMetadata) and m.rev == f['version'] and m.path_display == f['name']
    else:
        m = drive.files().get(fileId=f['id'], fields='version,trashed,ownedByMe').execute()
        valid = m['version']==f['version'] and not m['trashed'] and m['ownedByMe']
    if not valid: raise RuntimeError('File changed or no longer accessible: '+f['name'])

def main():
    p=argparse.ArgumentParser(); p.add_argument('--apply',action='store_true'); p.add_argument('--report',default='duplicates.csv'); p.add_argument('--local'); p.add_argument('--inventory-only', action='store_true'); args=p.parse_args()
    if args.apply:
        p.error('Scanner is read-only. Apply is disabled.')
    if args.local and not Path(args.local).is_dir():
        p.error('Local directory does not exist')
    db,drive=(None,None) if args.local else clients(); sizes=defaultdict(list); hashes=defaultdict(list)
    for f in (local_inventory(args.local) if args.local else inventory(db,drive)): sizes[f['size']].append(f)
    if args.inventory_only:
        files = [f for group in sizes.values() for f in group]
        candidates = [f for group in sizes.values() if len(group)>1 for f in group]

        for provider in sorted({f['provider'] for f in files}):
            items = [f for f in files if f['provider']==provider]
            pending = [f for f in candidates if f['provider']==provider]

            print(f"Provider: {provider}")
            print(f"Files: {len(items):,}")
            print(f"Total GiB: {sum(f['size'] for f in items)/1024**3:.2f}")
            print(f"Files requiring hashing: {len(pending):,}")
            print(f"Hashing workload GiB: {sum(f['size'] for f in pending)/1024**3:.2f}")
            print(f"Largest candidate GiB: {max((f['size'] for f in pending), default=0)/1024**3:.2f}")
            print()

        print("Inventory complete. No file contents downloaded or deleted.")
        return

    for group in sizes.values():
        if len(group)<2: continue
        for f in group:
            print('Hashing',f['provider'],repr(f['name']))
            f['sha256']=digest(f,db,drive); hashes[f['sha256']].append(f)
    rows=[]; actions=[]
    for group in hashes.values():
        if len(group)<2: continue
        for provider in ('dropbox','drive','local'):
            local=sorted((f for f in group if f['provider']==provider),key=lambda f:(f['eligible'],f['name'].casefold(),f['id']))
            if not local: continue
            keeper=local[0]
            for f in local:
                action='KEEP' if f is keeper else ('CANDIDATE' if f['eligible'] else 'PROTECTED')
                rows.append(dict(**f,action=action,keeper_id=keeper['id'],cross_provider=len({x['provider'] for x in group})>1))
                if action=='CANDIDATE': actions.append((f,keeper))
    fields=['provider','id','name','size','version','eligible','sha256','action','keeper_id','cross_provider']
    with open(args.report,'w',newline='',encoding='utf-8-sig') as out:
        w=csv.DictWriter(out,fieldnames=fields); w.writeheader()
        for row in rows:
            # Prevent spreadsheet formula injection from filenames.
            w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r','\n')) else v) for k,v in row.items()})
    print(f'{len(actions)} candidates; {sum(f["size"] for f,k in actions):,} bytes potentially reclaimable. Report: {args.report}')
    print('Dry run: no files changed.')


if __name__=='__main__': main()

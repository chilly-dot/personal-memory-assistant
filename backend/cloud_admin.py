"""Interactive account creation; passwords never enter shell argv or a .env file."""
import getpass
import hashlib
import argparse
from . import accounts

def link_backup(record,old_password):
    proof=accounts.digest(old_password,hashlib.sha256(('personal-memory-backup-v1:'+record['username']).encode()).digest())
    with accounts.LOCK:
        data=accounts.accounts()
        for row in data:
            if row['id']==record['id']:
                known=list(dict.fromkeys([*row.get('backup_verifiers',[]),proof]))
                if len(known)>10:raise ValueError('最多关联10个历史备份身份')
                row['backup_verifiers']=known
        accounts._write('accounts.json',{'accounts':data})

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--link-backup',action='store_true');args=parser.parse_args()
    name=input('Cloud account username (use the SAME username as your backup): ').strip()
    password=getpass.getpass('Cloud password (at least 10 characters): ')
    if args.link_backup:
        record=next((r for r in accounts.accounts() if r['username']==name),None)
        if not accounts.verify(record,password):raise SystemExit('Cloud account authentication failed')
        link_backup(record,getpass.getpass('Existing PC account password: '))
        print('Linked backup identity; cloud login password is unchanged');return
    if password!=getpass.getpass('Repeat password: '):raise SystemExit('Passwords differ; nothing changed')
    migrate=input('Link an existing PC backup account with this username? [y/N]: ').strip().lower()=='y'
    old_password=getpass.getpass('Existing PC account password (not the ZIP password): ') if migrate else None
    record=accounts.register(name,password)
    if old_password is not None:
        link_backup(record,old_password)
    print('Created account: '+record['username'])

if __name__=='__main__':main()

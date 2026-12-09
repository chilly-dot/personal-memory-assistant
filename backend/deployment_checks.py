"""No sockets, trust-store changes, paid calls or business-data mutations."""
import ssl
import sqlite3
import shutil

def certificate_check(cert,key,hostname):
    server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);server.minimum_version=ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(cert,key)
    # Explicit context avoids create_default_context's SSLKEYLOGFILE side effect.
    client=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);client.load_verify_locations(cafile=str(cert))
    client.verify_flags|=ssl.VERIFY_X509_STRICT
    if hasattr(ssl,'VERIFY_X509_PARTIAL_CHAIN'):client.verify_flags|=ssl.VERIFY_X509_PARTIAL_CHAIN
    client.minimum_version=ssl.TLSVersion.TLSv1_2
    ci,co,si,so=[ssl.MemoryBIO() for _ in range(4)]
    c=client.wrap_bio(ci,co,server_side=False,server_hostname=str(hostname));s=server.wrap_bio(si,so,server_side=True)
    done=[False,False]
    for _ in range(30):
        for i,side in enumerate((c,s)):
            if done[i]:continue
            try:side.do_handshake();done[i]=True
            except ssl.SSLWantReadError:pass
        outgoing=co.read()
        if outgoing:si.write(outgoing)
        outgoing=so.read()
        if outgoing:ci.write(outgoing)
        if all(done):
            peer=c.getpeercert()
            return {'valid':True,'hostname_verified':True,'expires_at':peer.get('notAfter'),'tls_version':c.version(),
                    'network_access':False,'browser_trust_verified':False}
    raise ValueError('证书本地握手未能完成')

def readiness(root):
    checks=[]
    def add(name,ok):checks.append({'name':name,'passed':bool(ok)})
    add('data_directory',root.is_dir())
    if root.is_dir():add('disk_space',shutil.disk_usage(root).free>=512*1024*1024)
    for name in ('teams.sqlite3','sessions.sqlite3'):
        path=root/name
        if not path.exists():add(name,True);continue
        db=None
        try:
            db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
            db.execute('PRAGMA query_only=ON')
            valid=db.execute('PRAGMA quick_check').fetchmany(2)==[('ok',)]
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if name=='teams.sqlite3':valid=valid and {'organizations','members','spaces','documents','files'}.issubset(tables) and db.execute('PRAGMA user_version').fetchone()[0] in (1,2,3,4)
            else:valid=valid and {'digest','account_id','expires','created'}.issubset({r[1] for r in db.execute('PRAGMA table_info(sessions)')})
            add(name,valid)
        except (sqlite3.Error,OSError):add(name,False)
        finally:
            if db:db.close()
    return {'ready':all(c['passed'] for c in checks),'checks':checks,'scope':'service_storage',
            'read_only':True,'paid_calls':0,'limits':'不证明模型接口可用、其他电脑可达、备份可恢复或磁盘可写；数据库不存在时不创建。'}

"""Frozen round-5 search reference (52032a2), used exclusively for comparisons."""
from .. import collaboration as teams
import re


def tokens(text):
    result=[]
    for part in re.findall(r'[a-z0-9_]+|[\u3400-\u9fff]+',text.casefold()):
        if re.match('[\u3400-\u9fff]',part):result.extend(part[i:i+2] for i in range(max(1,len(part)-1)))
        else:result.append(part[:100])
    return list(dict.fromkeys(result))


def search(space,query,k=5):
    words=tokens(query)[:32]
    with teams.transaction() as db:
        s=teams.space_access(db,space);rows=[]
        if words:
            expression=' OR '.join('"'+w+'"' for w in words)
            rows=[dict(r) for r in db.execute('''SELECT d.id,d.space,d.title,d.body,d.version,bm25(document_search,0,0,4,1) AS rank
                FROM document_search JOIN documents d ON d.id=document_search.id
                WHERE document_search MATCH ? AND document_search.space=? ORDER BY rank,d.id LIMIT ?''',(expression,space,k))]
        teams.audit(db,s['org'],'document.search',space,results=len(rows))
        for row in rows:
            positions=[row['body'].casefold().find(w) for w in words]
            start=max(0,min((p for p in positions if p>=0),default=0)-150)
            row['text']=row.pop('body')[start:start+2400]
            row['source_id']='team:'+space+':'+row['id']
        return rows

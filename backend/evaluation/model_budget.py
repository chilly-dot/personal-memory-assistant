"""Persistent evaluation-wide spending ledger, including uncertain requests.

Conservative CNY estimates at verified peak prices, never a provider invoice.
No credentials, prompts, answers or endpoints are stored in this ledger.
"""
from contextlib import contextmanager
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

INPUT_PRICE=Decimal('2')
OUTPUT_PRICE=Decimal('8')
MILLION=Decimal(1000000)


class EvaluationBudgetExceeded(RuntimeError):pass


class Ledger:
    def __init__(self,path,cap):
        self.path=Path(path);self.cap=Decimal(str(cap))
        if not self.cap.is_finite() or not 0<self.cap<=8:raise ValueError('This evaluation cap must be within 8 CNY')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS budget(cap TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY,state TEXT NOT NULL,reserved TEXT NOT NULL,charged TEXT NOT NULL,input_tokens INTEGER,output_tokens INTEGER)')
            row=db.execute('SELECT cap FROM budget').fetchone()
            if row and self.cap!=Decimal(row[0]):raise ValueError('Existing ledger cap cannot be changed')
            if not row:db.execute('INSERT INTO budget VALUES (?)',(str(self.cap),))

    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path,timeout=20)
        try:
            db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
            yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()

    def reserve(self,payload):
        if payload.get('model')!='deepseek-flash' or payload.get('thinking')!={'type':'disabled'}:
            raise ValueError('Only the explicitly priced non-thinking Flash evaluation is allowed')
        maximum=payload.get('max_tokens')
        if not isinstance(maximum,int) or isinstance(maximum,bool) or not 1<=maximum<=1500:raise ValueError('Bounded output required')
        # Generous byte-based reservation includes template/schema overhead.
        # The provider usage settles it; missing/unknown usage keeps this amount.
        estimated_input=2*len(json.dumps(payload,ensure_ascii=False).encode())+4096
        estimate=(estimated_input*INPUT_PRICE+maximum*OUTPUT_PRICE)/MILLION
        identity=uuid4().hex
        with self.connection() as db:
            rows=db.execute('SELECT charged FROM calls').fetchall()
            spent=sum((Decimal(r[0]) for r in rows),Decimal(0))
            if len(rows)>=180 or spent+estimate>self.cap:raise EvaluationBudgetExceeded('Evaluation request/cost cap reached before sending')
            db.execute('INSERT INTO calls VALUES (?,?,?,?,NULL,NULL)',(identity,'pending',str(estimate),str(estimate)))
        return identity

    def settle(self,identity,usage=None):
        with self.connection() as db:
            row=db.execute('SELECT state,reserved FROM calls WHERE id=?',(identity,)).fetchone()
            if not row or row[0]!='pending':raise ValueError('Unknown or already settled reservation')
            inp=(usage or {}).get('prompt_tokens');out=(usage or {}).get('completion_tokens')
            valid=all(isinstance(v,int) and not isinstance(v,bool) and v>=0 for v in (inp,out))
            if valid:
                actual=(inp*INPUT_PRICE+out*OUTPUT_PRICE)/MILLION
                # An unexpected provider usage above reservation stops all later calls.
                if actual>Decimal(row[1]):
                    db.execute('UPDATE calls SET state=?,charged=? WHERE id=?',('usage_exceeds_reservation',str(max(actual,self.cap)),identity))
                else:db.execute('UPDATE calls SET state=?,charged=?,input_tokens=?,output_tokens=? WHERE id=?',('provider_usage',str(actual),inp,out,identity))
            else:db.execute('UPDATE calls SET state=? WHERE id=?',('unknown',identity))

    def summary(self):
        with self.connection() as db:rows=db.execute('SELECT state,charged,input_tokens,output_tokens FROM calls').fetchall()
        return {'cap_cny':float(self.cap),'requests':len(rows),'conservative_cost_cny':float(sum((Decimal(r[1]) for r in rows),Decimal(0))),
            'prompt_tokens':sum(r[2] or 0 for r in rows),'completion_tokens':sum(r[3] or 0 for r in rows),
            'uncertain_requests':sum(r[0]!='provider_usage' for r in rows),
            'input_peak_cny_per_million':float(INPUT_PRICE),'output_peak_cny_per_million':float(OUTPUT_PRICE),
            'price_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',
            'price_checked':'2026-12-05','basis':'Peak-price conservative estimate, not an invoice; unknowns retain reservations'}

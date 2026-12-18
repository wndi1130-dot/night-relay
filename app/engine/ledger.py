# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Ledger of proposed fees only. The venue keeps the customer's whole payment."""
import json
from ..db import emit
from .common import require
from .relay import row_for, Stage


def nearest_even(numerator):
    q, r = divmod(numerator,100)
    return q + int(r > 50 or (r == 50 and q % 2 == 1))


def split_fees_exact_krw(amount_krw):
    require(type(amount_krw) is int and 0 <= amount_krw <= 100_000_000, "INVALID_AMOUNT",400)
    total = nearest_even(amount_krw*6)
    sender = nearest_even(amount_krw*4)
    return total,sender,total-sender


def signature(kind,oid,amount,sender,dest,res):
    return json.dumps([kind,oid,amount,sender,dest,res],separators=(",",":"))


def replay(db,key,sig):
    old = db.execute("SELECT * FROM actions WHERE idem=?",(key,)).fetchone()
    if old:
        require(old["signature"]==sig,"IDEMPOTENCY_CONFLICT")
        return {"status":"DUPLICATE_IGNORED","order_id":old["oid"]}
    return None


def entries(db,oid,key,fee):
    total, pay, retained = fee
    require(pay+retained==total,"UNBALANCED")
    for account, net in (("RECEIVABLE",total),("PAYABLE",-pay),("REVENUE:PLATFORM",-retained)):
        db.execute("INSERT INTO postings(idem,oid,account,debit,credit) VALUES(?,?,?,?,?)",
                   (key,oid,account,max(0,net),max(0,-net)))
    return {"total_6":total,"sender_4":pay,"platform_2":retained}


def accrue(db,now,key,oid,amount,sender,dest,res=None):
    require(sender!=dest,"SELF_REFERRAL")
    require(type(amount) is int and 0<amount<=100_000_000,"INVALID_AMOUNT",400)
    sig=signature("ACCRUE",oid,amount,sender,dest,res)
    old=replay(db,key,sig)
    if old:
        return old
    require(not db.execute("SELECT 1 FROM orders WHERE oid=?",(oid,)).fetchone(),"ORDER_EXISTS")
    if res is not None:
        r=row_for(db,res)
        require(r["origin"]==sender and r["dest"]==dest,"REJECTED_STORE_MISMATCH")
        require(r["status"]==Stage.CHECKED_IN and r["released"] is None,"CHECKIN_REQUIRED")
    reverse = db.execute("""SELECT 1 FROM orders WHERE sender=? AND dest=? AND state='POSTED'
                          AND at BETWEEN ? AND ? LIMIT 1""",(dest,sender,now-86400,now)).fetchone()
    state="REVIEW" if reverse else "POSTED"
    db.execute("INSERT INTO orders VALUES(?,?,?,?,?,0,?,?)",(oid,res,sender,dest,amount,now,state))
    db.execute("INSERT INTO actions VALUES(?,?,?,?,?,?)",(key,oid,"ACCRUE",amount,sig,now))
    if res is not None:
        db.execute("UPDATE visits SET status=?,paid=?,amount=? WHERE res_id=?",
                   (Stage.REVIEW if reverse else Stage.SETTLED,now,amount,res))
    if reverse:
        db.execute("INSERT INTO collusion_hold_queue VALUES(?,?,?)",(oid,now,"RECIPROCAL_24H"))
        emit(db,now,"COLLUSION_HELD",dest,res,oid)
        return {"status":"HELD_RECIPROCAL_LOOP_24H","order_id":oid}
    fees=entries(db,oid,key,split_fees_exact_krw(amount))
    emit(db,now,"SETTLED",dest,res,f"{amount:,}원 · 매장 입력")
    return {"status":"POSTED","order_id":oid,"amount_krw":amount,"fees":fees,**fees}


def settle(db,now,res,key,oid,amount,store=None):
    r=row_for(db,res)
    if store is not None:
        require(r["dest"]==store,"REJECTED_STORE_MISMATCH")
    return accrue(db,now,key,oid,amount,r["origin"],r["dest"],res)


def refund(db,now,key,oid,amount,sender=None,dest=None):
    r=db.execute("SELECT * FROM orders WHERE oid=?",(oid,)).fetchone()
    require(r and r["state"]=="POSTED","REJECTED_NO_ACCRUE")
    require((sender is None or sender==r["sender"]) and (dest is None or dest==r["dest"]),
            "REJECTED_STORE_MISMATCH")
    require(type(amount) is int and amount>0,"INVALID_AMOUNT",400)
    sig=signature("REFUND",oid,amount,r["sender"],r["dest"],r["res_id"])
    old=replay(db,key,sig)
    if old:
        return old
    before=r["amount"]-r["refunded"]
    after=before-amount
    require(after>=0,"REJECTED_OVER_REFUND")
    # Reprice the remaining amount. The signed differences telescope even at half-won boundaries.
    delta=tuple(a-b for a,b in zip(split_fees_exact_krw(after),split_fees_exact_krw(before)))
    db.execute("INSERT INTO actions VALUES(?,?,?,?,?,?)",(key,oid,"REFUND",amount,sig,now))
    db.execute("UPDATE orders SET refunded=refunded+? WHERE oid=?",(amount,oid))
    fees=entries(db,oid,key,delta)
    if r["res_id"]:
        db.execute("UPDATE visits SET amount=?,status=? WHERE res_id=?",
                   (after,Stage.REFUNDED if after==0 else Stage.SETTLED,r["res_id"]))
    emit(db,now,"REFUNDED",r["dest"],r["res_id"],f"{amount:,}원 반환 · 잔액 {after:,}원")
    return {"status":"REFUNDED","order_id":oid,"fees":fees,"remaining_krw":after}


def counter_payments(db,scope):
    slots=",".join("?" for _ in scope)
    rows=db.execute(f"""SELECT o.res_id res,o.dest sid,o.amount,o.amount-o.refunded remaining,o.at
          FROM orders o JOIN receipt_steps s ON o.res_id=s.res_id
          WHERE o.state='POSTED' AND o.dest IN ({slots})
          ORDER BY o.rowid DESC LIMIT 12""",scope)
    return [dict(v) for v in rows]


def counter_refund(db,now,res,sid,expected,amount):
    # Refundable balance decreases monotonically. Identical corrections from two clerks
    # collapse to one action. An intervening change requires a fresh balance check.
    v=db.execute("""SELECT o.* FROM orders o JOIN receipt_steps s ON s.res_id=o.res_id
                     WHERE o.res_id=? AND o.dest=? AND o.state='POSTED'""",(res,sid)).fetchone()
    require(v,"REJECTED_NO_ACCRUE",404)
    key=f"counter-refund:{res}:{expected}"
    sig=signature("REFUND",v["oid"],amount,v["sender"],v["dest"],res)
    old=replay(db,key,sig)
    balance=v["amount"]-v["refunded"]
    if old:
        return {"status":old["status"],"remaining_krw":balance}
    require(balance==expected,"BALANCE_CHANGED")
    result=refund(db,now,key,v["oid"],amount,dest=sid)
    return {k:result[k] for k in ("status","remaining_krw")}


def last_order(db):
    r=db.execute("""SELECT o.*,a.idem FROM orders o JOIN actions a ON a.oid=o.oid AND a.kind='ACCRUE'
                    WHERE o.state='POSTED' AND o.res_id IS NOT NULL ORDER BY o.rowid DESC LIMIT 1""").fetchone()
    require(r,"NO_POSTED_ORDER",404)
    return r


def trial(db):
    rows = list(db.execute("""SELECT account,SUM(debit) AS debit,SUM(credit) AS credit,
                              SUM(debit-credit) AS balance FROM postings GROUP BY account"""))
    debit=sum(r["debit"] for r in rows)
    credit=sum(r["credit"] for r in rows)
    bad=db.execute("""SELECT 1 FROM postings GROUP BY idem
                    HAVING SUM(debit)<>SUM(credit) OR COUNT(*)<>3 LIMIT 1""").fetchone()
    net=db.execute("""SELECT COALESCE(SUM(amount-refunded),0) FROM orders WHERE state='POSTED'
                    AND res_id IS NOT NULL""").fetchone()[0]
    fees={r["account"]:abs(r["balance"]) for r in rows}
    return dict(total_debit=debit,total_credit=credit,balanced=debit==credit and not bad,
                accounts=[dict(r) for r in rows],payment_net=net,
                fees=fees.get("RECEIVABLE",0),sender=fees.get("PAYABLE",0),
                retained=fees.get("REVENUE:PLATFORM",0),
                held_count=db.execute("SELECT COUNT(*) FROM collusion_hold_queue").fetchone()[0])


def ledger_view(db):
    result=trial(db)
    result["orders"]=[dict(r) for r in db.execute("""SELECT oid AS order_id, res_id, sender, dest,
        amount,refunded,amount-refunded AS remaining,at,state FROM orders ORDER BY rowid DESC LIMIT 60""")]
    result["lines"]=[dict(r) for r in db.execute("""SELECT p.row_id,p.oid,p.account,p.debit,p.credit,
        a.kind,a.at FROM postings p JOIN actions a USING(idem) ORDER BY p.row_id DESC LIMIT 90""")]
    return result

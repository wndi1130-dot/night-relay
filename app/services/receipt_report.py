# rust-exception: existing FastAPI·SQLite receipt queries and the shared CSV writer.
"""Count a team once per claimed receipt. Never export a device, code, route, order or raw identifier."""
from ..catalog import VENUES
from .experiment import as_csv


LABELS = {
    "mode":"구분", "row":"팀 순번", "party":"인원", "source":"판정 자료",
    "first":"첫 가게", "first_answer":"첫 응답", "attempts":"문의 횟수",
    "second":"추가 문의 가게", "result":"최종 상태", "browsing_sec":"탐색 후 문의까지 초",
    "decision_sec":"첫 응답까지 초", "accept_sec":"수락까지 초", "arrival_sec":"수락 후 입장까지 초",
    "gross":"모의 기록액(원)", "refunded":"환불액(원)", "net":"결제 순액(원)", "departed":"퇴점 여부",
}

STATES = {"REQUESTED":"답변 대기", "HELD":"수락", "CHECKED_IN":"입장", "DECLINED":"거절",
          "STOPPED":"조건 중단", "TIMED_OUT":"무응답", "CANCELLED":"취소", "EXPIRED":"미도착",
          "LEFT":"미결제 퇴점","SETTLED":"결제", "REFUNDED":"전액 환불","REVIEW":"검토 보류"}
SOURCES = {"SIMULATION":"모의","SYNTHETIC":"모의","FAULT_INJECTION":"조건 시험",
           "LIVE":"공공 API", "LIVE_WEB":"공개 지도", "SNAPSHOT":"보관 자료","REPLAY":"12월 15일 자료 재생"}


def rows(db):
    # No join on events or postings: retries, refunds and status changes cannot multiply teams.
    return db.execute("""
        SELECT a.party,a.source_mode,a.dest first,a.status initial,a.created start,a.accepted first_yes,
               a.released first_end,f.res_id,f.status,f.accepted,f.checked,f.released,
               (SELECT group_concat(dest,',') FROM (SELECT v2.dest FROM receipt_steps s2
                  JOIN visits v2 ON v2.res_id=s2.res_id WHERE s2.receipt=r.id AND s2.leg>1 ORDER BY s2.leg)) later,
               (SELECT COUNT(*) FROM receipt_steps WHERE receipt=r.id) legs,
               (SELECT COUNT(*) FROM receipt_steps s3 JOIN visits v3 ON v3.res_id=s3.res_id
                  WHERE s3.receipt=r.id AND v3.status='TIMED_OUT') timed,
               (SELECT COUNT(*) FROM receipt_steps s4 JOIN visits v4 ON v4.res_id=s4.res_id
                  WHERE s4.receipt=r.id AND v4.status='DECLINED') refused,
               r.phase,r.due,i.at viewed,COALESCE(o.amount,0) gross,COALESCE(o.refunded,0) refunded,
               EXISTS(SELECT 1 FROM events WHERE kind='STORE_WITHDRAWN' AND res_id=f.res_id) withdrawn
        FROM receipts r JOIN receipt_steps s ON s.receipt=r.id AND s.leg=1
        JOIN visits a ON a.res_id=s.res_id
        -- 2026-12-16 relay: the team's outcome is its last request, whichever leg that was.
        JOIN receipt_steps t ON t.receipt=r.id AND t.leg=(SELECT MAX(leg) FROM receipt_steps WHERE receipt=r.id)
        JOIN visits f ON f.res_id=t.res_id
        LEFT JOIN orders o ON o.res_id=f.res_id AND o.state='POSTED'
        LEFT JOIN impressions i ON i.owner='slip/'||r.id AND i.origin=r.origin
        ORDER BY r.rowid
    """)


def summary(db):
    totals={key:0 for key in (
        "teams","attempts","first_accepted","relayed","accepted","declined","timeouts",
        "arrivals","paid","withdrawn","no_shows","gross_krw","refund_krw","net_krw",
        "cancelled","relayed_accepted","waiting","departed")}
    for v in rows(db):
        switched=v["legs"]>1
        net=v["gross"]-v["refunded"]
        totals["teams"]+=1
        totals["attempts"]+=v["legs"]
        totals["relayed"]+=switched
        totals["accepted"]+=v["accepted"] is not None
        totals["first_accepted"]+=v["first_yes"] is not None and 0<=v["first_yes"]-v["start"]<30
        totals["relayed_accepted"]+=switched and v["accepted"] is not None
        totals["arrivals"]+=v["checked"] is not None
        totals["paid"]+=net>0
        totals["gross_krw"]+=v["gross"]
        totals["refund_krw"]+=v["refunded"]
        totals["net_krw"]+=net
        totals["withdrawn"]+=v["withdrawn"]
        totals["no_shows"]+=v["status"]=="EXPIRED"
        totals["declined"]+=v["refused"]
        totals["timeouts"]+=v["timed"]
        totals["cancelled"]+=v["phase"] in ("CANCELLED","VOID")
        totals["waiting"]+=v["status"]=="REQUESTED" or v["due"] is not None and v["status"] in ("TIMED_OUT","DECLINED")
        totals["departed"]+=v["checked"] is not None and v["released"] is not None
    return totals


def seconds(end,start):
    return end-start if end is not None and start is not None and end>=start else None


def export_row(v,n):
    # A timeout is not a 30-second merchant response. A prior acceptance survives later cancellation.
    first="수락" if v["first_yes"] is not None else STATES[v["initial"]]
    replied=v["first_yes"] if v["first_yes"] is not None else v["first_end"] if v["initial"]=="DECLINED" else None
    end=STATES[v["status"]]
    if v["withdrawn"]:
        end="수락 후 매장 철회"
    elif v["phase"]=="VOID":
        end="발급 취소"
    elif v["phase"]=="CANCELLED":
        end="손님 취소"
    elif v["phase"]=="SKIPPED":
        end="후보 소진"
    elif v["due"] is not None and v["status"] in ("TIMED_OUT","DECLINED"):
        end="다음 가게 확인 중"
    later=[VENUES[d].name for d in (v["later"] or "").split(",") if d]
    return dict(mode="시연 전용",row=n,party=v["party"],source=SOURCES.get(v["source_mode"],"확인 필요"),
        first=VENUES[v["first"]].name,first_answer=first,attempts=v["legs"],
        second=" → ".join(later) or None,result=end,
        browsing_sec=seconds(v["start"],v["viewed"]),decision_sec=seconds(replied,v["start"]),
        accept_sec=seconds(v["accepted"],v["start"]),arrival_sec=seconds(v["checked"],v["accepted"]),
        gross=v["gross"],refunded=v["refunded"],net=v["gross"]-v["refunded"],
        departed=int(v["checked"] is not None and v["released"] is not None))


def export_csv(db):
    return as_csv(LABELS,(export_row(v,n) for n,v in enumerate(rows(db),1)))

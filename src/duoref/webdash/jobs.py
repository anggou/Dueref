"""리뷰/apply 백그라운드 잡 관리.

잡은 브라우저 연결 상태와 무관하게 끝까지 실행된다(완료 시 결과가 저장되고,
재실행하면 성공한 리뷰는 재사용된다). 예전에는 브라우저 하트비트가 끊기면
워치독이 실행 중인 claude -p 를 죽였는데, Claude 리뷰가 수 분씩 걸리는 동안
브라우저 탭을 백그라운드로 돌리기만 해도(타이머 지연) 잘리는 문제가 있어 제거했다.

이제 잡이 중단되는 경우는 두 가지뿐이다.
1. 서버 프로세스 종료: llm.kill_active_procs() 가 atexit 로 자식 프로세스 정리.
2. 사용자의 명시적 '중단': cancel_job() 호출.
"""
import threading
import time

from .. import llm, service

JOBS: dict[str, dict] = {}

_last_ui = time.time()


def touch():
    """웹 UI 생존 신호(기록용). 잡 중단 판단에는 사용하지 않는다."""
    global _last_ui
    _last_ui = time.time()


def cancel_job(pid: str) -> bool:
    """사용자의 명시적 중단. 취소 이벤트를 켜고 실행 중인 claude -p 를 트리킬한다."""
    job = JOBS.get(pid)
    if not job or job["status"] != "running":
        return False
    ev = job.get("cancel")
    if ev is not None:
        ev.set()
    job["log"].append("사용자 요청으로 중단한다. "
                      "(완료된 리뷰는 저장됨, 재실행 시 이어서 진행)")
    llm.kill_active_procs()
    return True


def start_job(pid: str, action: str) -> bool:
    job = JOBS.get(pid)
    if job and job["status"] == "running":
        return False
    cancel = threading.Event()
    job = {"action": action, "status": "running", "log": [], "result": "",
           "cancel": cancel}
    JOBS[pid] = job
    touch()
    llm.set_cancel_event(cancel)  # 단일 사용자: 잡 1개 가정

    def log(msg: str):
        job["log"].append(str(msg))

    def worker():
        try:
            if action == "review":
                s = service.run_review(pid, log=log)
                job["result"] = (f"공통 {s['consensus']} / 단독 {s['singles']} / "
                                 f"상충 {s['conflicts']}")
            elif action == "apply":
                s = service.run_apply(pid, log=log)
                job["result"] = (f"적용 {s.get('applied', 0)}건, "
                                 f"해소 {s.get('resolved', 0)}건")
            job["status"] = "done"
        except llm.JobCancelled:
            job["status"] = "cancelled"
            job["result"] = "중단됨 (사용자 요청)"
        except Exception as e:
            if cancel.is_set():
                job["status"] = "cancelled"
                job["result"] = "중단됨 (사용자 요청)"
            else:
                job["log"].append(str(e)[:800])
                job["status"] = "error"
        finally:
            llm.set_cancel_event(None)

    threading.Thread(target=worker, daemon=True).start()
    return True

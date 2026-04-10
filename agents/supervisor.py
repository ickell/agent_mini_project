"""
Supervisor Agent
- SC(Success Criteria)를 계측 가능한 수치로 자동 판정
- 판정 결과에 따라 다음 노드를 결정 (라우팅)
- 재시도 카운터 관리 및 에스컬레이션
"""

from agents.state import AgentState, SCStatus


def _check_sc1(state: AgentState) -> SCStatus:
    scope = state.get("scope", {})
    n_min = scope.get("n_evidence_min", 5)
    technologies = scope.get("technologies", [])
    evidence_store = state.get("evidence_store", [])
    sc_status = dict(state.get("sc_status", {}))

    # SC1-1: 기술별 공신력 출처 건수 ≥ n_evidence_min
    counts = {tech: 0 for tech in technologies}
    for item in evidence_store:
        for tech in technologies:
            if tech.lower() in item.get("snippet", "").lower() or tech.lower() in item.get("title", "").lower():
                counts[tech] += 1

    sc1_1_pass = all(v >= n_min for v in counts.values())
    sc_status["sc1_1"] = "pass" if sc1_1_pass else "fail"
    sc_status["sc1_1_count"] = min(counts.values()) if counts else 0

    # SC1-2: 모든 수집 스니펫에 keywords, entities 필드 존재
    sc1_2_pass = all(
        "keywords" in item and "entities" in item
        for item in evidence_store
    ) if evidence_store else False
    sc_status["sc1_2"] = "pass" if sc1_2_pass else "fail"

    return sc_status


def _check_sc2(state: AgentState) -> SCStatus:
    scope = state.get("scope", {})
    competitors = scope.get("competitors", [])
    trl_table = state.get("trl_table", [])
    threat_matrix = state.get("threat_matrix", [])
    sc_status = dict(state.get("sc_status", {}))

    # SC2-1: 각 경쟁사별 evidence_count ≥ 2
    covered = {row["company"]: row["evidence_count"] for row in trl_table}
    missing = [c for c in competitors if covered.get(c, 0) < 2]
    sc_status["sc2_1"] = "pass" if not missing else "fail"
    sc_status["sc2_1_missing"] = missing

    # SC2-2: 위협 매트릭스 내 모든 경쟁사에 level + rationale 존재
    threat_companies = {row["company"] for row in threat_matrix if row.get("level") and row.get("rationale")}
    sc2_2_pass = all(c in threat_companies for c in competitors)
    sc_status["sc2_2"] = "pass" if sc2_2_pass else "fail"

    return sc_status


def _check_sc3(state: AgentState) -> SCStatus:
    draft = state.get("draft_report", "")
    reference_list = state.get("reference_list", [])
    sc_status = dict(state.get("sc_status", {}))

    # SC3-1: SUMMARY + 6절 목차 + REFERENCE 섹션 존재
    required_sections = ["SUMMARY", "1.", "2.", "3.", "4.", "6.", "REFERENCE"]
    sc3_1_pass = all(sec in draft for sec in required_sections)
    sc_status["sc3_1"] = "pass" if sc3_1_pass else "fail"

    # SC3-2: REFERENCE 내 citation_id, url, title, accessed_date 모두 존재
    sc3_2_pass = bool(reference_list) and all(
        ref.get("citation_id") and ref.get("url") and ref.get("title") and ref.get("accessed_date")
        for ref in reference_list
    )
    sc_status["sc3_2"] = "pass" if sc3_2_pass else "fail"

    return sc_status



def supervisor_after_retrieve(state: AgentState) -> dict:
    """Retrieve/WebSearch 완료 후: SC1 판정 → analysis 진입 or 재시도 or escalate"""
    sc_status = _check_sc1(state)
    iteration_count = state.get("iteration_count", 0)
    max_retry = state.get("max_retry", 3)

    print(f"[Supervisor] SC1 판정: {sc_status['sc1_1']} (최소 건수={sc_status['sc1_1_count']}), SC1-2: {sc_status['sc1_2']}")

    if sc_status["sc1_1"] == "pass" and sc_status["sc1_2"] == "pass":
        return {"sc_status": sc_status, "next": "analysis"}

    if iteration_count >= max_retry:
        msg = f"SC1 미달 ({iteration_count}회 재시도 후 포기): sc1_1={sc_status['sc1_1']}, sc1_2={sc_status['sc1_2']}"
        print(f"[Supervisor] {msg}")
        return {"sc_status": sc_status, "last_error": msg, "next": "escalate"}

    print(f"[Supervisor] SC1 미달 → 재시도 ({iteration_count + 1}/{max_retry})")
    return {
        "sc_status": sc_status,
        "iteration_count": iteration_count + 1,
        "next": "retrieve",
    }


def supervisor_after_analysis(state: AgentState) -> dict:
    """Analysis 완료 후: SC2 판정 → report 진입 or 증거 보강"""
    sc_status = _check_sc2(state)
    iteration_count = state.get("iteration_count", 0)
    max_retry = state.get("max_retry", 3)

    print(f"[Supervisor] SC2 판정: sc2_1={sc_status['sc2_1']}, sc2_2={sc_status['sc2_2']}")

    if sc_status["sc2_1"] == "pass" and sc_status["sc2_2"] == "pass":
        return {"sc_status": sc_status, "next": "report"}

    if iteration_count >= max_retry:
        msg = f"SC2 미달 ({iteration_count}회 재시도 후 포기): missing={sc_status.get('sc2_1_missing')}"
        print(f"[Supervisor] {msg}")
        return {"sc_status": sc_status, "last_error": msg, "next": "escalate"}

    print(f"[Supervisor] SC2 미달 → 증거 보강 재시도 ({iteration_count + 1}/{max_retry})")
    return {
        "sc_status": sc_status,
        "iteration_count": iteration_count + 1,
        "next": "retrieve",
    }


def supervisor_after_report(state: AgentState) -> dict:
    """Report 완료 후: SC3 판정 → end or 재작성"""
    sc_status = _check_sc3(state)
    iteration_count = state.get("iteration_count", 0)
    max_retry = state.get("max_retry", 3)

    print(f"[Supervisor] SC3 판정: sc3_1={sc_status['sc3_1']}, sc3_2={sc_status['sc3_2']}")

    if sc_status["sc3_1"] == "pass" and sc_status["sc3_2"] == "pass":
        print("[Supervisor] SC 전체 통과 → 보고서 완성")
        return {"sc_status": sc_status, "next": "end"}

    if iteration_count >= max_retry:
        msg = f"SC3 미달 ({iteration_count}회 재시도 후 포기): sc3_1={sc_status['sc3_1']}, sc3_2={sc_status['sc3_2']}"
        print(f"[Supervisor] {msg}")
        return {"sc_status": sc_status, "last_error": msg, "next": "escalate"}

    print(f"[Supervisor] SC3 미달 → 보고서 재작성 ({iteration_count + 1}/{max_retry})")
    return {
        "sc_status": sc_status,
        "iteration_count": iteration_count + 1,
        "next": "report",
    }


def escalate(state: AgentState) -> dict:
    """최대 재시도 초과 시 진행 불가 사유 출력"""
    error = state.get("last_error", "알 수 없는 오류")
    evidence_count = len(state.get("evidence_store", []))
    print("\n" + "=" * 60)
    print("[Supervisor] ⛔ ESCALATION — 인간 개입 필요")
    print(f"  사유: {error}")
    print(f"  현재 수집된 증거: {evidence_count}건")
    print("  조치: scope.yaml의 n_evidence_min 조정 또는 키워드 수정 후 재실행")
    print("=" * 60 + "\n")
    return {}
